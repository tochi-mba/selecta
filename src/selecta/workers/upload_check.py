"""`upload.check`: an uploaded file's check, on a cpu-light worker (`storage.upload_checks`).

Input reference (from the API, `upload_checks.spec_for`): `{"session_id", "staged", "size",
"sha256"?, "audio_id": bool, "flags"}`. Slot 0 of the claim is the staged file, signed by the
gateway for this job alone. The check is the API's own, unchanged: `storage.sandbox.
probe_in_sandbox` with its default limits, in a fresh isolated child (`storage.audio_check`), so
the same file gets the same answer and the same refusal code wherever it is checked. The worker
only reads; the gateway keeps or refuses the file from the answer:

- `{"ok": true, "probe": {...}, "audio_id": str | None}`: the file is real audio;
- `{"ok": false, "code": str}`: refused, with the sandbox's stable code (`unreadable_audio` for
  anything else the probe raised, as the API answers).

A download that fails is tried again (`TransientError`), and so is a check that found every slot
taken (`sandbox.Busy`, which says nothing about the file). The downloaded size must be the
declared one, the size the server already checked when the upload finished.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from selecta.work.model import Job
from selecta.workers.context import InputInvalid, JobContext, TransientError

SESSION = re.compile(r"[A-Za-z0-9_-]{1,64}")


def check_upload(job: Job, ctx: JobContext) -> dict[str, Any]:
    from selecta.storage import upload_checks
    from selecta.storage.sandbox import Busy, probe_in_sandbox

    ref = job.input_ref
    if not isinstance(ref, Mapping) or not isinstance(ref.get("session_id"), str):
        raise InputInvalid("An upload check names the upload it checks.")
    if not SESSION.fullmatch(ref["session_id"]):
        raise InputInvalid("An upload check names an upload id SelectaDJ doesn't use.")
    size = ref.get("size")
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise InputInvalid("An upload check says how big the file is.")
    ctx.check_in()
    # its own folder: the sandbox's child runs in the file's folder and sees nothing else
    folder = ctx.scratch / "upload"
    folder.mkdir(parents=True, exist_ok=True)
    staged = ctx.download_input(0, folder / "source.audio")
    if staged.stat().st_size != size:
        raise TransientError("The staged upload was not the size the server declared.")
    ctx.progress(1, 3)
    ctx.check_in()
    try:
        probe = probe_in_sandbox(staged)
    except Busy as busy:
        raise TransientError(str(busy)) from busy
    except Exception as error:  # noqa: BLE001 - a refusal is the answer, never a crash
        verdict = upload_checks.verdict_of_error(error)
        ctx.progress(3, 3)
        return {"ok": False, "code": verdict.code}
    ctx.progress(2, 3)
    ctx.check_in()
    audio_id = None
    if ref.get("audio_id") is True:
        from selecta.library.audio_identity import audio_id as read_audio_id

        try:
            audio_id = read_audio_id(staged)
        except Exception:  # noqa: BLE001 - an unreadable id only means the file hash decides
            audio_id = None
    staged.unlink(missing_ok=True)
    ctx.progress(3, 3)
    return {"ok": True, "probe": upload_checks.probe_json(probe), "audio_id": audio_id}


__all__ = ["check_upload"]
