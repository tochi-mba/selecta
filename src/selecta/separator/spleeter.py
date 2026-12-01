"""Spleeter's 4-stem separator, rebuilt in PyTorch from Deezer's own checkpoint (MIT).

This is the commercially clean separator Cloud uses (ADR-0479 decision 2; licence record
docs/verification/bf-tier3-spleeter-2026-12-01.md). It reproduces `spleeter separate -p
spleeter:4stems-16kHz` without TensorFlow:

1. STFT of the stereo mix: a 4096-sample periodic Hann window every 1024 samples, after one
   frame of zeros in front (Spleeter's own framing, `tf.signal.stft` with `pad_end`).
2. The magnitude of the first `F` bins (1536, up to 16.5 kHz), cut into 512-frame segments, goes
   through four U-Nets, one per stem. Each predicts a soft mask times the magnitude.
3. Ratio masks: each stem's estimate squared over the sum of all four squared (Spleeter's
   `separation_exponent` 2). Bins above `F` get no mask (`mask_extension` "zeros").
4. Each stem is the mix's complex STFT times its mask, inverted with the same window, scaled by
   2/3 for the window overlap, with the leading frame of zeros removed.

The browser runs steps 2 and 3 as one ONNX file exported from `SpleeterMasks` and does steps 1
and 4 in TypeScript (`web/src/dsp/stems/spleeter.ts`); the hosted worker runs all of it here.

`with_residual` then adds to `other` whatever the masks leave of the mix (everything above
16.5 kHz and the window's edges), so the four stems always add up to the song. A stem move that
hands back to the full song then changes nothing in the sound.
"""

from __future__ import annotations

import hashlib
import io
import os
import tarfile
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from selecta.separator.checkpoint import read_tensors

MODEL_ID = "spleeter.4stems"
"""The licence register's row and the allowlist's id (src/selecta/modes/model_allowlist.json)."""
IMPLEMENTATION = "spleeter-4stems-16k-v1"
"""Names the computation (weights, settings and the residual rule); bump when any changes."""

STEMS = ("vocals", "drums", "bass", "other")
"""Spleeter's own instrument order (configs/4stems/base_config.json)."""
SAMPLE_RATE = 44100
FRAME_LENGTH = 4096
FRAME_STEP = 1024
BINS = FRAME_LENGTH // 2 + 1
SEGMENT_FRAMES = 512
"""`T`: frames per network call."""
MODEL_BINS = 1536
"""`F` of the 4stems-16kHz preset: bins the network sees, up to 1536 * 44100 / 4096 Hz."""
EPSILON = 1e-10
SEPARATION_EXPONENT = 2
WINDOW_COMPENSATION = 2.0 / 3.0
BATCH_NORM_EPSILON = 1e-3
"""Keras's BatchNormalization default, which Spleeter keeps."""
FILTERS = (16, 32, 64, 128, 256, 512)

RELEASE_URL = "https://github.com/deezer/spleeter/releases/download/v1.4.0/4stems.tar.gz"
RELEASE_SHA256 = "3adb4a50ad4eb18c7c4d65fcf4cf2367a07d48408a5eb7d03cd20067429dfaa8"
"""Deezer's own published checksum for the file (the release's checksum.json)."""
RELEASE_BYTES = 146_308_147
LOCK_PATH = "torch/spleeter/4stems.tar.gz"
"""Where the worker image bakes the file (services/worker/models.lock.json), under TORCH_HOME's
parent, so `model_file()` finds it without a download."""


def hann_periodic(size: int = FRAME_LENGTH) -> np.ndarray:
    """`tf.signal.hann_window(size, periodic=True)`."""
    index = np.arange(size, dtype=np.float64)
    return 0.5 - 0.5 * np.cos(2.0 * np.pi * index / size)


