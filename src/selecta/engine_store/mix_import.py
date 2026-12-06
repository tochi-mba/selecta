"""Cloud's older mixes, brought into the account's drafts once (engine-store-mixes.md).

Two older Cloud mix models fold into the Desktop's model, one way:

- **Recipes** (`local_media.recipes`, a device-music account's mixes): each recipe's latest
  revision becomes one draft with the same name (numbered when taken), its songs in order, and the
  move a member chose for a seam kept as that seam's `{"move": ...}`. The account's current recipe
  (`local_current_mix`) becomes the current mix, once, and only when the current mix is empty.
- **Cloud mixes** (`cloud_mixes`, `/cloud-mixes`, uploaded music): each one's latest revision
  becomes a draft whose songs are the catalogue songs with the same content hash, on the first
  use of the account mix routes, as recipes are. Its earlier versions become the draft's earlier
  revisions, oldest first (`drafts.history`, what the editor's Undo steps back through), so the
  older Make a Mix page's Restore version has a place now that page is gone (T-20261126-6080).
  The editor keeps `mix.UNDO_DEPTH` revisions, so a mix with more versions brings in its latest
  ones; a draft imported before this has its versions put under its own revisions once
  (`cloud_versions`).

The rule: `mix_imports` records each source once, so running again changes nothing, and a draft
that was deleted is never brought back. Nothing here changes or deletes a recipe or a Cloud mix
revision; they stay where they are and the old routes keep reading them. A song since removed
from the catalogue stays in the draft's items and drops out when it is read, as on Desktop.
"""

from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.engine_store import EngineStore
from selecta.engine_store.mixes import StoreMixes, now
from selecta.engine_store.schema import mix_imports, queue

RECIPE, CLOUD_MIX, CURRENT = "recipe", "cloud_mix", "current"
# a Cloud mix whose earlier versions are in its draft's revisions (source is at most 16 characters)
CLOUD_VERSIONS = "cloud_versions"
UNNAMED = "Imported mix"


def _imported(connection: Connection, store: EngineStore, source: str) -> set[str]:
    return set(
        connection.execute(
            sa.select(mix_imports.c.source_id).where(
                store.mine(mix_imports), mix_imports.c.source == source
            )
        ).scalars()
    )


def _record(connection: Connection, store: EngineStore, source: str, key: str, draft: int | None):
    connection.execute(
        sa.insert(mix_imports).values(
            workspace_id=store.workspace_id,
            source=source,
            source_id=key,
            draft_id=draft,
            imported_at=now(),
        )
    )


def _latest_recipes(connection: Connection, workspace_id: str) -> list[tuple[Any, float]]:
    """Each recipe's latest revision that reads as a contract, oldest first."""
    from selecta.local_media.recipe_schema import local_recipes
    from selecta.mix_contract import ContractError, from_json

    rows = connection.execute(
        sa.select(local_recipes.c.mix_id, local_recipes.c.contract, local_recipes.c.created_at)
        .where(local_recipes.c.workspace_id == workspace_id)
        .order_by(local_recipes.c.mix_id, local_recipes.c.number)
    ).all()
    latest: dict[str, tuple[Any, float]] = {}
    for row in rows:
        try:
            latest[row.mix_id] = (from_json(row.contract), float(row.created_at))
        except (ContractError, KeyError, TypeError, ValueError):
            continue  # a damaged revision is never served, so never imported
    return sorted(latest.values(), key=lambda pair: (pair[1], pair[0].mix_id))


def recipe_items(contract: Any) -> list[list]:
    """A recipe's songs as a draft's items: [song id, seam settings JSON or None, unlocked]."""
    moves = {}
    for seam in contract.seams:
        move = json.loads(seam.settings).get("move")
        if isinstance(move, str) and move and move != "auto":
            moves[seam.into] = json.dumps({"move": move})
    return [[int(song.id), moves.get(at), 0] for at, song in enumerate(contract.songs)]


def _draft_from(mixes: StoreMixes, name: str, items: list[list]) -> int:
    from selecta import mix

    chosen = mix.unique_name(mixes, mix._clean_name(name) or UNNAMED)
    return mixes.insert_draft(chosen, json.dumps(items))


def draft_id_for_recipe(
    connection: Connection, workspace_id: str, recipe_mix_id: str
) -> int | None:
    """The account draft id linked to a recipe in `mix_imports`, when one still exists."""
    row = connection.execute(
        sa.select(mix_imports.c.draft_id).where(
            mix_imports.c.workspace_id == workspace_id,
            mix_imports.c.source == RECIPE,
            mix_imports.c.source_id == recipe_mix_id,
        )
    ).first()
    if row is None or row.draft_id is None:
        return None
    store = EngineStore(connection.engine, workspace_id)
    mixes = StoreMixes(connection, store)
    return int(row.draft_id) if mixes.items_of(int(row.draft_id)) is not None else None


