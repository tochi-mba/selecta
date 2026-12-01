"""One Lucy profile's operations, their permission tiers and their card words, as one value.

Local Lucy, Cloud Lucy and venue Lucy each build a `Bundle` with a `Builder`. A bundle is the
whole of what that profile can do: the WeftAI operations, the tier the host enforces for each,
and what each one's activity card is called. Nothing here is shared between bundles and nothing
is kept at module level, so two profiles in one process cannot change each other's tools.

A bundle is cheap to use per turn. `runtime()` makes a new WeftAI runtime each call (it costs
microseconds, and a runtime's limits and result store are per runtime, not per plan). `bound()`
gives the text a provider is shown for the one tool, computed once per variant and cached on the
bundle, with a hash that serves as the tool schema version.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from weftai import (
    create_memory_store,
    create_registry,
    create_runtime,
    define_operation,
    standard_operations,
)
from weftai.adapter.bind import bind_tool

from selecta.lucy import policy
from selecta.lucy.core import cards

PROFILES = ("local", "cloud", "venue")
"""The profile names in use. A bundle's name is only a label (logs, errors), never a switch."""

STANDARD_VERBS: Mapping[str, str] = MappingProxyType({
    "filter": "Filtering", "count": "Counting", "countBy": "Grouping",
    "distinct": "Listing different", "mostCommon": "Finding the most common",
    "first": "Taking the first", "pick": "Picking", "details": "Showing details of",
})
"""How a card names a standard collection operation: the verb, then the collection's noun."""

BOUND_CACHE_MAX = 64
"""Bound texts kept per bundle. A profile has a handful of variants; this only stops a caller
that invents a new variant every turn from growing the cache for ever."""

Visual = Callable[[str, Any, dict], dict]
"""A profile's card visual: (operation name, the step's input or None, the step result) to the
small dict the card's mini view draws."""

Include = Callable[[Any], bool]


def text_hash(description: str, schema: Any) -> str:
    """sha256 of a tool's description, a newline, and its schema as canonical JSON (sorted keys,
    no spaces). The same words always give the same hash, in any process."""
    canonical = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(f"{description}\n{canonical}".encode()).hexdigest()


def _words(name: str) -> str:
    """A collection's name as plain words: `proposalSongs` becomes `proposal songs`."""
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name).replace("_", " ").lower()


def _by_prefix(prefixes: Mapping[str, str], operation: str) -> str | None:
    """The value for the longest dotted prefix of `operation` that has one."""
    for prefix in sorted(prefixes, key=len, reverse=True):
        if operation == prefix or operation.startswith(prefix + "."):
            return prefixes[prefix]
    return None


def _fallback_title(operation: str, subjects: Mapping[str, str]) -> str:
    """A title for a name with none of its own: the standard verb and the namespace's noun."""
    parts = operation.split(".")
    verb = STANDARD_VERBS.get(parts[-1], "Working on")
    return f"{verb} {subjects.get(parts[0], 'results')}"


def _frozen(mapping: Mapping[str, str] | None) -> Mapping[str, str]:
    return MappingProxyType(dict(mapping or {}))


@dataclass(frozen=True)
class BoundText:
    """What a provider is given for the one tool. `schema` is this caller's own copy."""

    description: str
    schema: dict
    hash: str


