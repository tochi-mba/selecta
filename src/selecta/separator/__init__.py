"""The commercially clean stem separator Cloud uses: Spleeter's 4-stem model (Deezer, MIT).

`checkpoint` reads Deezer's TensorFlow checkpoint without TensorFlow; `spleeter` rebuilds the
network in PyTorch and runs the whole separation (the hosted `stems.window` handler,
`workers.stems_window`), and is what `tools/spleeter_onnx_export.py` exports for browsers.
Licence: docs/saas/licence-register.md (`spleeter.4stems`) and
docs/verification/bf-tier3-spleeter-2026-12-01.md.
"""
