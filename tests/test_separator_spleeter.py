"""Spleeter rebuilt without TensorFlow (`selecta.separator`): the checkpoint reader, the STFT
Spleeter frames with, the weight layout and the rule that the four stems add up to the mix.

The equivalence with Spleeter itself is measured by `tools/spleeter_onnx_export.py` against
spleeter 2.4.2 on TensorFlow (docs/verification/bf-tier3-spleeter-2026-12-01.md); these tests
need no weights. The last one runs the real archive when this machine has it.
"""

from __future__ import annotations

import struct

import numpy as np
import pytest

from selecta.separator import checkpoint, spleeter

torch = pytest.importorskip("torch")


def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _field(number: int, payload: bytes | int) -> bytes:
    if isinstance(payload, int):
        return _varint(number << 3) + _varint(payload)
    return _varint(number << 3 | 2) + _varint(len(payload)) + payload


def _entry(dtype: int, shape: tuple[int, ...], offset: int, size: int) -> bytes:
    dims = b"".join(_field(2, _field(1, dim)) for dim in shape)
    return _field(1, dtype) + _field(2, dims) + _field(4, offset) + _field(5, size)


def _block(entries: list[tuple[bytes, bytes]]) -> bytes:
    body, previous = bytearray(), b""
    for key, value in entries:
        shared = 0
        while shared < min(len(key), len(previous)) and key[shared] == previous[shared]:
            shared += 1
        body += _varint(shared) + _varint(len(key) - shared) + _varint(len(value))
        body += key[shared:] + value
        previous = key
    return bytes(body) + struct.pack("<II", 0, 1)


def _bundle(tensors: dict[str, np.ndarray]) -> tuple[bytes, bytes]:
    """A one-shard tensor bundle: the index table and the data file, as TensorFlow writes them."""
    data, entries = bytearray(), [(b"", _field(1, 1))]
    for name in sorted(tensors):
        raw = np.ascontiguousarray(tensors[name], dtype="<f4").tobytes()
        entries.append((name.encode(), _entry(1, tensors[name].shape, len(data), len(raw))))
        data += raw
    entries.append((b"global_step", _entry(9, (), len(data), 8)))
    data += struct.pack("<q", 1500000)
    block = _block(entries)
    table = bytearray(block + b"\x00" + b"\x00" * 4)
    index = _block([(b"global_step\x00", _varint(0) + _varint(len(block)))])
    index_at = len(table)
    table += index + b"\x00" + b"\x00" * 4
    handles = _varint(0) + _varint(0) + _varint(index_at) + _varint(len(index))
    table += handles + b"\x00" * (40 - len(handles)) + struct.pack("<Q", checkpoint.TABLE_MAGIC)
    return bytes(table), bytes(data)


def test_the_reader_reads_float_tensors_by_name_and_skips_the_rest():
    rng = np.random.default_rng(3)
    tensors = {"conv2d/kernel": rng.standard_normal((5, 5, 2, 16)).astype(np.float32),
               "conv2d/bias": rng.standard_normal(16).astype(np.float32),
               "conv2d_1/kernel": rng.standard_normal((5, 5, 16, 32)).astype(np.float32)}
    index, data = _bundle(tensors)
    entries = checkpoint.list_entries(index)
    assert entries["global_step"].dtype == 9 and entries["conv2d/kernel"].shape == (5, 5, 2, 16)
    found = checkpoint.read_tensors(index, data)
    assert set(found) == set(tensors)
    for name, value in tensors.items():
        assert np.array_equal(found[name], value)
    with pytest.raises(checkpoint.CheckpointError, match="not a TensorFlow table"):
        checkpoint.list_entries(b"\x00" * 64)
    with pytest.raises(checkpoint.CheckpointError, match="does not fit"):
        checkpoint.read_tensors(index, data[:100])


def test_spleeters_framing_inverts_exactly():
    rng = np.random.default_rng(4)
    for samples in (1, 777, 9000, spleeter.SEGMENT_FRAMES * spleeter.FRAME_STEP + 5):
        audio = (rng.standard_normal((samples, 2)) * 0.3).astype(np.float32)
        spectrum = spleeter.stft(audio)
        assert spectrum.shape == (spleeter.frame_count(samples), spleeter.BINS, 2)
        assert np.abs(spectrum[0]).max() == 0  # the frame of zeros in front
        assert np.abs(spleeter.istft(spectrum, samples) - audio).max() < 1e-5


def test_segments_round_trip_and_bins_above_the_network_get_no_mask():
    frames = 700
    magnitude = np.random.default_rng(5).random((frames, spleeter.BINS, 2)).astype(np.float32)
    batch = spleeter.segments(magnitude)
    assert batch.shape == (2, 2, spleeter.SEGMENT_FRAMES, spleeter.MODEL_BINS)
    assert np.array_equal(batch[1, :, frames - spleeter.SEGMENT_FRAMES:], np.zeros_like(
        batch[1, :, frames - spleeter.SEGMENT_FRAMES:]))
    masks = np.stack([batch] * 4, axis=1)
    back = spleeter.unsegment(masks, frames)
    assert np.array_equal(back[2, :, :spleeter.MODEL_BINS], magnitude[:, :spleeter.MODEL_BINS])
    assert not back[:, :, spleeter.MODEL_BINS:].any()


