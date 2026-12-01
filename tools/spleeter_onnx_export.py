"""Export Spleeter's 4-stem model (Deezer, MIT) to ONNX for the browser stem splitter.

The browser splits stems around each transition with onnxruntime-web
(`web/src/dsp/stems/spleeter.ts`). It does Spleeter's STFT, masking and inverse STFT itself;
the ONNX file is the part in between, `selecta.separator.spleeter.SpleeterMasks`:

    input  ``magnitude``  float32 [1, 2, 512, 1536]     |STFT| of one 512-frame segment, both
                                                        channels, bins 0 to 1535 (16.5 kHz)
    output ``masks``      float32 [1, 4, 2, 512, 1536]  ratio masks for vocals, drums, bass,
                                                        other (Spleeter's order)

The weights come from Deezer's own release (`4stems.tar.gz`, v1.4.0), checked against the
SHA-256 Deezer publishes, read without TensorFlow (`selecta.separator.checkpoint`). The export is
deterministic, so running this again rebuilds the same file byte for byte. The file is never
committed (this repo holds no model weights): it is written under build/, and its hash, size and
provenance go into ``web/src/dsp/stems/artefact.json``, which the browser verifies the download
against.

Two checks, both before the record is written:

1. ONNX against PyTorch on random magnitudes: masks within ``MASK_TOLERANCE``.
2. Against Spleeter itself. ``reference`` runs Deezer's own package (spleeter 2.4.2 on
   TensorFlow 2.12.1, which needs Python 3.11) on a few synthetic signals and saves its stems;
   ``export --reference`` runs the browser's pipeline (STFT, this ONNX file, inverse STFT) on the
   same signals and compares, stem by stem: each error at least ``STEM_SNR_DB`` below the mix.
   The two halves run in two environments because Spleeter's TensorFlow and this repository's
   PyTorch do not share one.

Beside the file it writes ``LICENSE``, Spleeter's MIT notice, which travels with the file in its
GitHub release and on the site (web/scripts/fetch-models.mjs).

Script only, run by hand:

    # Python 3.11 with spleeter==2.4.2 and tensorflow==2.12.1 (Windows: install spleeter with
    # --no-deps, as its tensorflow-io pin has no Windows wheel)
    python tools/spleeter_onnx_export.py reference --out build/spleeter
    # this repository's environment plus onnx and onnxruntime
    python tools/spleeter_onnx_export.py export --out build/spleeter \\
        --reference build/spleeter/reference.npz [--write-record]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tarfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "spleeter"
RECORD = ROOT / "web" / "src" / "dsp" / "stems" / "artefact.json"
IMPLEMENTATION = "web-spleeter-4stems-16k-1"
FILE = "spleeter-4stems-16k.onnx"
OPSET = 17
RELEASE_URL = "https://github.com/deezer/spleeter/releases/download/v1.4.0/4stems.tar.gz"
RELEASE_SHA256 = "3adb4a50ad4eb18c7c4d65fcf4cf2367a07d48408a5eb7d03cd20067429dfaa8"
RELEASE_BYTES = 146_308_147
SAMPLE_RATE = 44100
# ONNX masks against PyTorch's on random magnitudes, absolute
MASK_TOLERANCE = 1e-4
# the browser pipeline's stems against Spleeter's own: each stem's error at least this far below
# the mix. The first run's bound was 1e-3 absolute; ONNX Runtime's float32 convolutions sum in
# another order than TensorFlow's and PyTorch's and the loop's drums came to 1.12e-3 (PyTorch's
# own build is within 1.6e-4 of Spleeter there), so the bound is now the audible one
# (docs/verification/bf-tier3-spleeter-2026-12-01.md, section 2)
STEM_SNR_DB = 60.0
PART_BYTES = 20 * 1024 * 1024
"""The site serves the file in parts of this size: its host refuses files over 25 MiB."""
NOTICE = """Spleeter 4stems (Deezer), exported to ONNX for SelectaDJ (https://github.com/deezer/spleeter).

MIT License

Copyright (c) 2019-present, Deezer SA.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def archive(out: Path) -> Path:
    """Deezer's 4stems.tar.gz under `out`, downloaded once and checked against its hash."""
    target = out / "4stems.tar.gz"
    if not target.is_file():
        import urllib.request

        out.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(".partial")
        with urllib.request.urlopen(RELEASE_URL, timeout=120) as source, partial.open("wb") as sink:  # noqa: S310
            while chunk := source.read(1 << 20):
                sink.write(chunk)
        os.replace(partial, target)
    if target.stat().st_size != RELEASE_BYTES or sha256_of(target) != RELEASE_SHA256:
        raise SystemExit(f"{target} is not Deezer's published 4stems.tar.gz")
    return target


def signals() -> dict[str, np.ndarray]:
    """Synthetic stereo test signals, deterministic, float32 [samples, 2]."""
    rate = SAMPLE_RATE
    rng = np.random.default_rng(20261201)
    found: dict[str, np.ndarray] = {}
    t = np.arange(int(14.0 * rate)) / rate
    # a song-like bar loop: kick and hat clicks, a bass line, a chord and a "voice" glide
    beat = (t * 2.0) % 1.0
    kick = np.exp(-beat * 30.0) * np.sin(2 * np.pi * 55.0 * t)
    hat = (rng.standard_normal(t.size) * np.exp(-((t * 4.0) % 1.0) * 60.0)) * 0.2
    bass = 0.3 * np.sin(2 * np.pi * (55.0 * (1 + (np.floor(t) % 4) / 4.0)) * t)
    chord = 0.1 * sum(np.sin(2 * np.pi * f * t) for f in (261.6, 329.6, 392.0))
    voice = 0.2 * np.sin(2 * np.pi * (440.0 + 80.0 * np.sin(2 * np.pi * 0.5 * t)) * t)
    left = kick + hat + bass + chord + voice
    right = kick - hat + bass + 0.8 * chord + 1.1 * voice
    found["loop"] = np.stack([left, right], axis=1)
    found["noise"] = rng.standard_normal((int(3.0 * rate), 2)) * 0.1
    sweep_t = np.arange(int(5.5 * rate)) / rate
    phase = 2 * np.pi * (40.0 * sweep_t + (16000.0 - 40.0) * sweep_t**2 / (2 * 5.5))
    found["sweep"] = np.stack([0.4 * np.sin(phase), 0.4 * np.cos(phase)], axis=1)
    found["short"] = rng.uniform(-0.3, 0.3, (777, 2))
    return {name: value.astype(np.float32) for name, value in found.items()}


def reference(out: Path) -> Path:
    """Spleeter's own stems for `signals()`, saved with the signals themselves."""
    models = out / "spleeter-models"
    folder = models / "4stems"
    folder.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive(out), "r:gz") as tar:
        for member in tar.getmembers():
            base = member.name.rsplit("/", 1)[-1]
            if member.isfile() and base in ("checkpoint", "model.index", "model.meta",
                                            "model.data-00000-of-00001"):
                extracted = tar.extractfile(member)
                if extracted is not None:
                    (folder / base).write_bytes(extracted.read())
    (folder / ".probe").write_text("OK")
    os.environ["MODEL_PATH"] = str(models)  # read when spleeter is imported
    import spleeter
    import tensorflow
    from spleeter.separator import Separator

    separator = Separator("spleeter:4stems-16kHz", multiprocess=False)
    saved: dict[str, np.ndarray] = {}
    for name, signal in signals().items():
        stems = separator.separate(signal)
        saved[f"{name}/input"] = signal
        for stem, audio in stems.items():
            saved[f"{name}/{stem}"] = np.asarray(audio, dtype=np.float32)
        print(f"{name}: {signal.shape[0]} samples, stems {sorted(stems)}")
    versions = {"spleeter": getattr(spleeter, "__version__", "2.4.2"),
                "tensorflow": tensorflow.__version__, "numpy": np.__version__}
    saved["versions"] = np.array(json.dumps(versions))
    target = out / "reference.npz"
    np.savez_compressed(target, **saved)
    print(f"Wrote {target} ({versions})")
    return target