def frame_count(samples: int) -> int:
    """Frames of the padded mix: one frame of zeros in front, `pad_end` at the back."""
    return -(-(samples + FRAME_LENGTH) // FRAME_STEP)


def stft(stereo: np.ndarray) -> np.ndarray:
    """Complex STFT [frames, BINS, 2] of float audio [samples, 2], as Spleeter frames it."""
    stereo = np.asarray(stereo, dtype=np.float32)
    if stereo.ndim != 2 or stereo.shape[1] != 2:
        raise ValueError("Spleeter needs stereo audio shaped [samples, 2].")
    frames = frame_count(stereo.shape[0])
    padded = np.zeros(((frames - 1) * FRAME_STEP + FRAME_LENGTH, 2), dtype=np.float32)
    padded[FRAME_LENGTH:FRAME_LENGTH + stereo.shape[0]] = stereo
    window = hann_periodic().astype(np.float32)
    out = np.empty((frames, BINS, 2), dtype=np.complex64)
    for channel in range(2):
        view = np.lib.stride_tricks.sliding_window_view(padded[:, channel], FRAME_LENGTH)
        out[:, :, channel] = np.fft.rfft(view[::FRAME_STEP][:frames] * window, axis=1)
    return out


def istft(spectrum: np.ndarray, samples: int) -> np.ndarray:
    """Audio [samples, 2] from a complex STFT [frames, BINS, 2], inverting `stft`."""
    frames = spectrum.shape[0]
    window = hann_periodic().astype(np.float32)
    total = (frames - 1) * FRAME_STEP + FRAME_LENGTH
    out = np.zeros((total, 2), dtype=np.float32)
    for channel in range(2):
        pieces = np.fft.irfft(spectrum[:, :, channel], n=FRAME_LENGTH, axis=1).astype(np.float32)
        pieces *= window
        for index in range(frames):
            start = index * FRAME_STEP
            out[start:start + FRAME_LENGTH, channel] += pieces[index]
    out *= WINDOW_COMPENSATION
    return out[FRAME_LENGTH:FRAME_LENGTH + samples]


def segments(magnitude: np.ndarray) -> np.ndarray:
    """The network's input batch [segments, 2, T, F] from magnitudes [frames, BINS, 2]."""
    frames = magnitude.shape[0]
    count = max(1, -(-frames // SEGMENT_FRAMES))
    batch = np.zeros((count * SEGMENT_FRAMES, MODEL_BINS, 2), dtype=np.float32)
    batch[:frames] = magnitude[:, :MODEL_BINS, :]
    return batch.reshape(count, SEGMENT_FRAMES, MODEL_BINS, 2).transpose(0, 3, 1, 2).copy()


def unsegment(masks: np.ndarray, frames: int) -> np.ndarray:
    """Masks [segments, 4, 2, T, F] back to [4, frames, BINS, 2], zero above F."""
    count = masks.shape[0]
    stacked = masks.transpose(1, 0, 3, 4, 2).reshape(len(STEMS), count * SEGMENT_FRAMES,
                                                       MODEL_BINS, 2)
    out = np.zeros((len(STEMS), frames, BINS, 2), dtype=np.float32)
    out[:, :, :MODEL_BINS, :] = stacked[:, :frames]
    return out


def _torch_modules() -> Any:
    import torch
    from torch import nn
    from torch.nn import functional

    class UNet(nn.Module):
        """One stem's U-Net, as `spleeter.model.functions.unet.apply_unet` builds it with ELU
        activations (the 4-stem config). Layout NCHW with H = frames and W = bins."""

        def __init__(self) -> None:
            super().__init__()
            ins = (2, *FILTERS[:-1])
            self.down = nn.ModuleList(
                nn.Conv2d(i, o, 5, stride=2) for i, o in zip(ins, FILTERS, strict=True))
            self.down_norm = nn.ModuleList(
                nn.BatchNorm2d(o, eps=BATCH_NORM_EPSILON) for o in FILTERS)
            up_in = (FILTERS[5], 2 * FILTERS[4], 2 * FILTERS[3], 2 * FILTERS[2], 2 * FILTERS[1],
                     2 * FILTERS[0])
            up_out = (FILTERS[4], FILTERS[3], FILTERS[2], FILTERS[1], FILTERS[0], 1)
            self.up = nn.ModuleList(
                nn.ConvTranspose2d(i, o, 5, stride=2) for i, o in zip(up_in, up_out, strict=True))
            self.up_norm = nn.ModuleList(
                nn.BatchNorm2d(o, eps=BATCH_NORM_EPSILON) for o in up_out)
            self.last = nn.Conv2d(1, 2, 4, dilation=2, padding=3)

        def forward(self, magnitude: torch.Tensor) -> torch.Tensor:
            skips = []
            hidden = magnitude
            conv = magnitude
            for index in range(6):
                # TensorFlow's "same" padding, even size, kernel 5, stride 2: 1 before, 2 after
                conv = self.down[index](functional.pad(hidden, (1, 2, 1, 2)))
                skips.append(conv)
                hidden = functional.elu(self.down_norm[index](conv))
            # Spleeter's decoder starts from the last convolution before its normalisation, and
            # its skips are the encoder's convolutions before theirs
            hidden = conv
            for index in range(6):
                up = self.up[index](hidden)[:, :, 1:-2, 1:-2]
                up = self.up_norm[index](functional.elu(up))
                hidden = torch.cat([skips[4 - index], up], dim=1) if index < 5 else up
            return torch.sigmoid(self.last(hidden)) * magnitude

    class SpleeterMasks(nn.Module):
        """Magnitudes [B, 2, T, F] in, ratio masks [B, 4, 2, T, F] out (STEMS order)."""

        def __init__(self) -> None:
            super().__init__()
            self.nets = nn.ModuleList(UNet() for _ in STEMS)

        def forward(self, magnitude: torch.Tensor) -> torch.Tensor:
            powers = [net(magnitude) ** SEPARATION_EXPONENT for net in self.nets]
            total = powers[0] + powers[1] + powers[2] + powers[3] + EPSILON
            share = EPSILON / len(STEMS)
            return torch.stack([(power + share) / total for power in powers], dim=1)

    return torch, UNet, SpleeterMasks


def _names(stem: int) -> dict[str, list[str]]:
    """Checkpoint layer names for one stem: Keras numbers layers in creation order across the
    four U-Nets, 7 convolutions, 12 normalisations and 6 transposed convolutions each."""

    def name(base: str, number: int) -> str:
        return base if number == 0 else f"{base}_{number}"

    return {
        "conv": [name("conv2d", 7 * stem + index) for index in range(7)],
        "norm": [name("batch_normalization", 12 * stem + index) for index in range(12)],
        "up": [name("conv2d_transpose", 6 * stem + index) for index in range(6)],
    }


def load_state(tensors: Mapping[str, np.ndarray]) -> dict[str, np.ndarray]:
    """A `SpleeterMasks` state dict from the checkpoint's tensors (TensorFlow's HWIO kernels
    turned to PyTorch's layouts); raises KeyError when a tensor is missing."""
    state: dict[str, np.ndarray] = {}

    def kernel(name: str) -> np.ndarray:
        # Conv2D [h, w, in, out] -> [out, in, h, w]; Conv2DTranspose [h, w, out, in] -> [in, out,
        # h, w], the same transpose
        return np.ascontiguousarray(tensors[f"{name}/kernel"].transpose(3, 2, 0, 1))

    for stem in range(len(STEMS)):
        names, prefix = _names(stem), f"nets.{stem}"
        for index in range(6):
            state[f"{prefix}.down.{index}.weight"] = kernel(names["conv"][index])
            state[f"{prefix}.down.{index}.bias"] = tensors[f"{names['conv'][index]}/bias"]
            state[f"{prefix}.up.{index}.weight"] = kernel(names["up"][index])
            state[f"{prefix}.up.{index}.bias"] = tensors[f"{names['up'][index]}/bias"]
        state[f"{prefix}.last.weight"] = kernel(names["conv"][6])
        state[f"{prefix}.last.bias"] = tensors[f"{names['conv'][6]}/bias"]
        for index in range(12):
            norm = names["norm"][index]
            target = f"{prefix}.down_norm.{index}" if index < 6 else f"{prefix}.up_norm.{index - 6}"
            state[f"{target}.weight"] = tensors[f"{norm}/gamma"]
            state[f"{target}.bias"] = tensors[f"{norm}/beta"]
            state[f"{target}.running_mean"] = tensors[f"{norm}/moving_mean"]
            state[f"{target}.running_var"] = tensors[f"{norm}/moving_variance"]
    return state


def read_release(archive: bytes | Path) -> dict[str, np.ndarray]:
    """The checkpoint's tensors from Deezer's `4stems.tar.gz`, read in memory (nothing from the
    archive is written to disk, so no member path is ever trusted). In cloud mode the licence
    register must allow the model first (`require_model`), before any weights are read."""
    from selecta.modes.models import require_model

    require_model("spleeter.4stems")
    data = archive if isinstance(archive, bytes) else Path(archive).read_bytes()
    if hashlib.sha256(data).hexdigest() != RELEASE_SHA256:
        raise ValueError("The Spleeter archive is not Deezer's published 4stems.tar.gz.")
    found: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            base = member.name.rsplit("/", 1)[-1]
            if member.isfile() and base in ("model.index", "model.data-00000-of-00001"):
                extracted = tar.extractfile(member)
                if extracted is not None:
                    found[base] = extracted.read()
    if len(found) != 2:
        raise ValueError("The Spleeter archive has no model.index and model data.")
    return read_tensors(found["model.index"], found["model.data-00000-of-00001"])


def build(tensors: Mapping[str, np.ndarray]) -> Any:
    """A `SpleeterMasks` module in eval mode with the checkpoint's weights."""
    torch, _, masks_module = _torch_modules()
    module = masks_module()
    state = {name: torch.from_numpy(np.asarray(value, dtype=np.float32))
             for name, value in load_state(tensors).items()}
    expected = {name for name in module.state_dict() if not name.endswith("num_batches_tracked")}
    if set(state) != expected:
        raise ValueError("The checkpoint does not fill Spleeter's network.")
    module.load_state_dict(state, strict=False)
    return module.eval()


def model_file() -> Path:
    """Where the worker image bakes Deezer's archive (TORCH_HOME's parent + LOCK_PATH), else the
    local torch cache; downloaded from Deezer's release and checked when it is missing."""
    torch_home = os.environ.get("TORCH_HOME")
    root = Path(torch_home).parent if torch_home else Path.home() / ".cache"
    target = root / LOCK_PATH
    if target.is_file():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    digest, size = hashlib.sha256(), 0
    with urllib.request.urlopen(RELEASE_URL, timeout=120) as source, partial.open("wb") as out:  # noqa: S310 - a fixed https URL
        while chunk := source.read(1 << 20):
            size += len(chunk)
            if size > RELEASE_BYTES:
                break
            digest.update(chunk)
            out.write(chunk)
    if (digest.hexdigest(), size) != (RELEASE_SHA256, RELEASE_BYTES):
        partial.unlink(missing_ok=True)
        raise ValueError("The downloaded Spleeter archive is not Deezer's published file.")
    os.replace(partial, target)
    return target


@lru_cache(maxsize=1)
def default_model() -> Any:
    return build(read_release(model_file()))


@dataclass(frozen=True)
class Separation:
    stems: dict[str, np.ndarray]
    """Each stem [samples, 2] float32, in STEMS order."""
    implementation: str = IMPLEMENTATION


def masks_for(magnitude: np.ndarray, model: Any, batch: int = 2) -> np.ndarray:
    """Ratio masks [segments, 4, 2, T, F] for a segment batch, a few segments at a time."""
    import torch

    out = []
    with torch.inference_mode():
        for start in range(0, magnitude.shape[0], batch):
            chunk = torch.from_numpy(magnitude[start:start + batch])
            out.append(model(chunk).numpy())
    return np.concatenate(out, axis=0)


def separate(stereo: np.ndarray, model: Any | None = None, *, residual: bool = True,
             check_in: Any = None) -> Separation:
    """The four stems of float audio [samples, 2] at 44.1 kHz.

    With `residual` (the default) `other` also carries what the masks leave, so the stems add up
    to the input exactly; without it the stems are Spleeter's own (what the equivalence check
    compares). `check_in` is called between network batches, so a job can be cancelled.
    """
    stereo = np.asarray(stereo, dtype=np.float32)
    samples = stereo.shape[0]
    if samples == 0:
        return Separation({name: np.zeros((0, 2), np.float32) for name in STEMS})
    net = model if model is not None else default_model()
    spectrum = stft(stereo)
    batch = segments(np.abs(spectrum))
    masks = []
    for start in range(0, batch.shape[0], 2):
        if check_in is not None:
            check_in()
        masks.append(masks_for(batch[start:start + 2], net))
    full = unsegment(np.concatenate(masks, axis=0), spectrum.shape[0])
    stems = {name: istft(spectrum * full[index], samples) for index, name in enumerate(STEMS)}
    return Separation(with_residual(stems, stereo) if residual else stems)


def with_residual(stems: Mapping[str, np.ndarray], mix: np.ndarray) -> dict[str, np.ndarray]:
    """`other` plus whatever the four stems leave of the mix, so they sum to it exactly."""
    total = np.zeros_like(mix, dtype=np.float32)
    for name in STEMS:
        total += stems[name]
    out = {name: np.asarray(stems[name], dtype=np.float32) for name in STEMS}
    out["other"] = out["other"] + (np.asarray(mix, dtype=np.float32) - total)
    return out


__all__ = [
    "BINS", "FRAME_LENGTH", "FRAME_STEP", "IMPLEMENTATION", "MODEL_BINS", "MODEL_ID",
    "RELEASE_SHA256", "RELEASE_URL", "SAMPLE_RATE", "SEGMENT_FRAMES", "STEMS", "Separation",
    "build", "default_model", "frame_count", "istft", "load_state", "masks_for", "model_file",
    "read_release", "segments", "separate", "stft", "unsegment", "with_residual",
]
