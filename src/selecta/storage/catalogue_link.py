"""An accepted upload joins the account's catalogue at once (staging walkthrough, item 13).

The browser-first Cloud shell lists the catalogue (`local_songs`), not the hosted assets, so an
upload that only became an `assets` row was stored but appeared nowhere. When an upload is
accepted, its song is registered in the catalogue by its content hash, through the catalogue's own
`register_songs` (one row per hash: the same file already imported on a device is the same song,
and grouping copies stays that module's job). The shell then lists it, marks it as stored in Cloud
(its hosted-copy check matches the hash) and plays it from the stored copy. With
`storage.upload_identity` the song is also found by the song the upload named, its other known
hashes and its audio id (`storage.upload_identity`).

The title, artist, album, genre and year come from the file's own tags, read when the upload is
checked (`audio_check._song_tags`). A file without a title or artist tag is named from its file
name: "Artist - Title.mp3" is split at the first " - "; anything else is the title with the
artist unknown.
"""

from __future__ import annotations

import logging
import re

from sqlalchemy.engine import Connection

log = logging.getLogger(__name__)

UNKNOWN_ARTIST = "Unknown artist"
_EXTENSION = re.compile(r"\.[A-Za-z0-9]{2,5}$")
# Leading track numbers from ripped filenames ("015. Harry Styles - ...", "01 - Wizkid - ...",
# "04_Burna Boy - ...") without touching numeric artist names like "21 Savage" or "50 Cent".
_LEADING_TRACK = re.compile(r"^(?:\d{1,3}(?:\.\s*|_\s*|\)\s*|\s+[-–]\s+))+")


def clean_leading_track(value: str) -> str:
    """Strip a leading track number prefix while preserving numeric artist names."""
    cleaned = _LEADING_TRACK.sub("", value.strip()).strip()
    return cleaned or value.strip()


def title_and_artist(file_name: str) -> tuple[str, str]:
    """("Call on Me", "Adekunle Gold") from "015. Adekunle Gold - Call on Me.mp3"."""
    stem = _EXTENSION.sub("", file_name.strip()).strip() or "Untitled"
    stem = clean_leading_track(stem) or stem
    artist, sep, title = stem.partition(" - ")
    if sep and artist.strip() and title.strip():
        return title.strip()[:512], clean_leading_track(artist)[:512]
    return stem[:512], UNKNOWN_ARTIST


def named(file_name: str, tags: dict[str, str] | None) -> dict[str, object]:
    """What an uploaded song is called: its own tags first, the file name for what they lack."""
    tags = tags or {}
    title, artist = title_and_artist(file_name)
    if tags.get("title"):
        # a tagged title with no artist tag keeps the artist the file name gave, if any
        title = tags["title"][:512]
    if tags.get("artist"):
        artist = tags["artist"][:512]
    found: dict[str, object] = {"title": title, "artist": artist}
    if tags.get("album"):
        found["album"] = tags["album"][:512]
    if tags.get("genre"):
        found["genre"] = tags["genre"][:128]
    year = (tags.get("year") or "")[:4]
    if year.isdigit() and 1900 <= int(year) <= 2200:
        found["release_year"] = int(year)
    return found


def _name_from_tags(conn: Connection, workspace_id: str, song_id: int | None,
                    file_name: str, tags: dict[str, str] | None) -> None:
    """A song that was named from a file name (its artist is still unknown) takes the names its
    file carries, so uploading it again puts right what an earlier upload guessed. A song with
    an artist keeps every word it has: those came from tags or from the member."""
    import sqlalchemy as sa

    from selecta.local_media.schema import local_songs

    if song_id is None or not (tags or {}).get("artist"):
        return
    try:
        with conn.begin_nested():
            conn.execute(
                sa.update(local_songs)
                .where(local_songs.c.workspace_id == workspace_id, local_songs.c.id == song_id,
                       local_songs.c.artist == UNKNOWN_ARTIST)
                .values(**named(file_name, tags))
            )
    except Exception:  # noqa: BLE001 - a naming problem never loses the stored file
        log.exception("upload.catalogue_link could not name song %s from its tags", song_id)


def register_upload(
    conn: Connection, workspace_id: str, *, sha256: str, file_name: str,
    duration_s: float | None, codec: str | None, sample_rate: int | None,
    song_id: int | None = None, audio_id: str | None = None,
    tags: dict[str, str] | None = None,
) -> int | None:
    """Add the uploaded song to the catalogue, or find it there. Returns its catalogue id. A
    failure is logged and leaves the upload accepted: the file is safe either way.

    With `storage.upload_identity` the song the upload named (`song_id`, already checked), the
    song's other known hashes and the audio id the server read (`audio_id`) find it too
    (`upload_identity.register`)."""
    import sqlalchemy as sa

    from selecta.local_media import store
    from selecta.local_media.schema import local_songs
    from selecta.storage import upload_identity

    if upload_identity.on():
        new = {"content_sha256": sha256.lower(), **named(file_name, tags),
               "duration_s": duration_s, "codec": codec, "sample_rate": sample_rate}
        try:
            with conn.begin_nested():
                found = upload_identity.register(conn, workspace_id, sha=sha256.lower(), new=new,
                                                 song_id=song_id, audio_id=audio_id)
            _name_from_tags(conn, workspace_id, found, file_name, tags)
            return found
        except Exception:  # noqa: BLE001 - the stored file must not be lost over its listing
            log.exception("upload.catalogue_link failed for workspace %s", workspace_id)
            return None
    # already in the catalogue (imported on a device, or uploaded before): keep its own title and
    # artist, which came from the file's tags, rather than ones guessed from a file name
    known = conn.execute(
        sa.select(local_songs.c.id, local_songs.c.deleted_at)
        .where(local_songs.c.workspace_id == workspace_id,
               local_songs.c.content_sha256 == sha256.lower())
    ).first()
    if known is not None and known.deleted_at is None:
        _name_from_tags(conn, workspace_id, int(known.id), file_name, tags)
        return int(known.id)
    song = {"content_sha256": sha256.lower(), **named(file_name, tags),
            "duration_s": duration_s, "codec": codec, "sample_rate": sample_rate}
    try:
        with conn.begin_nested():
            answers = store.register_songs(conn, workspace_id, [song])
    except Exception:  # noqa: BLE001 - the stored file must not be lost over its listing
        log.exception("upload.catalogue_link failed for workspace %s", workspace_id)
        return None
    return int(answers[0]["song_id"]) if answers else None


__all__ = ["UNKNOWN_ARTIST", "named", "register_upload", "title_and_artist"]