def sync_committed_mix(
    connection: Connection,
    workspace_id: str,
    recipe_mix_id: str,
    name: str,
    song_ids: list[int],
    *,
    played: bool,
) -> int | None:
    """Mirror a committed Lucy recipe into the account's `EngineStore` tables in the same
    transaction so `GET /api/mix` and `GET /api/drafts` reflect it immediately and `import_recipes`
    never duplicates it. Returns the draft id when saved as a draft, or None when made current."""
    from selecta import mix as mix_ops
    from selecta.cloud_brain import mix_current, mixes_routes
    from selecta.local_media.schema import local_songs

    store = EngineStore(connection.engine, workspace_id)
    mixes = StoreMixes(connection, store)
    present = set(
        connection.execute(
            sa.select(local_songs.c.id).where(
                store.mine(local_songs),
                local_songs.c.id.in_(song_ids or [-1]),
                local_songs.c.deleted_at.is_(None),
            )
        ).scalars()
    )
    kept = [(sid, None, 0) for sid in song_ids if sid in present]
    clean_name = mix_ops._clean_name(name) or UNNAMED
    existing = connection.execute(
        sa.select(mix_imports.c.draft_id).where(
            store.mine(mix_imports),
            mix_imports.c.source == RECIPE,
            mix_imports.c.source_id == recipe_mix_id,
        )
    ).first()

    if played:
        before = mix_ops._items(mixes)
        before_name = mix_ops.mix_name(mixes)
        if before:
            same = json.dumps([list(item) for item in before])
            if not mixes.any_draft_with(same):
                mix_ops.create_draft(mixes, before_name, before)
        mix_ops.remember(mixes, f"playing {clean_name}")
        # each seam kept where it still joins the same two songs, as a new order from the page
        # keeps it (`PUT /api/mix/order`): Save and play no longer drops every transition
        mixes.write_queue(mixes_routes.reordered(before, [item[0] for item in kept]))
        mixes.set_preference("mix_name", clean_name)
        if existing is None:
            _record(connection, store, RECIPE, recipe_mix_id, None)
        if not _imported(connection, store, CURRENT):
            _record(connection, store, CURRENT, recipe_mix_id, None)
        mix_current.told(mixes, mixes_routes.payload(mixes), None)
        return None

    if existing is not None and existing.draft_id is not None:
        draft_id = int(existing.draft_id)
        if mixes.items_of(draft_id) is not None:
            mixes.write_draft_items(draft_id, json.dumps([list(item) for item in kept]))
            return draft_id
    draft_id = _draft_from(mixes, clean_name, [list(item) for item in kept])
    if existing is None:
        _record(connection, store, RECIPE, recipe_mix_id, draft_id)
    else:
        connection.execute(
            sa.update(mix_imports)
            .where(
                store.mine(mix_imports),
                mix_imports.c.source == RECIPE,
                mix_imports.c.source_id == recipe_mix_id,
            )
            .values(draft_id=draft_id)
        )
    return draft_id


def import_recipes(store: EngineStore) -> int:
    """Bring each recipe not yet imported in as a draft, and the current recipe in as the current
    mix. Returns how many drafts were made. Cheap when there is nothing new: one look, no write."""
    from selecta.local_media.recipe_schema import local_recipes

    with store.read() as connection:
        known = _imported(connection, store, RECIPE)
        held = set(
            connection.execute(
                sa.select(local_recipes.c.mix_id)
                .where(local_recipes.c.workspace_id == store.workspace_id)
                .distinct()
            ).scalars()
        )
        current_done = bool(_imported(connection, store, CURRENT))
    if held <= known and current_done:
        return 0
    made = 0
    with store.write() as connection:
        mixes = StoreMixes(connection, store)
        known = _imported(connection, store, RECIPE)  # again, inside the write
        for contract, _at in _latest_recipes(connection, store.workspace_id):
            if contract.mix_id in known:
                continue
            draft = _draft_from(mixes, contract.name, recipe_items(contract))
            _record(connection, store, RECIPE, contract.mix_id, draft)
            made += 1
        if not _imported(connection, store, CURRENT):
            _current_from_recipe(connection, store, mixes)
    return made


def _current_from_recipe(connection: Connection, store: EngineStore, mixes: StoreMixes) -> None:
    from selecta.local_media.current_mix_schema import local_current_mix
    from selecta.local_media.schema import local_songs

    pointer = connection.execute(
        sa.select(local_current_mix.c.mix_id).where(store.mine(local_current_mix))
    ).scalar()
    chosen = next(
        (c for c, _at in _latest_recipes(connection, store.workspace_id) if c.mix_id == pointer),
        None,
    )
    held = connection.execute(sa.select(queue.c.position).where(store.mine(queue))).first()
    if chosen is not None and held is None:
        items = recipe_items(chosen)
        present = set(
            connection.execute(
                sa.select(local_songs.c.id).where(
                    store.mine(local_songs),
                    local_songs.c.id.in_([item[0] for item in items]),
                    local_songs.c.deleted_at.is_(None),
                )
            ).scalars()
        )
        # the current mix names catalogue rows by foreign key, so only songs still there go in
        kept = [tuple(item) for item in items if item[0] in present]
        mixes.write_queue(kept)
        mixes.set_preference("mix_name", chosen.name)
    _record(connection, store, CURRENT, pointer or "none", None)


