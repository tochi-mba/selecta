"""Start Cloud workers on Modal: one running function call per wanted worker (ADR-0396).

Each function in `infra/modal/selecta_workers.py` is a worker loop: its body registers with the
gateway and claims jobs until its pool has been idle for a while. Modal runs a function's body
only for an input (a call). A container kept warm with `min_containers` has imported the module
and waits for an input, billed, with no worker loop in it. So wanting N workers means N running
calls, and this launcher starts the missing ones with `Function.spawn()`.

How many run now is the larger of two counts, so neither a slow start nor a late answer starts a
worker twice:

- Modal's own: `Function.get_current_stats()`, calls waiting for a container plus calls running.
  It survives a change of maintenance leader and sees workers that have not registered yet.
- ours: workers the gateway has seen lately (`live`, from `autoscale_leader.live_workers`) plus
  the starts this leader made that have not registered yet. A start counts until a worker
  registers (the live count rises), its call ends, or `START_GRACE_S` passes.

Nothing is ever killed. A worker leaves when its pool has been idle (`workers.cloud`,
`SELECTA_WORKER_IDLE_EXIT_S`), stops claiming before Modal's timeout, and leaves at its next
claim when the leader dismisses it (`autoscale_leader.dismiss_surplus`). While Modal still has a
start waiting for a container, no more are added, and at most `START_BATCH` start in one pass,
so a pool whose Modal function allows fewer containers than `pools.json` allows workers never
builds a queue of workers that would each run idle later.

A start that ends with an error straight away (a missing secret, a refused bootstrap token, an
image older than the gateway) is reported once with Modal's reason, and the next start waits
(`RETRY_S`), so a broken deploy costs a few container starts an hour, not two a minute.

A pool whose model the licence register doesn't allow in Cloud (`POOL_MODELS`: the gpu pool
needs Demucs, under review, ADR-0405) is never looked up, started or logged about.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from selecta.work.autoscale import Launch

MODAL_ENV = ("SELECTA_MODAL_APP", "SELECTA_MODAL_TOKEN_ID", "SELECTA_MODAL_TOKEN_SECRET")
MODAL_ENVIRONMENT = "SELECTA_MODAL_ENVIRONMENT"
"""Optional: the Modal environment the app is deployed in (`modal deploy --env`). Unset, Modal
looks in the workspace's default environment, which finds nothing when the app is elsewhere."""
MODAL_FUNCTIONS: Mapping[str, tuple[str, str | None]] = {
    "cpu-light": ("cpu_light", None),
    "cpu-heavy": ("cpu_heavy", None),
    "gpu": ("gpu_stems", None),  # Spleeter on CPU; no T4 function (T-20261201-de83)
    "export": ("export", None),
}
"""Pool -> (its Modal function, the function for its fallback launch). The one place the
autoscaler and the Modal app agree on names; `tests/test_cloud_infra.py` parses the app file."""
POOL_MODELS: Mapping[str, tuple[str, ...]] = {"gpu": ("spleeter.4stems",)}
"""Pool -> the models its jobs load. A pool is scaled only when the licence register
(`modes/model_allowlist.json`) allows every one of them in Cloud."""
START_GRACE_S = 180.0
"""How long a start this leader made counts as a running worker before it has registered."""
START_BATCH = 4
"""The most workers one pass starts for one function."""
RETRY_S = (60.0, 300.0, 900.0)
"""How long the next start waits after one, two, then more starts in a row ended in an error."""


def blocked_pools() -> dict[str, str]:
    """Pools this build must never start workers for, each with the reason."""
    from selecta.modes import models

    found: dict[str, str] = {}
    for pool, needed in POOL_MODELS.items():
        held = [model for model in needed if not models.allowed_in_cloud(model)]
        if held:
            found[pool] = f"the licence register doesn't allow {', '.join(held)} in Cloud"
    return found


@dataclass
class _Starts:
    """What this leader knows about one Modal function's starts."""

    pending: list[tuple[float, Any]] = field(default_factory=list)
    """(when it was started, its call) for starts that have not registered yet, oldest first."""
    seen_live: int = 0
    failures: int = 0
    retry_at: float = 0.0
    problem: str = ""


def _still_running(error: BaseException) -> bool:
    # `FunctionCall.get(timeout=0)` raises Modal's plain TimeoutError while the call runs; its
    # subclasses (FunctionTimeoutError, OutputExpiredError) mean the call is over.
    return type(error).__name__ == "TimeoutError"


def _reason(error: BaseException) -> str:
    text = " ".join(str(error).split())[:300]
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