@dataclass(frozen=True, eq=False)
class Bundle:
    """A profile's operations, tiers and card words. Made by `Builder.build()`; never changes."""

    name: str
    operations: tuple[Any, ...]
    tiers: Mapping[str, str]
    """Operation name to the permission tier the host enforces (`policy.TIERS`)."""
    titles: Mapping[str, str]
    """Operation name to the title of its activity card."""
    families: Mapping[str, str]
    """Operation name to its card family (which mini view the card draws)."""
    subjects: Mapping[str, str] = field(default_factory=dict)
    """Namespace (the part before the first dot) to the noun a fallback title uses."""
    family_prefixes: Mapping[str, str] = field(default_factory=dict)
    """Dotted prefix to the family of a name under it that is not a registered operation."""
    visual: Visual | None = None
    """This profile's card visual, or None for cards with no mini view."""
    _cache: dict = field(default_factory=dict, init=False, repr=False)
    _lock: Any = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        put = object.__setattr__
        put(self, "operations", tuple(self.operations))
        for name in ("tiers", "titles", "families", "subjects", "family_prefixes"):
            put(self, name, _frozen(getattr(self, name)))
        problems = policy.audit(list(self.operations), self.tiers)
        if problems:
            raise RuntimeError(
                f"Lucy's {self.name} tool permissions don't line up: " + " ".join(problems))
        self.registry()

    def registry(self) -> Any:
        """The WeftAI registry of this bundle's operations, made once."""
        with self._lock:
            made = self._cache.get("registry")
            if made is None:
                made = create_registry({"operations": list(self.operations)})
                self._cache["registry"] = made
            return made

    def runtime(self, *, store: Any = None, limits: Mapping[str, Any] | None = None,
                plans: Any = ..., approval_ttl_ms: float | None = None) -> Any:
        """A new WeftAI runtime with this bundle's card hooks.

        `store` None gives the runtime a fresh memory result store of its own. `limits` are
        WeftAI's (`maxSteps`, `stepTimeoutMs`, `planTimeoutMs`, `maxParallel`); they belong to
        the runtime, which is why a caller with per-turn budgets makes a runtime per turn.
        `plans` left out keeps executed plans in memory so a later plan can rerun one; None
        keeps none, and a rerun is refused. `approval_ttl_ms` is how long a write that waits
        for the person (tier "ask") may wait before approving it is refused (ADR-0016)."""
        options: dict[str, Any] = {
            "registry": self.registry(),
            "store": store if store is not None else create_memory_store(),
            "hooks": cards.hooks(self),
            "limits": dict(limits) if limits else None,
        }
        if plans is not ...:
            options["plans"] = plans
        if approval_ttl_ms is not None:
            options["approvalTtlMs"] = approval_ttl_ms
        return create_runtime(options)

    def bound(self, *, include: Include | None = None, dialect: str = "loose",
              allow_writes: bool = True, name: str = "selecta", variant: str = "",
              strict: bool | None = False) -> BoundText:
        """The tool description and plan schema a provider is shown, and their hash.

        `include` narrows the operations offered (for example by tier or by plan); `variant` is
        the caller's stable name for that predicate. The text is computed once per
        (variant, dialect, allow_writes, name, strict) and kept on this bundle. The key also
        carries the names the predicate let through, so a variant name reused for a different
        predicate can never return the other one's text. `allow_writes` and `name` do not change
        the words: writes are refused when a plan runs, and the name travels beside the text."""
        offered = tuple(op.name for op in self.operations if include is None or include(op))
        key = (variant, dialect, allow_writes, name, strict, offered)
        with self._lock:
            kept = self._cache.get(key)
        if kept is None:
            tool = bind_tool(
                create_runtime({"registry": self.registry(), "plans": None}),
                {"name": name, "include": include, "allowWrites": allow_writes,
                 "dialect": dialect, "strict": strict},
                {"ctx": None, "sessionId": "bound"},
            )
            kept = (tool["description"], json.dumps(tool["schema"], ensure_ascii=False),
                    text_hash(tool["description"], tool["schema"]))
            with self._lock:
                bound_keys = [k for k in self._cache if k != "registry"]
                if len(bound_keys) >= BOUND_CACHE_MAX:
                    del self._cache[bound_keys[0]]
                kept = self._cache.setdefault(key, kept)
        description, schema_json, digest = kept
        return BoundText(description, json.loads(schema_json), digest)

    def tier_of(self, op: str) -> str:
        """The tier of an operation; a name this bundle does not know is never allowed."""
        return self.tiers.get(op, "destructive")

    def title_of(self, op: str) -> str:
        """The card title for an operation name, registered or not (a model can write any)."""
        return self.titles.get(op) or _fallback_title(op, self.subjects)

    def family_of(self, op: str) -> str:
        """The card family for an operation name, registered or not."""
        return self.families.get(op) or _by_prefix(self.family_prefixes, op) or "other"


