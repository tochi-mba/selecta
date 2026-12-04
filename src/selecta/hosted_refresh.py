"""A stored hosted analysis refreshed in place when the analysis moves on (audit C11).

A hosted analysis is filed under a pinned key (`config.ANALYSIS_KEY_VERSION`) and its artifact's
provenance names what made it: the analysis version and the features revision
(`config.FEATURES_REVISION`, the bar features it holds; 2 brought the tone bars). Before, a new
analysis version filed every analysis under a new key that no song had yet, so every song waited
unready and every mix stayed blocked until it was measured again; and the facts kept from the old
file were never replaced.

Now an analysis older than this code is still ready, and `due` says it wants a refresh: the same
`analyse.song` job (`spec`), keeping the beats the older analysis found (`earlier_analysis`, so
Beat This never runs again and only the bar features, key and loudness are measured), on the
speculative lane (after everything a member is waiting for), never paid from the daily allowance
(the song paid for its analysis once), and tried once per version: if it fails, the older
analysis stands. When it lands, the artifact is replaced in place and the song's facts follow
(`hosted_facts.keep` takes a newer analysis over facts kept from an older one).

While the refresh waits or runs, the song's latest job is the refresh, so what the first
analysis answered (tempo, key, loudness, audio id) rides along in its input and `result_of` reads
it from there.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from selecta.config import ANALYSIS_VERSION, FEATURES_REVISION
from selecta.scheduling.policy import Lane

log = logging.getLogger(__name__)

CURRENT: dict[str, int] = {"analysis": ANALYSIS_VERSION, "features": FEATURES_REVISION}
"""What this code's analysis is, as an analysis artifact's provenance names it."""
KEPT_RESULT = ("bpm", "camelot", "lufs", "peak_db", "audio_id")
"""What the first analysis answered that pages and mixes read from the song's latest job."""
TERMINAL = frozenset({"succeeded", "cancelled", "failed", "quarantined"})


def _whole(value: Any, default: int) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def made_with(artifact: Mapping[str, Any]) -> tuple[int, int]:
    """(analysis version, features revision) an analysis artifact names; a revision not named
    is the first (every analysis before the tone bars)."""
    versions = (artifact.get("provenance") or {}).get("versions") or {}
    return _whole(versions.get("analysis"), 0), _whole(versions.get("features"), 1)


def current(artifact: Mapping[str, Any]) -> bool:
    """Whether this analysis is as new as this code's."""
    return made_with(artifact) >= (ANALYSIS_VERSION, FEATURES_REVISION)


def due(artifact: Mapping[str, Any] | None, job: Mapping[str, Any] | None) -> bool:
    """Whether a stored analysis wants a refresh now: older than this code's, no job of its own
    under way, and no refresh to these versions tried yet."""
    if artifact is None or current(artifact):
        return False
    if job is None:
        return True
    if str(job["state"]) not in TERMINAL:
        return False
    return ((job.get("input_ref") or {}).get("refresh") or {}).get("to") != CURRENT


def spec(base, artifact: Mapping[str, Any], job: Mapping[str, Any] | None):
    """The refresh job: `base` (the song's `hosted_render._analysis_spec`) keeping the older
    analysis's beats, on the speculative lane, with what its latest job answered."""
    keys = artifact.get("keys")
    key = str(keys[0]) if isinstance(keys, list) and keys else str(keys)
    models = (artifact.get("provenance") or {}).get("models") or {}
    before = result_of(job)
    ref = dict(base.input_ref)
    ref["objects"] = [*ref.get("objects", []), key]
    ref["earlier_analysis"] = {"key": key, "beats": str(models.get("beats") or "small0")}
    ref["refresh"] = {
        "to": dict(CURRENT),
        "result": {name: before[name] for name in KEPT_RESULT if name in before},
    }
    return replace(base, input_ref=ref, lane=Lane.SPECULATIVE)


def queue(work, base, artifact: Mapping[str, Any], job: Mapping[str, Any] | None) -> bool:
    """Ask for one refresh; True when a job was made. Never raises: the song is ready anyway."""
    try:
        made = spec(base, artifact, job)
        job_id, _why = work.submit(made) if job is None else work.renew(made, job["id"])
    except Exception:  # noqa: BLE001 - a refresh is extra; the next prepare asks again
        log.exception("The analysis refresh for %s was not queued", base.idempotency_key)
        return False
    return job_id is not None


def result_of(job: Mapping[str, Any] | None) -> dict[str, Any]:
    """A song's latest analysis job's answer, or, while a refresh waits or after one failed,
    what the analysis it refreshes answered."""
    if job is None:
        return {}
    found = job.get("result") or {}
    if found:
        return dict(found)
    return dict(((job.get("input_ref") or {}).get("refresh") or {}).get("result") or {})


__all__ = ["CURRENT", "current", "due", "made_with", "queue", "result_of", "spec"]
