"""How long a hosted mix still needs: measured, counted against the workers, never a stale guess.

On staging the card said "Under a minute left" for several minutes while transitions rendered:
the estimate was the number of unfinished transitions times one median (25 s first guess) and
ignored how long the running ones had already taken. This rule (`mix_estimate`):

- **Measured per job type and per transition kind.** A transition job's expected time is the
  median of this workspace's finished jobs of the same planned move (`input_ref["style"]`), then
  of any move, then a first guess by kind (`SEAM_FIRST_GUESS_S`: a cut is quick, every other move
  may try several moves at several placements). Analysis uses its own median.
- **Counted against the workers.** Every live job of this workspace on the pool (queued, waiting
  on a retry's backoff, or running) is laid onto the pool's slots seen within `WORKER_SEEN_S`, in
  the order they were made; a running job holds its slot for what it has left. Hand-offs still
  waiting for their songs' analysis count as transitions queued after everything else.
  Hand-offs waiting their turn (`planner.mix_variety`, `hosted_mix_seams`) are asked for only
  once the one before them has its answer, so they run one after another, each on one slot,
  after everything else (`in_turn`): a mix of N songs takes about N - 1 transitions back to back.
  The answer is when the last one ends.
- **Shared with the other accounts on the pool** (T-20261125-7aac). The workspace's own
  transaction cannot see other accounts' jobs, so the caller counts them in a system read
  (`others_on_pool`: each other account's live jobs on the pool, no more than a number each).
  The scheduler serves accounts with work waiting in turn (start-time fair queuing), so each gets
  an equal part of the slots and an account wanting less takes only what it wants (`share_of`).
  The workspace's queued jobs run on its part: on as many slots as the part rounds up to, each
  job as much slower as the part is smaller than those slots (half a slot: twice as long).
- **No estimate when it would be a guess already proved wrong.** No worker seen (`no_worker`);
  a running job already past its expected time (`overrunning`); or nothing of this workspace
  running while its oldest queued job has waited longer than `STALLED_FACTOR` times the longest
  expected job at the speed of its part (`busy`: the workers are on other work after all). The
  page then says what it waits for instead of a time.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Iterable, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.work.schema import jobs

ANALYSE, SEAM = "analyse.song", "seam.render"
LIVE = ("queued", "retry_scheduled", "leased", "running", "validating")
RUNNING = ("leased", "running", "validating")
SPARE_TIME = "speculative"  # scheduling.policy.Lane.SPECULATIVE
# Seconds per transition job until this workspace has finished ones of its own. Staging,
# 2026-11-25, 4 vCPU: a cut about 40 s; a blend attempt 1.5 to 2 minutes, and a blend that
# falls back tries more than one move.
SEAM_FIRST_GUESS_S = {"cut_on_one": 40.0}
SEAM_OTHER_FIRST_GUESS_S = 150.0
STALLED_FACTOR = 2.0
SAMPLES = 100


def _median(values: list[float]) -> float | None:
    ordered = sorted(values)
    return ordered[len(ordered) // 2] if ordered else None


def _style(input_ref: Any) -> str | None:
    style = input_ref.get("style") if isinstance(input_ref, dict) else None
    return style if isinstance(style, str) else None


class Durations:
    """This workspace's measured job times (`actual_cost_s`, the successful attempt alone), of
    the work a member waits for: a spare-time refresh keeps its beats and so runs faster than
    an analysis (`hosted_refresh`), and is left out."""

    def __init__(self, conn: Connection, workspace_id: str, first_guess: dict[str, float]):
        self.first_guess = first_guess
        self.by_type: dict[str, list[float]] = {}
        self.by_style: dict[str | None, list[float]] = {}
        rows = conn.execute(sa.select(jobs.c.type, jobs.c.input_ref, jobs.c.actual_cost_s).where(
            jobs.c.workspace_id == workspace_id, jobs.c.type.in_((ANALYSE, SEAM)),
            jobs.c.state == "succeeded", jobs.c.actual_cost_s > 0, jobs.c.lane != SPARE_TIME,
        ).order_by(jobs.c.finished_at.desc()).limit(SAMPLES))
        for row in rows:
            took = float(row.actual_cost_s)
            self.by_type.setdefault(row.type, []).append(took)
            if row.type == SEAM:
                self.by_style.setdefault(_style(row.input_ref), []).append(took)

    def expected(self, kind: str, style: str | None = None) -> float:
        """Seconds a job of this type (and, for a transition, this planned move) takes here."""
        if kind == SEAM:
            found = _median(self.by_style.get(style, []))
            if found is not None:
                return found
            if self.by_type.get(SEAM):
                return float(_median(self.by_type[SEAM]))
            return SEAM_FIRST_GUESS_S.get(style or "", SEAM_OTHER_FIRST_GUESS_S)
        found = _median(self.by_type.get(kind, []))
        return found if found is not None else float(self.first_guess.get(kind, 60.0))


def live_jobs(conn: Connection, workspace_id: str, kinds: Iterable[str]) -> list[Any]:
    """This workspace's live jobs of `kinds` a member waits for: spare-time work (the
    speculative lane, such as an analysis refreshed in place, `hosted_refresh`) runs after
    everything else and never holds a mix up, so it is left out."""
    return list(conn.execute(sa.select(
        jobs.c.type, jobs.c.state, jobs.c.input_ref, jobs.c.created_at, jobs.c.started_at,
    ).where(jobs.c.workspace_id == workspace_id, jobs.c.type.in_(tuple(kinds)),
            jobs.c.state.in_(LIVE), jobs.c.lane != SPARE_TIME)
        .order_by(jobs.c.created_at, jobs.c.id)))


def others_on_pool(conn: Connection, pool: str, workspace_id: str) -> list[int]:
    """How many live jobs each other account has on `pool`, spare-time work left out, as it is
    left out of this workspace's own. `conn` must be a system transaction (`transaction(engine)`
    naming no workspace): a workspace's own sees only its own jobs. Only the numbers leave it."""
    return [int(count) for count in conn.execute(
        sa.select(sa.func.count()).where(
            jobs.c.pool == pool, jobs.c.workspace_id != workspace_id, jobs.c.state.in_(LIVE),
            jobs.c.lane != SPARE_TIME,
        ).group_by(jobs.c.workspace_id)).scalars()]


