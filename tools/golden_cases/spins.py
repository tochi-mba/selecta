"""Device-render golden cases: backspin, reverse swell, the browser key move and vinyl brake,
lane L6; cases `backspin`, `reverse-reverb`, `key-move` (family b, perceptual) and
`vinyl-brake`.

Effects named in the script's `fx` (`render.script.EFFECTS`), rendered at parity
by dsp.py and engine.ts.
The lane's cases go here (module notes in golden_cases/__init__.py); the foundation has none.
"""

from __future__ import annotations


def songs(kit) -> list[dict]:
    """Synthetic songs this lane adds after the core five."""
    return []


def cases(kit, by_name: dict[str, dict]) -> list[dict]:
    """This lane's cases."""
    return []
