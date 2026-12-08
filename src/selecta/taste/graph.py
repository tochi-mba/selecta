"""Canonical Unified Workspace Taste Graph (`TasteSnapshot`).

Aggregates every preference signal for a workspace under strict workspace isolation:
- Explicit song favourites (`song_favourites`): +0.15 modest positive prior.
- Cloud listening affinity (`workspace_listening_events`): recency-decayed completions
  (up to +0.10) vs rapid early skips < 30s (soft cooldown down to -0.12 after 3+ skips,
  never a permanent ban!).
- Single-song & blend `crowd_marks` (`zone_key == ""` strictly isolated from Business venues):
  single-song crowd lift capped at +0.12, pair blends fed into `SeamMemory`.
- Harmonic `Yes` / `No` answers (`seam_book`) & `set_aside` (`song_overrides.is_music = False`).
- Active explicit Lucy house rules (`lucy_cloud_memory`).
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from selecta.engine_store.mixes import now as stamp
from selecta.engine_store.schema import preferences, seam_book, song_overrides
from selecta.persistence import transaction
from selecta.planner_core.memory import SeamMemory
from selecta.rooms.social_schema import crowd_marks
from selecta.taste.schema import lucy_cloud_memory, song_favourites, workspace_listening_events

FAVOURITE_LIFT = 0.15
CROWD_SONG_MAX_LIFT = 0.12
CROWD_SONG_STEP = 0.04
COMPLETION_MAX_LIFT = 0.10
SKIP_COOLDOWN_PENALTY = -0.12
EARLY_SKIP_SECONDS = 30.0
OFTEN_SKIPPED_THRESHOLD = 3
DECAY_HALF_LIFE_DAYS = 21.0
LOOKBACK_DAYS = 90.0
# The member's "Learn from what I play and skip" switch, kept with the workspace's other
# library settings (`engine_store.schema.preferences`). Missing means on.
LEARN_KEY = "taste.learn_from_listening"
# The most favourites and skipped songs a summary lists (the browser's mixes read them all).
SUMMARY_MOST = 5000


def learning_on(conn: sa.Connection, workspace_id: str) -> bool:
    """Whether this workspace learns from what is played and skipped (on unless switched off)."""
    text = conn.execute(
        sa.select(preferences.c.value).where(
            preferences.c.workspace_id == workspace_id, preferences.c.key == LEARN_KEY
        )
    ).scalar()
    return text is None or str(text).strip().lower() != "false"


def set_learning(conn: sa.Connection, workspace_id: str, on: bool) -> None:
    """Store the switch inside a transaction the caller holds."""
    value = "true" if on else "false"
    changed = conn.execute(
        sa.update(preferences)
        .where(preferences.c.workspace_id == workspace_id, preferences.c.key == LEARN_KEY)
        .values(value=value, updated_at=stamp())
    ).rowcount
    if not changed:
        conn.execute(
            sa.insert(preferences).values(
                workspace_id=workspace_id, key=LEARN_KEY, value=value, updated_at=stamp()
            )
        )


@dataclass(frozen=True)
class TasteSnapshot:
    favourites: frozenset[int] = field(default_factory=frozenset)
    crowd_songs: Mapping[int, int] = field(default_factory=dict)
    crowd_blends: tuple[tuple[int, int, int], ...] = ()
    listening_affinity: Mapping[int, float] = field(default_factory=dict)
    often_skipped: frozenset[int] = field(default_factory=frozenset)
    harmonic_yes: tuple[tuple[int, int], ...] = ()
    harmonic_no: tuple[tuple[int, int], ...] = ()
    house_rules: tuple[str, ...] = ()
    set_aside: frozenset[int] = field(default_factory=frozenset)
    # Off: what was played and skipped is neither saved nor read (the Settings switch)
    learn_from_listening: bool = True

    def song_prior(self, song_id: int) -> float:
        """Bounded per-song prior combining favourites, crowd loves, and listening affinity."""
        prior = 0.0
        if song_id in self.favourites:
            prior += FAVOURITE_LIFT
        rooms = int(self.crowd_songs.get(song_id, 0))
        if rooms > 0:
            prior += min(CROWD_SONG_MAX_LIFT, rooms * CROWD_SONG_STEP)
        prior += float(self.listening_affinity.get(song_id, 0.0))
        return round(max(-0.15, min(0.32, prior)), 4)

    def all_song_priors(self) -> dict[int, float]:
        ids = (
            set(self.favourites)
            | set(self.crowd_songs)
            | set(self.listening_affinity)
        )
        return {sid: val for sid in ids if (val := self.song_prior(sid)) != 0.0}

    def protected_harmonic_ids(self) -> set[int]:
        """Song IDs belonging to user-approved harmonic pairs (protected before 120-song cutoff)."""
        ids: set[int] = set()
        for a, b in self.harmonic_yes:
            ids.add(a)
            ids.add(b)
        return ids

    def to_lucy_seed(self) -> dict[str, Any]:
        """Zero-PII taste snapshot seeded into `$taste` on WeftAI Lucy turns."""
        top_crowd = sorted(self.crowd_songs.items(), key=lambda kv: (-kv[1], kv[0]))[:15]
        return {
            "favourites_count": len(self.favourites),
            "favourite_song_ids": sorted(self.favourites)[:30],
            "crowd_favourite_song_ids": [sid for sid, _ in top_crowd],
            "crowd_loved_blends_count": len(self.crowd_blends),
            "often_skipped_song_ids": sorted(self.often_skipped)[:20],
            "approved_harmonic_pairs_count": len(self.harmonic_yes),
            "rejected_harmonic_pairs_count": len(self.harmonic_no),
            "house_rules": list(self.house_rules)[:15],
        }

    def to_summary(self) -> dict[str, Any]:
        """What the member's own pages read (`GET /api/taste/summary`): the Lucy seed's counts,
        with every favourite and often-skipped song and each song's prior, so the browser's mixes
        and the Library's hearts use the same taste the planner does."""
        return {
            **self.to_lucy_seed(),
            "favourite_song_ids": sorted(self.favourites)[:SUMMARY_MOST],
            "often_skipped_song_ids": sorted(self.often_skipped)[:SUMMARY_MOST],
            "song_priors": {str(sid): val for sid, val in sorted(self.all_song_priors().items())},
            "learn_from_listening": self.learn_from_listening,
        }