class Builder:
    """Collects one profile's operations, then `build()` checks them and freezes a `Bundle`."""

    def __init__(self, name: str, *, visual: Visual | None = None) -> None:
        self.name = name
        self._visual = visual
        self._operations: list[Any] = []
        self._tiers: dict[str, str] = {}
        self._titles: dict[str, str | None] = {}
        self._families: dict[str, str | None] = {}
        self._subjects: dict[str, str] = {}
        self._prefixes: dict[str, str] = {}

    def define(self, name: str, description: str, input: Any, output: Any, run: Any, *,
               tier: str = "read", title: str | None = None, family: str | None = None,
               examples: list | None = None, sources: Any = None, approval: Any = None,
               preview: Any = None) -> Any:
        """Define an operation with its host-enforced tier; effects follow from the tier.

        `sources` is the collection a value or grouped result was computed from: its handler
        returns `weftai.with_sources(data, sources, items)`, and a reference to the step then
        resolves to those items (provenance).

        Tier "ask" is a WeftAI write that waits for the person (ADR-0016): `approval` is
        "always" unless given (a function of the step's input and context may let a write run
        in the turn, as Lucy's auto-apply setting does), it is idempotent (running it again
        with the same input changes nothing more), and `preview` is the read-only description
        of the change its card shows. No other tier takes either."""
        self._check_tier(name, tier)
        if tier != "ask" and (approval is not None or preview is not None):
            raise ValueError(f"{name}: only an ask-tier operation waits for a person")
        spec: dict = {
            "name": name,
            "description": description,
            "input": input,
            "output": output,
            "run": run,
            "effects": "read" if tier == "read" else "write",
            "annotations": {"openWorld": False} if tier == "read"
            else {"openWorld": False, "destructive": False, "idempotent": tier == "ask"},
        }
        if tier == "ask":
            spec["approval"] = approval if approval is not None else "always"
            if preview is not None:
                spec["preview"] = preview
        if examples:
            spec["examples"] = examples
        if sources is not None:
            spec["sources"] = sources
        return self.add(define_operation(spec), tier=tier, title=title, family=family)

    def add(self, operation: Any, *, tier: str = "read", title: str | None = None,
            family: str | None = None) -> Any:
        """Add an operation that is already defined. `build()` checks that what it declares
        (effects, annotations) matches the tier given here."""
        self._check_tier(operation.name, tier)
        if operation.name in self._tiers:
            raise ValueError(f"{operation.name}: already in the {self.name} bundle")
        self._operations.append(operation)
        self._tiers[operation.name] = tier
        self._titles[operation.name] = title
        self._families[operation.name] = family
        return operation

    def namespace(self, prefix: str, *, family: str | None = None,
                  subject: str | None = None) -> None:
        """Card words for every name under a dotted prefix that has none of its own: the
        `family`, and for a whole namespace the `subject` noun of titles such as
        "Filtering songs"."""
        if family:
            self._prefixes[prefix] = family
        if subject:
            self._subjects[prefix] = subject

    def add_standard(self, collection: Any, only: Iterable[str] | None = None, *,
                     family: str | None = None, subject: str | None = None) -> list[Any]:
        """Add WeftAI's standard operations for a collection (filter, count, countBy, distinct,
        mostCommon, first, pick, details), all at tier "read".

        `only` keeps just those short names (the part after the dot). `subject` is the noun
        their cards use ("songs" gives "Filtering songs"); left out, it is the collection's own
        name in plain words. `family` is their card family; left out, "other"."""
        made = standard_operations(collection)
        if only is not None:
            wanted = set(only)
            unknown = wanted - {op.name.rpartition(".")[2] for op in made}
            if unknown:
                raise ValueError(
                    f"{collection.name}: no standard operation called {sorted(unknown)}")
            made = [op for op in made if op.name.rpartition(".")[2] in wanted]
        self.namespace(collection.name, family=family,
                       subject=subject or self._subjects.get(collection.name)
                       or _words(collection.name))
        return [self.add(op, tier="read") for op in made]

    def build(self) -> Bundle:
        """Freeze the bundle. Raises RuntimeError when an operation's declared effects do not
        match its tier in this bundle's own tier map (nothing outside the bundle is read)."""
        titles: dict[str, str] = {}
        families: dict[str, str] = {}
        for op in self._operations:
            titles[op.name] = self._titles[op.name] or _fallback_title(op.name, self._subjects)
            families[op.name] = (self._families[op.name]
                                 or _by_prefix(self._prefixes, op.name) or "other")
        return Bundle(
            name=self.name, operations=tuple(self._operations), tiers=dict(self._tiers),
            titles=titles, families=families, subjects=dict(self._subjects),
            family_prefixes=dict(self._prefixes), visual=self._visual,
        )

    @staticmethod
    def _check_tier(name: str, tier: str) -> None:
        if tier not in policy.TIERS or tier in policy.NEVER_TOOLS:
            raise ValueError(f"{name}: tier {tier!r} can't be a tool")