def share_of(slots: int, others: Sequence[int]) -> float:
    """This workspace's part of the pool's `slots` while `others` (each other account's live
    jobs) wait too: equal parts, and an account wanting less than its part takes only that, the
    rest going to the others (module notes). All of them when no other account has work."""
    left, waiting = float(slots), len(others) + 1
    for wants in sorted(others):
        if wants >= left / waiting:
            break
        left -= wants
        waiting -= 1
    return left / waiting


def mix_estimate(conn: Connection, workspace_id: str, durations: Durations, *, slots: int,
                 now: float, later_seams: Iterable[str | None] = (),
                 others: Sequence[int] = (),
                 in_turn: Iterable[str | None] = ()) -> dict[str, Any]:
    """`{"estimate_s": int | None, "estimate_why": None | "no_worker" | "overrunning" | "busy",
    "work": {"queued", "running", "slots"}}` for this workspace's cpu-heavy work (module notes).
    `later_seams` are the planned moves of hand-offs with no job yet (waiting for analysis);
    `in_turn`, those of hand-offs waiting their turn, in mix order, which run one after another;
    `others`, each other account's live jobs on the pool (`others_on_pool`)."""
    found = live_jobs(conn, workspace_id, (ANALYSE, SEAM))
    running = [job for job in found if job.state in RUNNING]
    queued = [job for job in found if job.state not in RUNNING]
    later = list(later_seams)
    chain = list(in_turn)
    work = {"queued": len(queued) + len(later) + len(chain), "running": len(running),
            "slots": slots}
    if not found and not later and not chain:
        return {"estimate_s": 0, "estimate_why": None, "work": work}
    if slots <= 0:
        return {"estimate_s": None, "estimate_why": "no_worker", "work": work}

    def expected(job) -> float:
        return durations.expected(job.type, _style(job.input_ref))

    free: list[float] = []
    for job in running:
        elapsed = max(0.0, now - float(job.started_at or now))
        if elapsed > expected(job):
            return {"estimate_s": None, "estimate_why": "overrunning", "work": work}
        free.append(expected(job) - elapsed)
    # the workspace's part of the pool: its queued jobs run on `lanes` slots, `stretch` slower
    part = share_of(slots, others)
    lanes = max(1, math.ceil(part))
    stretch = lanes / part
    longest = max([expected(job) for job in found]
                  + [durations.expected(SEAM, style) for style in [*later, *chain]]) * stretch
    if not running and queued and now - float(queued[0].created_at) > STALLED_FACTOR * longest:
        return {"estimate_s": None, "estimate_why": "busy", "work": work}
    # its slots, each free when its running job ends (or now)
    heap = sorted(free)[:lanes] + [0.0] * max(0, lanes - len(free))
    heapq.heapify(heap)
    ends = [*free, *heap]
    for seconds in [expected(job) for job in queued] + [
            durations.expected(SEAM, style) for style in later]:
        start = heapq.heappop(heap)
        heapq.heappush(heap, start + seconds * stretch)
        ends.append(start + seconds * stretch)
    # each waits for the answer before it, which comes once everything above has ended
    last = max(ends)
    for style in chain:
        last += durations.expected(SEAM, style) * stretch
    return {"estimate_s": round(last), "estimate_why": None, "work": work}


__all__ = ["Durations", "SEAM_FIRST_GUESS_S", "mix_estimate", "others_on_pool", "share_of"]