def _compute_affinity(
    events: list[tuple[int, str, float, float]], now: float
) -> tuple[dict[int, float], frozenset[int]]:
    """Compute recency-decayed affinity score and identify songs skipped early >= 3 times."""
    completions: dict[int, float] = defaultdict(float)
    early_skips: dict[int, int] = defaultdict(int)
    decay_lambda = math.log(2.0) / (DECAY_HALF_LIFE_DAYS * 86400.0)
    thirty_days_ago = now - 30.0 * 86400.0

    for song_id, kind, heard_s, created_at in events:
        age = max(0.0, now - float(created_at))
        weight = math.exp(-decay_lambda * age)
        if kind == "complete":
            completions[song_id] += weight
        elif (
            kind == "skip"
            and float(heard_s) < EARLY_SKIP_SECONDS
            and float(created_at) >= thirty_days_ago
        ):
            early_skips[song_id] += 1

    affinity: dict[int, float] = {}
    often_skipped: set[int] = set()
    for song_id in set(completions) | set(early_skips):
        score = min(COMPLETION_MAX_LIFT, completions.get(song_id, 0.0) * 0.03)
        if early_skips.get(song_id, 0) >= OFTEN_SKIPPED_THRESHOLD:
            often_skipped.add(song_id)
            score += SKIP_COOLDOWN_PENALTY
        if abs(score) >= 1e-4:
            affinity[song_id] = round(score, 4)
    return affinity, frozenset(often_skipped)


