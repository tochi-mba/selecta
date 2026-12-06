"""Cloud playback proxy and upload check handlers; inputs are downloaded only through the gateway.

``play.proxy`` input_ref requires ``source_sha256`` and ``sample_rate`` (the analysis
PCM rate: every producer asks for 44.1 kHz, `proxies.PLAYBACK_RATE`). Input URL slot zero must
be the matching original. No paths or URLs from
input_ref are passed to ffmpeg. Outputs are 24-bit lossless FLAC.

``play.lite`` (`cloud.data_saver`, `hosted_lite`) makes a compressed copy of input slot zero (a
song's original or a clip, matching ``source_sha256``): Opus at 160 kb/s in Ogg, at 48 kHz, its
pre-skip and exact length recorded in the stream so a copy keeps its source's sample positions.

``song.tags`` (`storage.name_from_tags`) reads a stored original's own names in the upload
sandbox, for a song uploaded before tags were read; the gateway names the song from them.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path

from selecta.work.model import Job
from selecta.work.provenance import build as build_provenance
from selecta.workers.context import Handler, InputInvalid, JobContext, TransientError, run_tool

PROXY_VERSION = 2  # equals work/proxies.py; 2 is fixed 4096-sample frames (see there)


def playback_proxy(job: Job, ctx: JobContext, *, ffmpeg: str = "ffmpeg") -> dict:
    ref = job.input_ref
    if not isinstance(ref, Mapping):
        raise InputInvalid("Playback proxy input must be an object.")
    source_hash = ref.get("source_sha256")
    rate = ref.get("sample_rate")
    if not isinstance(source_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        raise InputInvalid("Playback proxy requires the original SHA-256.")
    if isinstance(rate, bool) or not isinstance(rate, int) or not 8000 <= rate <= 192000:
        raise InputInvalid("Playback proxy requires a valid analysis sample rate.")
    ctx.check_in()
    source = ctx.download_input(0, ctx.scratch / "original.audio")
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            ctx.check_in()
            digest.update(chunk)
    if digest.hexdigest() != source_hash:
        raise InputInvalid("Playback source checksum does not match the job.")
    output = ctx.scratch / "playback.flac"
    # Local-file protocols only: uploaded playlists must never cause network reads.
    command = [
        ffmpeg, "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file,pipe",
        "-format_whitelist", "wav,flac,mp3,mov,ogg,aac,aiff,ape,wv",
        "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
        "-ar", str(rate), "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample",
        "24", "-frame_size", "4096", "-threads", "1", str(output),
    ]
    run_tool(command, ctx, "The original could not be decoded into a playback file.")
    ctx.check_in()
    hashed = {"source_sha256": source_hash, "sample_rate": rate,
              "proxy_version": PROXY_VERSION, "codec": "flac", "bits": 24}
    input_hash = hashlib.sha256(json.dumps(hashed, sort_keys=True).encode()).hexdigest()
    provenance = build_provenance(
        inputs={"source": source_hash},
        versions={"proxy": PROXY_VERSION},
        settings={"sample_rate": rate, "codec": "flac", "bits": 24},
    )
    artifact = ctx.publish_artifact(
        "playback", input_hash, output, "playback.flac", provenance=provenance,
    )
    ctx.progress(1, 1)
    return {"input_hash": input_hash, "keys": artifact.keys, "sample_rate": rate,
            "size_bytes": artifact.size_bytes, "checksum": artifact.checksum}


def _source(job: Job, ctx: JobContext, what: str, folder: Path | None = None):
    """Input slot zero, checked against the job's `source_sha256`, in `folder` (the scratch
    folder unless named)."""
    ref = job.input_ref
    if not isinstance(ref, Mapping):
        raise InputInvalid(f"{what} input must be an object.")
    source_hash = ref.get("source_sha256")
    if not isinstance(source_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        raise InputInvalid(f"{what} requires the source's SHA-256.")
    ctx.check_in()
    source = ctx.download_input(0, (folder or ctx.scratch) / "source.audio")
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            ctx.check_in()
            digest.update(chunk)
    if digest.hexdigest() != source_hash:
        raise InputInvalid(f"{what} source checksum does not match the job.")
    return source, source_hash


def playback_lite(job: Job, ctx: JobContext, *, ffmpeg: str = "ffmpeg") -> dict:
    """A compressed copy to play on a phone plan (`hosted_lite`, module notes above)."""
    from selecta import hosted_lite

    source, source_hash = _source(job, ctx, "A compressed copy")
    output = ctx.scratch / hosted_lite.NAME
    # Local-file protocols only, as for play.proxy. Stereo at Opus's own 48 kHz: ffmpeg's Ogg
    # muxer writes the encoder's pre-skip and the last page's exact granule position, so a decoder
    # gives back exactly the source's samples (tests/test_hosted_lite.py decodes one back).
    command = [
        ffmpeg, "-nostdin", "-v", "error", "-y", "-protocol_whitelist", "file,pipe",
        "-format_whitelist", "wav,flac,mp3,mov,ogg,aac,aiff,ape,wv",
        "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
        "-ac", "2", "-ar", str(hosted_lite.RATE), "-c:a", "libopus",
        "-b:a", str(hosted_lite.BITRATE), "-vbr", "on", "-application", "audio",
        "-threads", "1", "-f", "ogg", str(output),
    ]
    run_tool(command, ctx, "The source could not be decoded into a compressed copy.")
    ctx.check_in()
    made, input_hash = hosted_lite.identity(source_hash)
    artifact = ctx.publish_artifact(hosted_lite.KIND, input_hash, output, hosted_lite.NAME,
                                    provenance=made)
    ctx.progress(1, 1)
    return {"input_hash": input_hash, "keys": artifact.keys, "size_bytes": artifact.size_bytes,
            "checksum": artifact.checksum}


def song_tags(job: Job, ctx: JobContext) -> dict:
    """A stored song's own title, artist, album, genre and year (`storage.name_from_tags`), read
    by the upload sandbox's child without decoding the file. A file the child refuses has no
    names to give: the answer is empty and the song keeps its name. A sandbox that cannot start
    fails the job, so the file is not taken as read."""
    from selecta.storage.sandbox import Busy, Rejected, tags_in_sandbox

    ref = job.input_ref
    song_id = ref.get("song_id") if isinstance(ref, Mapping) else None
    if isinstance(song_id, bool) or not isinstance(song_id, int):
        raise InputInvalid("A song's tags job names its song.")
    # its own folder: the sandbox's child runs in the file's folder and sees nothing else
    folder = ctx.scratch / "tags"
    folder.mkdir(parents=True, exist_ok=True)
    source, _ = _source(job, ctx, "A song's tags", folder)
    try:
        tags = tags_in_sandbox(source)
    except Busy as busy:
        raise TransientError(str(busy)) from busy
    except Rejected:
        tags = None  # refused or too much for the child: no names to give
    ctx.progress(1, 1)
    return {"tags": tags or {}}


def _check_upload(job: Job, ctx: JobContext) -> dict:
    # imported on its first job, so a worker starts as light as it did
    from selecta.workers.upload_check import check_upload

    return check_upload(job, ctx)


def handlers(*, ffmpeg: str = "ffmpeg") -> dict[str, Handler]:
    return {
        "play.proxy": lambda job, ctx: playback_proxy(job, ctx, ffmpeg=ffmpeg),
        # a compressed copy for phones (`cloud.data_saver`): claimed only while its flag is on
        "play.lite": lambda job, ctx: playback_lite(job, ctx, ffmpeg=ffmpeg),
        # names for a song uploaded before tags were read (`storage.name_from_tags`)
        "song.tags": song_tags,
        # an uploaded file's check (`storage.upload_checks`): the sandbox finds ffmpeg itself
        "upload.check": _check_upload,
    }
