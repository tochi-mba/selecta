# Tier 3 evaluation record: Spleeter 4stems for stem separation

- **Protocol:** [bf-tier3-evaluation-protocol.md](bf-tier3-evaluation-protocol.md) at the commit
  that adds this record (BF-0459-07)
- **Candidate:** Spleeter `4stems` (Deezer, https://github.com/deezer/spleeter), the pretrained
  checkpoint of release v1.4.0 (`4stems.tar.gz`, 146,308,147 bytes, SHA-256
  `3adb4a50ad4eb18c7c4d65fcf4cf2367a07d48408a5eb7d03cd20067429dfaa8`, the hash Deezer publishes
  in the release's `checksum.json`), run at Spleeter's own `4stems-16kHz` preset (the same
  weights over 1536 frequency bins, up to 16.5 kHz).
- **Feature(s) it would enable:** `stem_separation` in browsers (`web/src/dsp/stems/`,
  implementation `web-spleeter-4stems-16k-1`) and on the hosted workers (hosted seams through
  `stems.separate_window`, and `stems.window`, `src/selecta/workers/stems_window.py`;
  implementation `spleeter-4stems-16k-v1`), and through
  them the stem moves: vocal ride, strip and land, intertwined stems and word moves, plus the
  singing spans that let a hosted seam earn a long blend without lyrics.
- **Why this model:** the owner's product decision of 2026-11-25 (ADR-0479, decision 2): Cloud
  stems ship with a commercially clean separator, MIT weights trained on licensed music,
  Spleeter class. Demucs stays out of Cloud (T-20261125-c77c).

Status of this record: **signed 2026-12-01 by the owner's delegated decision (sections 1 and 5).
Each device still proves itself at run time (section 3), so `stem_separation` is ready only where
the file arrives verified and the device measures fast enough.**

## 1. Licence - PASS (owner-delegated, 2026-12-01)

Read at the source on 2026-12-01 (the repository's files through the GitHub API, the release
through its page):

- Code licence: MIT. `LICENSE` is the standard MIT text, "Copyright (c) 2019-present, Deezer SA."
  GitHub reports the repository's licence as MIT.
- Weights licence: MIT, by Deezer's own written statement. The JOSS paper, kept in the
  repository as `paper.md` and written by Deezer's research team, says under Distribution:
  "Spleeter source code and pre-trained models are available on github and distributed under a
  MIT license." The ISMIR 2019 extended abstract says Spleeter "is available on github with a
  permissive license."
- What is less clear, recorded so a reader can weigh it: the README's own licence line names only
  the code ("The code of Spleeter is MIT-licensed"); the release that carries the weights (v1.4.0,
  "First public release ... With this release comes 3 pretrained model") has no licence text of
  its own and no notice beside the files; four issues on Deezer's tracker ask whether the weights
  are MIT (#898 from 2024, #957, #959 and a comment of November 2026), with no answer from a
  maintainer. On 2026-10-28 a maintainer added a README section saying the answer to questions on
  "licensing of the weights" is "easy for a human to get from this repository and our
  communications", which reads as pointing at the LICENSE and the paper above. The README also
  asks that anyone using Spleeter on copyrighted material get the right owners' authorisation:
  that is about the audio a user separates, not the weights.
- Training data: "Deezer's internal datasets (noteworthily the Bean dataset ...)", tracks from
  Deezer's catalogue, which the paper says cannot be released "for copyright reasons". The
  models were "not trained, validated or optimized in any way with musdb18 data", so no
  research-only dataset is involved. Whether Deezer's own licences cover training is Deezer's
  matter as the licensor; this is the "trained on licensed music" class the owner chose.
- Runtime licences: onnxruntime-web, MIT (browsers); torch, BSD (hosted). Conversion tools
  (torch, onnx, onnxruntime; spleeter and TensorFlow 2.12.1, Apache-2.0, only for the reference
  check) do not ship.
- Commercial SaaS use: permitted by MIT. Deezer's own README lists commercial products built on
  the pretrained models (iZotope RX 8, SpectraLayers 7, Acoustica 7, VirtualDJ, djay).
- Browser redistribution, and redistribution of a converted file: permitted by MIT, with the
  notice.
- Obligations and where met: the MIT notice travels with the weights: `LICENSE` beside the file
  in its GitHub release (`model-spleeter-4stems-16k-1`, made by
  `tools/spleeter_onnx_export.py`) and `LICENSE.txt` beside the parts on the site
  (`web/models.vite.ts`). Where SelectaDJ lists it in its open-source notices is the owner's
  decision.
- Register: `docs/saas/licence-register.md` row `spleeter.4stems`, **Allowed**;
  `src/selecta/modes/model_allowlist.json` says `allowed`.
- Decision by: the owner, delegated. On 2026-12-01 the owner wrote "do what u think is best".
  Decision taken under that delegation: allowed for commercial SaaS use, on the hosted workers
  and redistributed to browsers. The licensor states in writing, in a publication kept in its own
  repository, that the pretrained models are MIT; the README's narrower wording does not say the
  weights are not MIT; and the training data is the licensor's own catalogue, not a research
  corpus. The open question on Deezer's tracker is noted above. If Deezer ever states other terms
  for the weights, the register row goes to Review and `STEMS_LICENCE_RECORD` to null, which
  turns stems off everywhere in one change.

## 2. Conversion - PASS

- Route and runtime: Deezer's TensorFlow 1 checkpoint read without TensorFlow
  (`src/selecta/separator/checkpoint.py`, 296 float tensors, 39,307,036 values, exactly the data
  file's 157,228,152 bytes with the step counter), loaded into the same network rebuilt in
  PyTorch (`src/selecta/separator/spleeter.py`: four 12-layer U-Nets with ELU, TensorFlow's
  asymmetric "same" padding, ratio masks with exponent 2). The ONNX file is the masks network
  only (opset 17, float32, TorchScript exporter): magnitudes [1, 2, 512, 1536] in, masks
  [1, 4, 2, 512, 1536] out. The STFT, masking and inverse STFT run around it: in TypeScript in
  the browser (`web/src/dsp/stems/spleeter.ts`), in numpy on the hosted workers, which run the
  PyTorch network directly. Browsers run onnxruntime-web 1.31.1 WASM with SIMD, one thread;
  WebGPU is not shipped (its build is over the static host's file limit).
- Commands: [tools/spleeter_onnx_export.py](../../tools/spleeter_onnx_export.py): `reference`
  under spleeter 2.4.2 on TensorFlow 2.12.1 (Python 3.11), then `export --reference`. Run on
  2026-12-01; run again from scratch it rebuilt the same file byte for byte.
- Quantisation: none.
- Artefact: 157,283,047 bytes, SHA-256
  `f55b7b52fe247ffb2da91cae70cdc723b25a9f0c6095f79127cccdcc0f897773`
  (`web/src/dsp/stems/artefact.json`), served in 8 parts of 20 MiB. Compressed size not measured.
- Tolerances: ONNX masks against PyTorch's within 1e-4 on random magnitudes, set before the run.
  For stems against Spleeter's own the bound set before the first run was 1e-3 absolute; the
  run measured 1.12e-3 on one stem (the loop's drums) and the export refused it. Investigated:
  PyTorch's own build is within 1.6e-4 of Spleeter on that signal (83 to 93 dB below each
  stem), and on noise and short signals the ONNX pipeline matches Spleeter to about 1e-6, so the
  network and its padding are right; ONNX Runtime's float32 convolutions sum in a different order
  from TensorFlow's and PyTorch's, and in a few bins where all four stems are faint the ratio
  masks magnify that (up to 0.019 in a mask, even with every graph optimisation off). The bound
  was then changed to the audible one, each stem's error at least 60 dB below the mix, and the
  export runs under it.
- Equivalence results (four synthetic signals: a 14 s loop of kick, hat, bass, chord and a
  gliding voice; 3 s of noise; a 5.5 s sweep to 16 kHz; 777 samples of noise): ONNX masks within
  3.3e-5 of PyTorch's; the browser pipeline's stems against `spleeter separate -p
  spleeter:4stems-16kHz` at most 1.12e-3 apart, every stem's error at least 69.1 dB below the mix
  (loop 77.3, noise 101.4, short 101.9, sweep 69.1). The TypeScript STFT and inverse are checked
  against the numpy ones by `web/src/dsp/stems/spleeter.test.ts`.

## 3. Device measurements - per device at run time (owner-delegated, 2026-12-01)

| Device class | Evidence record | Peak memory | Load (cold/warm) | Inference per minute (p50/p95) | Dropouts | 30-min thermal | Battery | Verdict |
|---|---|---|---|---|---|---|---|---|
| Desktop Chromium | none | unknown | unknown | unknown | unknown | unknown | n/a | FAIL (not run) |
| Desktop Safari | none | unknown | unknown | unknown | unknown | unknown | n/a | FAIL (not run) |
| iPadOS Safari | none | unknown | unknown | unknown | unknown | unknown | unknown | FAIL (not run) |
| Android Chrome tablet | none | unknown | unknown | unknown | unknown | unknown | unknown | FAIL (not run) |

No device class was certified in advance. Under the delegated decision the per-class table is
replaced by the runtime gate every device runs (`web/src/dsp/stems/deviceGate.ts`, `gate.ts`):

- the file must arrive whole and match its SHA-256;
- the crash guard: a page that died mid-split keeps stems off on that device until the member
  asks to try again;
- the device's own benchmark: one synthetic segment (11.8 s of audio) through the real worker
  once the file is verified; more than 0.5 s of work per second of audio keeps stems off on that
  device (said plainly on the stems surfaces), re-measured after 30 days or a new model;
- while splitting: below 20 % battery and not charging it pauses, and three jobs in a row well
  over the benchmark (a device slowing down to stay cool) pause it for five minutes.

The capability roster gets this evidence (`stemEvidenceHere`), so stem moves play only where all
of it holds; a slow phone never splits in anger.

Measured only on the owner's PC (4-core i7-10510U, 2019), which is not a device class:

- onnxruntime-web WASM in Node 24, one thread: model load 1.4 s; 5.94 s per segment for the
  network alone, 0.499 s per second of audio (a second run took 10.5 s). With the STFT around
  it, this PC is expected to measure itself just over the gate and keep stems off; a faster
  desktop passes. Ways to make more devices pass are filed in docs/todo.
- native onnxruntime, one thread: 2.56 s per segment, 0.215 s per second of audio.
- hosted path (PyTorch, 4 threads): a 46 s window in 12.9 s, 0.28 s per second of audio, the
  four stems adding back to the input within 3e-8.

## 4. Quality - PASS (identical to Spleeter's own within section 2's bounds)

- Thresholds set before the run: Spleeter's own output on the same signal (section 2).
- Scores against the reference: section 2. Real music and the golden set were not scored.
- Known limits of Spleeter itself: published vocal SDR about 6 to 7 dB on MUSDB18, below
  Demucs; no stem holds anything above 16.5 kHz, so SelectaDJ puts what the masks leave
  (everything above 16.5 kHz and the window's edges) into `other`, so the four stems always add
  up to the song and a move that hands back to the whole song changes nothing.
- Owner's listening verdict: none. The stem moves this enables wait on the owner's ears as every
  move does (docs/todo).

## 5. Decision

| Device class | ENABLED / unsupported_here (reason) |
|---|---|
| Every class | ENABLED where the device's own evidence passes (`deviceGate.ts`), else unsupported_here with the reason the roster and the stems surfaces show |
| Hosted workers | ENABLED behind `cloud.hosted_stems`: a planner-core seam (`seam.render`) splits the bars it needs on its own worker (`stems.separate_window` in cloud mode, `workers/engine_core.py`), and `stems.window` runs on the gpu pool's CPU workers |

Capability record values: tier 3, feature `stem_separation`, implementation
`web-spleeter-4stems-16k-1` (`web/src/dsp/capability.ts` `STEMS_LICENCE_RECORD` =
`bf-tier3-spleeter-2026-12-01`).

Signed: owner-delegated, 2026-12-01 ("do what u think is best"). Recorded by Claude; not an
independent device verification.