def load_taste(engine: Engine, workspace_id: str, *, now: float | None = None) -> TasteSnapshot:
    """Load the full RLS-scoped TasteSnapshot for `workspace_id` in one read transaction."""
    if not workspace_id:
        return TasteSnapshot()
    at = time.time() if now is None else float(now)
    cutoff = at - LOOKBACK_DAYS * 86400.0
    try:
        with transaction(engine, workspace_id) as conn:
            favs = frozenset(
                int(sid)
                for sid in conn.execute(
                    sa.select(song_favourites.c.song_id).where(
                        song_favourites.c.workspace_id == workspace_id
                    )
                ).scalars()
            )
            # Strictly isolate personal crowd_marks (`zone_key == ""`) from Business venues
            crowd_rows = conn.execute(
                sa.select(
                    crowd_marks.c.song_id,
                    crowd_marks.c.next_song_id,
                    crowd_marks.c.rooms,
                ).where(
                    crowd_marks.c.workspace_id == workspace_id,
                    crowd_marks.c.zone_key == "",
                    crowd_marks.c.rooms > 0,
                )
            ).all()
            crowd_songs: dict[int, int] = {}
            crowd_blends: list[tuple[int, int, int]] = []
            for row in crowd_rows:
                sid, nxt, rooms = int(row.song_id), int(row.next_song_id), int(row.rooms)
                if nxt == 0:
                    crowd_songs[sid] = max(crowd_songs.get(sid, 0), rooms)
                elif nxt > 0:
                    crowd_blends.append((sid, nxt, rooms))

            learning = learning_on(conn, workspace_id)
            ev_rows = [] if not learning else conn.execute(
                sa.select(
                    workspace_listening_events.c.song_id,
                    workspace_listening_events.c.event,
                    workspace_listening_events.c.heard_seconds,
                    workspace_listening_events.c.created_at,
                )
                .where(
                    workspace_listening_events.c.workspace_id == workspace_id,
                    workspace_listening_events.c.created_at >= cutoff,
                )
                .order_by(workspace_listening_events.c.created_at.desc())
                .limit(2000)
            ).all()
            affinity, often_skipped = _compute_affinity(
                [(int(r[0]), str(r[1]), float(r[2]), float(r[3])) for r in ev_rows], at
            )

            harm_rows = conn.execute(
                sa.select(seam_book.c.song_a, seam_book.c.song_b, seam_book.c.status)
                .where(
                    seam_book.c.workspace_id == workspace_id,
                    seam_book.c.kind == "harmonic_sequence_candidate",
                    seam_book.c.status.in_(("approved", "rejected")),
                )
                .order_by(seam_book.c.id.asc())
                .limit(2000)
            ).all()
            yes_pairs: dict[tuple[int, int], bool] = {}
            no_pairs: set[tuple[int, int]] = set()
            for a, b, status in harm_rows:
                pair = (min(int(a), int(b)), max(int(a), int(b)))
                if status == "approved":
                    yes_pairs[pair] = True
                    no_pairs.discard(pair)
                else:
                    no_pairs.add(pair)
                    yes_pairs.pop(pair, None)

            aside = frozenset(
                int(sid)
                for sid in conn.execute(
                    sa.select(song_overrides.c.song_id).where(
                        song_overrides.c.workspace_id == workspace_id,
                        song_overrides.c.is_music.is_(False),
                    )
                ).scalars()
            )
            rule_rows = conn.execute(
                sa.select(lucy_cloud_memory.c.subject, lucy_cloud_memory.c.value)
                .where(
                    lucy_cloud_memory.c.workspace_id == workspace_id,
                    lucy_cloud_memory.c.forgotten.is_(False),
                )
                .order_by(lucy_cloud_memory.c.updated_at.desc())
                .limit(30)
            ).all()
            rules = tuple(f"{r[0]}: {r[1]}" if r[0] else str(r[1]) for r in rule_rows)
    except sa.exc.SQLAlchemyError:
        return TasteSnapshot()

    return TasteSnapshot(
        favourites=favs,
        crowd_songs=crowd_songs,
        crowd_blends=tuple(crowd_blends),
        listening_affinity=affinity,
        often_skipped=often_skipped,
        harmonic_yes=tuple(yes_pairs),
        harmonic_no=tuple(sorted(no_pairs)),
        house_rules=rules,
        set_aside=aside,
        learn_from_listening=learning,
    )


def teach_memory(memory: SeamMemory, taste: TasteSnapshot) -> SeamMemory:
    """Apply crowd blends and per-song taste priors to a `SeamMemory` instance."""
    if taste.crowd_blends:
        memory.learn_crowd_blends(taste.crowd_blends)
    priors = taste.all_song_priors()
    if priors:
        memory.learn_song_priors(priors)
    return memory


__all__ = [
    "COMPLETION_MAX_LIFT",
    "CROWD_SONG_MAX_LIFT",
    "EARLY_SKIP_SECONDS",
    "FAVOURITE_LIFT",
    "LEARN_KEY",
    "OFTEN_SKIPPED_THRESHOLD",
    "SKIP_COOLDOWN_PENALTY",
    "TasteSnapshot",
    "learning_on",
    "load_taste",
    "set_learning",
    "teach_memory",
]
