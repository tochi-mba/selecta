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
artist unknown. Songs uploaded before tags were read are named from their stored files' tags by
`name_from_tags`. `names_of` answers what the catalogue calls each stored file's song, for the
hosted card (`hosted_render.songs_status`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable

from sqlalchemy.engine import Connection

log = logging.getLogger(__name__)

UNKNOWN_ARTIST = "Unknown artist"
_EXTENSION = re.compile(r"\.[A-Za-z0-9]{2,5}$")
_TRAILING_DATE = re.compile(r"[\s_-]*\d{2}-\d{2}-\d{4}$")
# Leading track numbers from ripped filenames ("015. Harry Styles - ...", "01 - Wizkid - ...",
# "04_Burna Boy - ...", disc+track "1 02 Nakupenda", zero-padded "030 Davido ...") without
# touching numeric artist names or titles like "21 Savage", "50 Cent", or "99".
_LEADING_TRACK = re.compile(
    r"^(?:(?:\d\s+\d{2}\s+(?=[A-Za-z0-9]))|(?:0\d{2}\s+(?=[A-Za-z0-9]))|(?:\d{1,3}(?:\.\s*|_\s*|\)\s*|\s+[-\u2013\u2014]\s+)))+"
)


def clean_leading_track(value: str) -> str:
    """Strip a leading track number prefix while preserving numeric artist names."""
    cleaned = _LEADING_TRACK.sub("", value.strip()).strip()
    return cleaned or value.strip()


def tidy_title(title: str, artist: str) -> str:
    """A tagged title without the file's track number or a repeat of its own artist:
    "019 - Tiesto - Beautiful Places" by Tiesto is "Beautiful Places". A title
    that is only the artist, or only a number, is kept as it was."""
    original = title.strip()
    cleaned = clean_leading_track(original)
    name = (artist or "").strip()
    if name and name != UNKNOWN_ARTIST:
        for sep in (" - ", " \u2013 ", " \u2014 "):
            head, found, rest = cleaned.partition(sep)
            if found and head.strip().casefold() == name.casefold() and rest.strip():
                cleaned = rest.strip()
                break
    return cleaned or original


def title_and_artist(file_name: str) -> tuple[str, str]:
    """("Call on Me", "Adekunle Gold") from "015. Adekunle Gold - Call on Me.mp3"."""
    stem = _EXTENSION.sub("", file_name.strip()).strip() or "Untitled"
    stem = _TRAILING_DATE.sub("", stem).strip() or stem
    stem = clean_leading_track(stem) or stem
    artist, sep, title = stem.partition(" - ")
    if sep and artist.strip() and title.strip():
        return title.strip()[:512], clean_leading_track(artist)[:512]
    return stem[:512], UNKNOWN_ARTIST


def _resolve_tag_names(file_name: str, tags: dict[str, str]) -> tuple[str, str]:
    from selecta.local_media import versions

    title, artist = title_and_artist(file_name)
    raw_artist = (tags.get("artist") or "").strip()
    if raw_artist and not versions.is_placeholder_artist(raw_artist):
        return (tags["title"][:512] if tags.get("title") else title), raw_artist[:512]
    if not tags.get("title"):
        return title, artist
    split_t, split_a = title_and_artist(f"{tags['title']}.tag")
    if split_a != UNKNOWN_ARTIST:
        return split_t, split_a
    stem = _EXTENSION.sub("", file_name.strip()).strip()
    if artist == UNKNOWN_ARTIST or tags["title"].strip() != stem:
        title = tags["title"][:512]
    return title, artist


def named(file_name: str, tags: dict[str, str] | None) -> dict[str, object]:
    """What an uploaded song is called: its own tags first, the file name for what they lack."""
    tags = tags or {}
    title, artist = _resolve_tag_names(file_name, tags)
    found: dict[str, object] = {"title": tidy_title(title, artist), "artist": artist}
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
    except Exception:  # a naming problem never loses the stored file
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

    from selecta.local_media import store, versions
    from selecta.local_media.schema import local_songs
    from selecta.storage import upload_identity

    meta = named(file_name, tags)

    def _regroup_uploaded() -> None:
        tk = versions.title_key(str(meta["title"]), str(meta["artist"]))
        if tk:
            versions.regroup_versions(conn, workspace_id, only_titles={tk})

    if upload_identity.on():
        new = {"content_sha256": sha256.lower(), **meta,
               "duration_s": duration_s, "codec": codec, "sample_rate": sample_rate}
        try:
            with conn.begin_nested():
                found = upload_identity.register(conn, workspace_id, sha=sha256.lower(), new=new,
                                                 song_id=song_id, audio_id=audio_id)
                _regroup_uploaded()
            _name_from_tags(conn, workspace_id, found, file_name, tags)
            return found
        except Exception:  # the stored file must not be lost over its listing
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
    song = {"content_sha256": sha256.lower(), **meta,
            "duration_s": duration_s, "codec": codec, "sample_rate": sample_rate}
    try:
        with conn.begin_nested():
            answers = store.register_songs(conn, workspace_id, [song])
            _regroup_uploaded()
    except Exception:  # the stored file must not be lost over its listing
        log.exception("upload.catalogue_link failed for workspace %s", workspace_id)
        return None
    return int(answers[0]["song_id"]) if answers else None


HASHES_AT_ONCE = 500


def names_of(conn: Connection, workspace_id: str,
             shas: Iterable[str]) -> dict[str, dict[str, str | None]]:
    """What the catalogue calls the song each file hash names: {sha: {"title", "artist"}}, the
    artist None while it is unknown. A hash names a song as `upload_identity` reads it: the
    song's own hash first, then another hash known for it; a removed song names nothing. A few
    reads for the whole list, not one a song."""
    import sqlalchemy as sa

    from selecta.local_media.hashes_schema import local_song_hashes
    from selecta.local_media.schema import local_songs

    def words(row) -> dict[str, str | None]:
        return {"title": row.title, "artist": None if row.artist == UNKNOWN_ARTIST else row.artist}

    found: dict[str, dict[str, str | None]] = {}
    wanted = sorted({sha.lower() for sha in shas if sha})
    for start in range(0, len(wanted), HASHES_AT_ONCE):
        batch = wanted[start : start + HASHES_AT_ONCE]
        owned: set[str] = set()
        for row in conn.execute(
            sa.select(local_songs.c.content_sha256, local_songs.c.title, local_songs.c.artist,
                      local_songs.c.deleted_at)
            .where(local_songs.c.workspace_id == workspace_id,
                   local_songs.c.content_sha256.in_(batch))
        ):
            owned.add(row.content_sha256)
            if row.deleted_at is None:
                found[row.content_sha256] = words(row)
        others = [sha for sha in batch if sha not in owned]
        if not others:
            continue
        for row in conn.execute(
            sa.select(local_song_hashes.c.content_sha256, local_songs.c.title,
                      local_songs.c.artist)
            .select_from(local_song_hashes.join(local_songs, sa.and_(
                local_songs.c.workspace_id == local_song_hashes.c.workspace_id,
                local_songs.c.id == local_song_hashes.c.song_id)))
            .where(local_song_hashes.c.workspace_id == workspace_id,
                   local_song_hashes.c.content_sha256.in_(others),
                   local_songs.c.deleted_at.is_(None))
        ):
            found[row.content_sha256] = words(row)
    return found


__all__ = ["UNKNOWN_ARTIST", "named", "names_of", "register_upload", "title_and_artist"]
