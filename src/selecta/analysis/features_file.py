"""Reading a stored features file: numpy and nothing else.

The Cloud API reads songs' arrays to plan with (`engine_store.songs`); it never analyses.
`read_features` lived in `analysis.pipeline`, whose own imports load the beat tracker with
torch, librosa and scipy, so the first planning request an API process answered took it from
128 MB to 359 MB (measured 2026-11-30, on an instance with 512 MB). `analysis.pipeline` still
offers the name; anything that only reads imports it from here.
`tests/test_cloud_api_import_weight.py` holds the API to that.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


def read_features(path: Path, names: tuple[str, ...] | None = None) -> dict[str, np.ndarray]:
    """The arrays in one features file, or only `names` of them."""
    with np.load(path) as data:
        wanted = data.files if names is None else [name for name in names if name in data.files]
        return {name: data[name] for name in wanted}


__all__ = ["read_features"]