def _catalogue_ids(connection: Connection, store: EngineStore, contracts: list) -> dict[str, int]:
    """The catalogue song for each content hash these revisions use."""
    from selecta.local_media.schema import local_songs

    hashes = sorted(
        {song.sha256 for contract in contracts for song in contract.songs if song.sha256}
    )
    return {
        row.content_sha256: row.id
        for row in connection.execute(
            sa.select(local_songs.c.id, local_songs.c.content_sha256).where(
                store.mine(local_songs),
                local_songs.c.content_sha256.in_(hashes or [""]),
                local_songs.c.deleted_at.is_(None),
            )
        )
    }


def _items(contract: Any, by_hash: dict[str, int]) -> list[list]:
    return [[by_hash[s.sha256], None, 0] for s in contract.songs if s.sha256 in by_hash]


def _put_versions_under(mixes: StoreMixes, draft: int, earlier: list, by_hash: dict[str, int]):
    """A Cloud mix's earlier versions as the draft's oldest revisions, under any it has, so Undo
    reaches them after the draft's own changes; the editor keeps `mix.UNDO_DEPTH`."""
    from selecta import mix

    name = mixes.draft_name(draft)
    versions = [
        {"label": f"the changes after version {contract.number}", "name": name,
         "items": _items(contract, by_hash)}
        for contract in earlier
    ]
    had = json.loads(mixes.draft_row(draft).get("history") or "[]")
    mixes.set_draft_history(draft, json.dumps((versions + had)[-mix.UNDO_DEPTH:]))


def _imported_draft(connection: Connection, store: EngineStore, mix_id: str) -> int | None:
    row = connection.execute(
        sa.select(mix_imports.c.draft_id).where(
            store.mine(mix_imports), mix_imports.c.source == CLOUD_MIX,
            mix_imports.c.source_id == mix_id,
        )
    ).first()
    return None if row is None or row.draft_id is None else int(row.draft_id)


def import_cloud_mixes(store: EngineStore) -> dict[str, int]:
    """Bring each Cloud mix (`/cloud-mixes`) not yet imported in as a draft, its earlier versions
    as the draft's earlier revisions. Its songs are uploaded files (`assets`); each becomes the
    catalogue song with the same content hash, and a file with none is left out and counted. The
    account mix routes call it on each use (`cloud_brain.mixes_routes`, behind
    `cloud.account_mixes`): cheap when there is nothing new, one look and no write."""
    from selecta import cloud_mixes

    with store.read() as connection:
        known = _imported(connection, store, CLOUD_MIX)
        versioned = _imported(connection, store, CLOUD_VERSIONS)
        revisions = cloud_mixes._all_revisions(connection, store.workspace_id)
        held_ids = {contract.mix_id for contract, _at in revisions}
    if held_ids <= known and held_ids <= versioned:
        return {"drafts": 0, "songs_left_out": 0}
    made = skipped = 0
    with store.write() as connection:
        mixes = StoreMixes(connection, store)
        known = _imported(connection, store, CLOUD_MIX)
        versioned = _imported(connection, store, CLOUD_VERSIONS)
        latest: dict[str, tuple[Any, float]] = {}
        chains: dict[str, list] = {}
        for contract, at in cloud_mixes._all_revisions(connection, store.workspace_id):
            chains.setdefault(contract.mix_id, []).append(contract)
            held = latest.get(contract.mix_id)
            if held is None or contract.number > held[0].number:
                latest[contract.mix_id] = (contract, at)
        for contract, _at in sorted(latest.values(), key=lambda p: (p[1], p[0].mix_id)):
            if contract.mix_id in known and contract.mix_id in versioned:
                continue
            earlier = sorted(
                (c for c in chains[contract.mix_id] if c.number < contract.number),
                key=lambda c: (c.number, c.revision),
            )
            by_hash = _catalogue_ids(connection, store, [contract, *earlier])
            if contract.mix_id in known:
                # imported before its versions came along: put them under its own revisions once
                draft = _imported_draft(connection, store, contract.mix_id)
                if draft is not None and mixes.items_of(draft) is None:
                    draft = None  # deleted since, and never brought back
                if draft is not None and earlier:
                    _put_versions_under(mixes, draft, earlier, by_hash)
                _record(connection, store, CLOUD_VERSIONS, contract.mix_id, draft)
                continue
            items = _items(contract, by_hash)
            skipped += len(contract.songs) - len(items)
            draft = _draft_from(mixes, contract.name, items)
            if earlier:
                _put_versions_under(mixes, draft, earlier, by_hash)
            _record(connection, store, CLOUD_MIX, contract.mix_id, draft)
            _record(connection, store, CLOUD_VERSIONS, contract.mix_id, draft)
            made += 1
    return {"drafts": made, "songs_left_out": skipped}


__all__ = [
    "draft_id_for_recipe",
    "import_cloud_mixes",
    "import_recipes",
    "recipe_items",
    "sync_committed_mix",
]