class Quarters(torch.nn.Module):
    """Stands in for the network: every stem gets a quarter of every bin."""

    def forward(self, magnitude):
        batch = magnitude.shape[0]
        return torch.full((batch, 4, 2, *magnitude.shape[2:]), 0.25)


def test_the_four_stems_add_up_to_the_mix_and_other_carries_the_rest():
    rng = np.random.default_rng(6)
    audio = (rng.standard_normal((30_000, 2)) * 0.2).astype(np.float32)
    own = spleeter.separate(audio, Quarters(), residual=False).stems
    full = spleeter.separate(audio, Quarters()).stems
    assert list(full) == list(spleeter.STEMS)
    assert all(stem.shape == audio.shape for stem in full.values())
    assert np.abs(sum(full.values()) - audio).max() < 1e-5
    # without the residual the stems hold only what lies under 16.5 kHz
    assert np.abs(sum(own.values()) - audio).max() > 1e-3
    assert np.array_equal(full["vocals"], own["vocals"])
    calls = []
    spleeter.separate(audio, Quarters(), check_in=lambda: calls.append(1))
    assert calls


def _tf_shapes() -> dict[str, tuple[int, ...]]:
    """The checkpoint's layer shapes, as Keras named them across the four U-Nets."""
    shapes: dict[str, tuple[int, ...]] = {}
    ins = (2, *spleeter.FILTERS[:-1])
    up_in = (512, 512, 256, 128, 64, 32)
    up_out = (256, 128, 64, 32, 16, 1)
    for stem in range(4):
        names = spleeter._names(stem)
        for index in range(6):
            shapes[f"{names['conv'][index]}/kernel"] = (5, 5, ins[index], spleeter.FILTERS[index])
            shapes[f"{names['conv'][index]}/bias"] = (spleeter.FILTERS[index],)
            shapes[f"{names['up'][index]}/kernel"] = (5, 5, up_out[index], up_in[index])
            shapes[f"{names['up'][index]}/bias"] = (up_out[index],)
        shapes[f"{names['conv'][6]}/kernel"] = (4, 4, 1, 2)
        shapes[f"{names['conv'][6]}/bias"] = (2,)
        for index, channels in enumerate((*spleeter.FILTERS, *up_out)):
            for part in ("gamma", "beta", "moving_mean", "moving_variance"):
                shapes[f"{names['norm'][index]}/{part}"] = (channels,)
    return shapes


def test_the_checkpoints_layers_fill_the_network_in_pytorchs_layouts():
    rng = np.random.default_rng(7)
    # small weights and positive variances, so a random network stays finite
    tensors = {name: (rng.random(shape) + 0.5 if name.endswith("moving_variance")
                      else rng.standard_normal(shape) * 0.05).astype(np.float32)
               for name, shape in _tf_shapes().items()}
    model = spleeter.build(tensors)
    state = model.state_dict()
    assert np.array_equal(state["nets.0.down.0.weight"].numpy(),
                          tensors["conv2d/kernel"].transpose(3, 2, 0, 1))
    assert np.array_equal(state["nets.1.last.weight"].numpy(),
                          tensors["conv2d_13/kernel"].transpose(3, 2, 0, 1))
    assert np.array_equal(state["nets.3.up.5.weight"].numpy(),
                          tensors["conv2d_transpose_23/kernel"].transpose(3, 2, 0, 1))
    assert np.array_equal(state["nets.3.up_norm.5.running_var"].numpy(),
                          tensors["batch_normalization_47/moving_variance"])
    magnitude = torch.rand(1, 2, spleeter.SEGMENT_FRAMES, spleeter.MODEL_BINS)
    with torch.inference_mode():
        masks = model(magnitude)
    assert masks.shape == (1, 4, 2, spleeter.SEGMENT_FRAMES, spleeter.MODEL_BINS)
    assert torch.allclose(masks.sum(dim=1), torch.ones_like(magnitude), atol=1e-4)
    del tensors["conv2d_5/bias"]
    with pytest.raises(KeyError):
        spleeter.build(tensors)


def test_cloud_mode_refuses_the_archive_when_the_register_does_not_allow_it(monkeypatch):
    from selecta.modes import models

    monkeypatch.setenv("SELECTA_MODE", "cloud")
    monkeypatch.setattr(models, "register", lambda: {"spleeter.4stems": "review"})
    with pytest.raises(models.ModelNotAllowed, match="spleeter.4stems"):
        spleeter.read_release(b"never read")


def test_the_real_archive_splits_a_window_when_this_machine_has_it():
    import os
    from pathlib import Path

    home = os.environ.get("TORCH_HOME")
    path = (Path(home).parent if home else Path.home() / ".cache") / spleeter.LOCK_PATH
    if not path.is_file():
        pytest.skip("Deezer's 4stems archive is not on this machine")
    model = spleeter.build(spleeter.read_release(path))
    t = np.arange(3 * spleeter.SAMPLE_RATE) / spleeter.SAMPLE_RATE
    audio = np.stack([0.3 * np.sin(2 * np.pi * 110 * t)] * 2, axis=1).astype(np.float32)
    stems = spleeter.separate(audio, model).stems
    assert np.abs(sum(stems.values()) - audio).max() < 1e-5
    # a low steady tone is bass, not voice
    energy = {name: float(np.mean(stems[name] ** 2)) for name in spleeter.STEMS}
    assert max(energy, key=energy.get) == "bass"