class ModalLauncher:
    """Starts workers as calls of deployed Modal functions; inert unless configured."""

    def __init__(
        self,
        app: str | None = None,
        token_id: str | None = None,
        token_secret: str | None = None,
        *,
        environment: str | None = None,
        lookup: Callable[..., Any] | None = None,
        blocked: Mapping[str, str] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.app = (app or "").strip()
        self.environment = (environment or "").strip() or None
        self._token = ((token_id or "").strip(), (token_secret or "").strip())
        self._lookup = lookup
        self._client: Any = None
        self._clock = clock
        self._starts: dict[str, _Starts] = {}
        self.blocked = dict(blocked_pools() if blocked is None else blocked)
        self.no_capacity: set[str] = set()
        """Pools whose last primary start the provider refused; cleared on success."""

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> ModalLauncher:
        app, token_id, secret = (env.get(name, "") for name in MODAL_ENV)
        return cls(app, token_id, secret, environment=env.get(MODAL_ENVIRONMENT, ""))

    @property
    def configured(self) -> bool:
        return bool(self.app and all(self._token))

    def client_problem(self) -> str | None:
        """Why Modal can't be called at all, or None. Asked once, when maintenance starts."""
        if self._lookup is not None:
            return None
        try:
            import modal  # noqa: F401 - imported only when configured: local mode never needs it
        except ImportError as error:
            return f"install the autoscale extra: the modal client is missing ({error})"
        return None

    def _function(self, name: str) -> Any:
        if self._lookup is not None:
            return self._lookup(self.app, name)
        import modal  # imported only when configured: local mode never needs it

        if self._client is None:  # one open connection for the service's life, not one a call
            self._client = modal.Client.from_credentials(*self._token)
        return modal.Function.from_name(
            self.app, name, environment_name=self.environment, client=self._client
        )

    def _where(self, name: str) -> str:
        return f"{name} (app {self.app}, environment {self.environment or 'the default'})"

    def has_capacity(self, pool: str, launch: Launch) -> bool:
        return not (launch.gpu and pool in self.no_capacity)

    def _settle(self, track: _Starts, live: int, now: float) -> BaseException | None:
        """Drop starts that registered, ended or grew old; return the error of one that died."""
        rise = max(live - track.seen_live, 0)
        track.seen_live = live
        if rise:  # a worker registered: Modal starts workers again
            del track.pending[:rise]
            track.failures, track.retry_at, track.problem = 0, 0.0, ""
        died: BaseException | None = None
        kept: list[tuple[float, Any]] = []
        for started, call in track.pending:
            try:
                call.get(timeout=0)
            except KeyboardInterrupt:
                raise
            except BaseException as error:  # noqa: BLE001 - a worker's SystemExit comes back too
                if _still_running(error):
                    if now - started < START_GRACE_S:
                        kept.append((started, call))
                elif type(error).__name__ != "OutputExpiredError":
                    died = error
            # A call that returned is a worker that left by itself: nothing to keep.
        track.pending = kept
        return died

    def scale(
        self, pool: str, workers: int, launch: Launch, *, fallback: bool, live: int = 0
    ) -> None:
        """Have `workers` workers of this launch running: start the missing ones, stop none."""
        if not self.configured or pool in self.blocked:
            return
        primary, spare = MODAL_FUNCTIONS.get(pool, (None, None))
        name = spare if fallback else primary
        if name is None:
            raise RuntimeError(f"No Modal function deploys the {pool} pool"
                               f"{' fallback' if fallback else ''}; see MODAL_FUNCTIONS.")
        track = self._starts.setdefault(name, _Starts())
        now = self._clock()
        try:
            function = self._function(name)
            died = self._settle(track, live, now)
            if died is not None:
                track.failures += 1
                track.retry_at = now + RETRY_S[min(track.failures, len(RETRY_S)) - 1]
                track.problem = (f"A worker started as {self._where(name)} stopped at once: "
                                 f"{_reason(died)}")
            stats = function.get_current_stats()
            waiting = int(stats.backlog)
            running = max(waiting + int(stats.num_running_inputs), live + len(track.pending))
            missing = workers - running
            if missing > 0 and waiting == 0 and now >= track.retry_at:
                for _ in range(min(missing, START_BATCH)):
                    track.pending.append((now, function.spawn()))
        except Exception as error:
            self._client = None  # a broken connection is replaced on the next call
            if launch.gpu and not fallback:
                self.no_capacity.add(pool)
            raise RuntimeError(
                f"Modal can't start {self._where(name)}: {_reason(error)}") from error
        if track.problem and workers > live:
            # Still the same failure until a worker registers, even while a new start is tried.
            raise RuntimeError(track.problem)
        if not fallback:
            self.no_capacity.discard(pool)


__all__ = [
    "MODAL_ENV",
    "MODAL_ENVIRONMENT",
    "MODAL_FUNCTIONS",
    "POOL_MODELS",
    "RETRY_S",
    "START_BATCH",
    "START_GRACE_S",
    "ModalLauncher",
    "blocked_pools",
]