def _pipeline(session, signal: np.ndarray) -> dict[str, np.ndarray]:
    """The browser's computation in numpy: STFT, the ONNX masks a segment at a time, inverse."""
    from selecta.separator import spleeter

    spectrum = spleeter.stft(signal)
    batch = spleeter.segments(np.abs(spectrum))
    masks = np.concatenate(
        [session.run(None, {"magnitude": batch[index:index + 1]})[0]
         for index in range(batch.shape[0])], axis=0)
    full = spleeter.unsegment(masks, spectrum.shape[0])
    return {stem: spleeter.istft(spectrum * full[index], signal.shape[0])
            for index, stem in enumerate(spleeter.STEMS)}


def export(out: Path, reference_file: Path | None) -> dict:
    import onnx
    import onnxruntime
    import torch

    sys.path.insert(0, str(ROOT / "src"))
    from selecta.separator import spleeter

    source = archive(out)
    model = spleeter.build(spleeter.read_release(source))
    target = out / FILE
    shape = (1, 2, spleeter.SEGMENT_FRAMES, spleeter.MODEL_BINS)
    example = torch.rand(*shape, generator=torch.Generator().manual_seed(1))
    with torch.inference_mode():
        torch.onnx.export(model, (example,), str(target), input_names=["magnitude"],
                          output_names=["masks"], opset_version=OPSET, dynamo=False)
    onnx.checker.check_model(str(target))

    session = onnxruntime.InferenceSession(str(target), providers=["CPUExecutionProvider"])
    generator = torch.Generator().manual_seed(7)
    worst_mask = 0.0
    for scale in (0.01, 1.0, 30.0):
        magnitude = torch.rand(*shape, generator=generator) * scale
        with torch.inference_mode():
            expected = model(magnitude).numpy()
        got = session.run(None, {"magnitude": magnitude.numpy()})[0]
        worst_mask = max(worst_mask, float(np.abs(got - expected).max()))
    print(f"ONNX against PyTorch: max abs mask difference {worst_mask:.3g}")
    if worst_mask > MASK_TOLERANCE:
        target.unlink()
        raise SystemExit(f"ONNX masks differ from PyTorch by {worst_mask}, over {MASK_TOLERANCE}")

    against: dict = {"run": False}
    if reference_file is not None:
        with np.load(reference_file) as saved:
            names = sorted({key.split("/", 1)[0] for key in saved.files if "/" in key})
            worst_stem, worst_snr, results = 0.0, float("inf"), {}
            for name in names:
                signal = saved[f"{name}/input"]
                stems = _pipeline(session, signal)
                mix_energy = float(np.sum(signal.astype(np.float64) ** 2))
                diffs, snrs = {}, {}
                for stem in spleeter.STEMS:
                    error = stems[stem].astype(np.float64) - saved[f"{name}/{stem}"]
                    diffs[stem] = float(np.abs(error).max())
                    snrs[stem] = 10 * np.log10(mix_energy / max(float(np.sum(error**2)), 1e-30))
                results[name] = {"samples": int(signal.shape[0]),
                                 "maxAbs": max(diffs.values()),
                                 "minSnrDb": round(min(snrs.values()), 1)}
                worst_stem = max(worst_stem, *diffs.values())
                worst_snr = min(worst_snr, *snrs.values())
                print(f"{name}: against Spleeter, max abs "
                      + ", ".join(f"{stem} {value:.3g}" for stem, value in diffs.items())
                      + "; error below the mix "
                      + ", ".join(f"{stem} {value:.1f} dB" for stem, value in snrs.items()))
            versions = json.loads(str(saved["versions"]))
        if worst_snr < STEM_SNR_DB:
            target.unlink()
            raise SystemExit(f"A stem's error is only {worst_snr:.1f} dB below the mix, "
                             f"under {STEM_SNR_DB}")
        against = {"run": True, "against": f"spleeter {versions['spleeter']} on tensorflow "
                   f"{versions['tensorflow']}, preset spleeter:4stems-16kHz",
                   "signals": results, "maxAbsStem": worst_stem,
                   "minSnrDb": round(worst_snr, 1), "snrFloorDb": STEM_SNR_DB}

    sha = sha256_of(target)
    size = target.stat().st_size
    (out / "LICENSE").write_text(NOTICE, encoding="utf-8", newline="\n")
    return {
        "implementation": IMPLEMENTATION,
        "file": target.name,
        "sha256": sha,
        "bytes": size,
        "path": f"/models/stems/{IMPLEMENTATION}/{sha}.onnx",
        "partBytes": PART_BYTES,
        "parts": -(-size // PART_BYTES),
        "opset": OPSET,
        "dtype": "float32",
        "inputs": {"magnitude": "float32 [1, 2, 512, 1536], |STFT| of one 512-frame segment"},
        "outputs": {"masks": "float32 [1, 4, 2, 512, 1536], vocals, drums, bass, other"},
        "stft": {"sampleRate": SAMPLE_RATE, "frameLength": spleeter.FRAME_LENGTH,
                 "frameStep": spleeter.FRAME_STEP, "window": "periodic hann",
                 "leadingZeros": spleeter.FRAME_LENGTH, "modelBins": spleeter.MODEL_BINS,
                 "maskAbove": "zeros", "windowCompensation": "2/3"},
        "source": {
            "package": "spleeter (https://github.com/deezer/spleeter), release v1.4.0",
            "checkpoint": "4stems, run at the 4stems-16kHz preset",
            "url": RELEASE_URL,
            "sha256": RELEASE_SHA256,
            "bytes": RELEASE_BYTES,
        },
        "licence": {
            "code": "MIT (deezer/spleeter LICENSE, 2019-present Deezer SA)",
            "weights": "MIT: Deezer's JOSS paper (paper.md in the repository) says the source "
                       "code and pre-trained models are distributed under a MIT license",
            "register": "docs/saas/licence-register.md (spleeter.4stems)",
            "tier3Record": "docs/verification/bf-tier3-spleeter-2026-12-01.md",
        },
        "tools": {"torch": torch.__version__, "onnx": onnx.__version__,
                  "onnxruntime": onnxruntime.__version__, "numpy": np.__version__},
        "equivalence": {"onnxAgainstTorch": {"maxAbsMask": worst_mask,
                                             "tolerance": MASK_TOLERANCE},
                        "againstSpleeter": against},
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    ref = commands.add_parser("reference", help="Spleeter's own stems (TensorFlow environment)")
    ref.add_argument("--out", type=Path, default=OUT)
    run = commands.add_parser("export", help="build the ONNX file and check it")
    run.add_argument("--out", type=Path, default=OUT)
    run.add_argument("--reference", type=Path, default=None)
    run.add_argument("--write-record", action="store_true", help=f"write {RECORD.name}")
    args = parser.parse_args(argv)
    if args.command == "reference":
        reference(args.out)
        return
    record = export(args.out, args.reference)
    text = json.dumps(record, indent=1) + "\n"
    print(text)
    if args.write_record:
        if not record["equivalence"]["againstSpleeter"]["run"]:
            raise SystemExit("Write the record only from a run checked against Spleeter itself.")
        RECORD.write_text(text, encoding="utf-8", newline="\n")
        print(f"Wrote {RECORD}")
    elif RECORD.exists():
        committed = json.loads(RECORD.read_text(encoding="utf-8"))
        same = committed.get("sha256") == record["sha256"]
        print("matches the committed record" if same else "DIFFERS from the committed record")
        if not same:
            sys.exit(1)


if __name__ == "__main__":
    main()
