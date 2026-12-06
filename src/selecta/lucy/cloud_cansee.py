"""What Cloud Lucy can see, worked out from the data she is really given.

Two things used to be typed by hand and could drift from the data: the sentences of her prompt
that say what she can and cannot read, and the list on her settings page of what SelectaDJ's AI
provider is sent. Both are now made here from the same two sources:

- the collections of her bundle (`cloud_ops`) and the fields each one has for this account, by
  calling each collection's own `fields` with the turn's context. A song has a tempo and a key
  only when the turn was given measurements (`CloudData(ctx, measured=...)`), so the words say
  "you can see tempo and key" in exactly the requests where those fields exist;
- the "Right now" block of every message (`cloud_world.snapshot`), part by part.

`see(...)` gives a `CanSee`. Its `paragraph()` is the prompt's words and its `data_classes()` is
the structured list the settings routes return. Every field needs words in `WORDS`: a field
added to a collection with none makes `see` raise, and one with words changes the text, so the
words cannot fall behind the data (tests/test_lucy_cloud_cansee.py).

Tempo, key, energy, a steady-beat mark and the intro and outro lengths are switched on by the
flag `lucy.cloud_measured`; a song's genre, style family and year by `lucy.cloud_tags`. Both are
on by default.
`measured_for(engine, workspace_id, features)` is what a turn calls: None when the flag is off
for the account, else the account's measurements to pass to `CloudData`; `tags_for(features)`
says whether to pass `tags=True`.
"""

from __future__ import annotations

from collections.abc import Callable, Container, Mapping
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy.engine import Engine

from selecta import flags
from selecta.lucy import cloud_port

MEASURED_FLAG = "lucy.cloud_measured"
"""On for an account: its turns read what analysis measured of its songs (`measured_for`)."""
TAGS_FLAG = "lucy.cloud_tags"
"""On for an account: its songs carry their genre, style family and year from the tags."""
PLANS_FLAG = "lucy.cloud_plans"
"""The plan path (ADR-0490). Tempo and key travel only on it, so both flags must be on."""
MEMORY_FLAG = "learning.lucy_memory"
"""On for an account: every turn carries the house rules kept in What Lucy remembers
(`cloud_seeds.house_rules`), so the settings list says they are sent."""

TRACKS, MIX_SONGS, MIXES, REQUESTS = "tracks", "mixSongs", "mixes", "requests"
WORDS: Mapping[str, Mapping[str, str]] = {
    TRACKS: {
        "title": "title", "artist": "artist", "album": "album", "minutes": "length",
        "never_play": "never play mark",
        "where": "where it is kept (an open device or the cloud library)",
        "bpm": "tempo (BPM)", "key": "musical key",
        "energy": "energy (1 calmest to 10 most intense, within the library)",
        "blendable": "steady-beat mark (whether it can be beatmatched)",
        "intro_bars": "intro length in bars", "outro_bars": "outro length in bars",
        "genre": "genre (as tagged)",
        "family": "style family (afro, hiphop, latin, rnb, dance, rock or pop)",
        "year": "release year",
    },
    MIX_SONGS: {"position": "position", "title": "title", "artist": "artist",
                "minutes": "length", "bpm": "tempo (BPM)", "key": "musical key",
                "energy": "energy (1 calmest to 10 most intense, within the library)"},
    MIXES: {"name": "name", "songs": "number of songs", "current": "which one is current"},
    # the open room's waiting requests, offered only on a turn from the Rooms page; the "Right
    # now" block's room part already says these songs and their votes are sent
    REQUESTS: {"title": "title", "artist": "artist", "votes": "votes",
               "status": "whether it is waiting, accepted or does not fit"},
}
"""Each personal collection's fields, in the words the prompt and the settings page use."""
NOT_PERSONAL = ("plans",)
"""Collections that hold product facts, the same for everyone: no part of what is seen."""

ASKED = {"tempo": "bpm", "key": "key", "energy": "energy"}
"""What people ask of a song that has to be measured, and the field that would carry it."""
MEASURED_WORDS = {"blendable": "steady beat", "intro_bars": "intro", "outro_bars": "outro"}
"""Short words for the other measured fields (`cloud_port.MEASURED_FIELDS`), for the note that
says which of a song's fields are there only where SelectaDJ measured them."""
LABELS = ("genre", "year", "mood")
"""What people ask of a song that a tag would carry. Unreadable while no field has the name."""
NEVER_SENT: Mapping[str, tuple[str, tuple[str, ...]]] = {
    "lyrics": ("Lyrics", ("lyrics",)),
    "files": ("File names and folders", ("file names", "folders")),
    "audio": ("Audio", ("audio",)),
    "history": ("Listening history", ("listening history",)),
}
"""Never sent in Cloud, whatever the person chose (ADR-0476): the settings list's id, its label
there, and the words the prompt uses."""
NEVER = tuple(word for _label, words in NEVER_SENT.values() for word in words)

DEVICES, PLAYING, ROOM = "devices", "playing", "room"


@dataclass(frozen=True)
class NowPart:
    """One part of the "Right now" block: the `cloud_world.snapshot` keys it is made from."""

    id: str
    keys: tuple[str, ...]
    words: str
    """`{whose}` is "their" in the prompt and "your" on the settings page."""


NOW: tuple[NowPart, ...] = (
    NowPart(DEVICES, ("sender", "devices", "default_speaker"),
            "the names and kinds of {whose} devices, which are open, how many songs each "
            "holds, which one the message came from and the default speaker"),
    NowPart(PLAYING, ("speaker", "speaker_state", "speaker_is_someone_elses", "playing",
                      "position", "mix"),
            "which device is playing, whether it is another member's, which song is playing "
            "(its title, artist and place in the current mix), how far into it, and the "
            "current mix's name"),
    NowPart(ROOM, ("room",),
            "the songs waiting in {whose} open room, with their votes"),
)
DEVICE_SENT = ("name", "kind", "open", "songs")
"""The parts of a device row the block's words use; its id and its owner's id never leave."""

_CONVERSATION = "What you write to Lucy"
_SEE = ('You can see this conversation; each song\'s {songs}{measured}; the current '
        "mix's songs in order ({mix_songs}); the person's saved mixes ({mixes}); and the "
        '"Right now" block ({now}).')
_MEASURED = " ({named} only where SelectaDJ measured them; blank means not measured)"
_CANNOT = " You cannot see {missing}."
_SONGS = "Your songs: {words}"
_SONGS_MEASURED = "Your songs' {words}, where SelectaDJ measured them"
_SONGS_NOT = "Your songs' {words}"
_MIXES = "Your current mix's songs in order ({mix_songs}) and your saved mixes ({mixes})"
_NOW = "With every message: {words}"
_MEMORY = "With every message: the house rules you keep in What Lucy remembers, in your own words"

STATIC_TEXT = "\n".join([
    _CONVERSATION, _SEE, _MEASURED, _CANNOT, _SONGS, _SONGS_MEASURED, _SONGS_NOT, _MIXES,
    _NOW, _MEMORY, *(label for label, _words in NEVER_SENT.values()), *(part.words for part in NOW),
    *(words for fields in WORDS.values() for words in fields.values()),
    *ASKED, *MEASURED_WORDS.values(), *LABELS, *NEVER,
])
"""Every word typed by hand here, for the test that no price, plan name or count is among it."""


def listed(items: list[str], last: str = "and") -> str:
    """One item, "a and b", or "a, b and c"."""
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {last} {items[-1]}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


@dataclass(frozen=True)
class CanSee:
    """What one account's Lucy is given in one request."""

    tracks: tuple[str, ...]
    mix_songs: tuple[str, ...]
    mixes: tuple[str, ...]
    devices: bool = True
    """Whether the "Right now" block tells of the person's devices."""
    rooms: bool = True
    """Whether it tells of an open room's waiting songs."""
    memory: bool = False
    """Whether every message carries the house rules kept in What Lucy remembers."""

    def has(self, field: str) -> bool:
        """Whether a song has this field in this request."""
        return field in self.tracks

    def measured(self) -> list[str]:
        """Of tempo, key and energy: the ones a song has here."""
        return [name for name, field in ASKED.items() if field in self.tracks]

    def measured_named(self) -> list[str]:
        """Every measured field a song has here, in short words: tempo, key and energy as
        people ask for them, then the steady beat and the intro and outro."""
        short = {field: ask for ask, field in ASKED.items()} | MEASURED_WORDS
        return [short[name] for name in self.tracks if name in cloud_port.MEASURED_FIELDS]

    def unmeasured(self) -> list[str]:
        """Of tempo, key and energy: the ones no song has here."""
        return [name for name, field in ASKED.items() if field not in self.tracks]

    def unlabelled(self) -> list[str]:
        """Of genre, year and mood: the ones no song has here."""
        return [name for name in LABELS if name not in self.tracks]

    def _now(self) -> list[NowPart]:
        on = {DEVICES: self.devices, PLAYING: True, ROOM: self.rooms}
        return [part for part in NOW if on[part.id]]

    def _words(self, collection: str, fields: tuple[str, ...]) -> list[str]:
        return [WORDS[collection][name] for name in fields]

    def paragraph(self) -> str:
        """The prompt's words: what she can see in this request, and what she cannot."""
        seen = self._words(TRACKS, self.tracks)
        named = self.measured_named()
        text = _SEE.format(
            songs=listed(seen),
            measured=_MEASURED.format(named=listed(named)) if named else "",
            mix_songs=", ".join(self._words(MIX_SONGS, self.mix_songs)),
            mixes=", ".join(self._words(MIXES, self.mixes)),
            now="; ".join(part.words.format(whose="their") for part in self._now()),
        )
        missing = [*self.unmeasured(), *self.unlabelled(), *NEVER]
        return text + _CANNOT.format(missing=listed(missing, "or"))

    def data_classes(self) -> list[dict[str, Any]]:
        """The settings page's list: what SelectaDJ's AI provider is sent, and what it is not.
        Each entry is `{"id", "label", "sent"}`."""
        asked = set(cloud_port.MEASURED_FIELDS)
        base = tuple(name for name in self.tracks if name not in asked)
        found: list[dict[str, Any]] = [
            {"id": "conversation", "label": _CONVERSATION, "sent": True},
            {"id": "catalogue", "sent": True,
             "label": _SONGS.format(words=listed(self._words(TRACKS, base)))},
        ]
        measured = tuple(name for name in self.tracks if name in asked)
        if measured:
            found.append({"id": "measured", "sent": True, "label": _SONGS_MEASURED.format(
                words=listed(self._words(TRACKS, measured)))})
        found.append({"id": "mixes", "sent": True, "label": _MIXES.format(
            mix_songs=", ".join(self._words(MIX_SONGS, self.mix_songs)),
            mixes=", ".join(self._words(MIXES, self.mixes)))})
        if self.memory:
            found.append({"id": "memory", "sent": True, "label": _MEMORY})
        shown = {part.id for part in self._now()}
        for part in NOW:
            found.append({"id": part.id, "sent": part.id in shown, "label": _NOW.format(
                words=part.words.format(whose="your"))})
        missing = [*self.unmeasured(), *self.unlabelled()]
        if missing:
            found.append({"id": "unmeasured", "sent": False,
                          "label": _SONGS_NOT.format(words=listed(missing))})
        found += [{"id": name, "label": label, "sent": False}
                  for name, (label, _words) in NEVER_SENT.items()]
        return found

    def provider_receives(self) -> list[str]:
        """The labels of everything sent, for `GET /api/lucy-cloud/memory`."""
        return [item["label"] for item in self.data_classes() if item["sent"]]


@dataclass(frozen=True)
class _Fields:
    """A data port that only says which fields a song has: for a request with no turn."""

    names: tuple[str, ...]

    def track_fields(self) -> tuple[str, ...]:
        return self.names


@dataclass(frozen=True)
class _Ctx:
    data: Any


def collections() -> dict[str, Any]:
    """The collections of Cloud Lucy's bundle, by name."""
    from selecta.lucy import cloud_ops  # the bundle imports nothing from here

    found: dict[str, Any] = {}
    for operation in cloud_ops.bundle().operations:
        output = operation.output
        if getattr(output, "kind", None) == "collection":
            found.setdefault(output.name, output)
    return found


def fields_of(ctx: Any) -> dict[str, tuple[str, ...]]:
    """Each personal collection's field names for this context, asked of the collection itself.
    A collection that is neither worded in `WORDS` nor listed in `NOT_PERSONAL`, or a field
    with no words, is an error: the words must be written before the data is sent."""
    found: dict[str, tuple[str, ...]] = {}
    for name, one in collections().items():
        if name in NOT_PERSONAL:
            continue
        if name not in WORDS:
            raise LookupError(f"cloud_cansee has no words for the collection {name!r}")
        names = tuple(spec.name for spec in one.fields(ctx))
        unworded = [field for field in names if field not in WORDS[name]]
        if unworded:
            raise LookupError(f"cloud_cansee has no words for {name} fields {unworded}")
        found[name] = names
    return found


def see(ctx: Any, *, devices: bool = True, rooms: bool = True) -> CanSee:
    """What Lucy is given, for a context whose `data` is the turn's `CloudData`."""
    fields = fields_of(ctx)
    return CanSee(tracks=fields[TRACKS], mix_songs=fields[MIX_SONGS], mixes=fields[MIXES],
                  devices=devices, rooms=rooms)


def for_turn(data: Any, facts: Any = None) -> CanSee:
    """For one turn of the plan path: `data` is its `CloudData`, so tempo and key are seen
    exactly when this turn's songs have them. `facts` (`cloud_facts.Facts`) says whether
    devices and Rooms are on for the account; left out, both are taken to be."""
    return see(_Ctx(data), devices=getattr(facts, "devices_on", True),
               rooms=getattr(facts, "rooms_on", True))


def for_account(facts: Any = None, *, measured: bool = False, tags: bool = False,
                devices: bool | None = None, rooms: bool | None = None,
                memory: bool = False) -> CanSee:
    """With no turn at hand: the plain tool path, and the settings routes. `measured` true
    means every measured field (tempo, key, energy, the steady beat, the intro and outro) may
    be sent for this account, whether or not a song has one yet; `tags` the same for genre,
    style family and year. `memory` true means the house rules of What Lucy remembers go with
    every message."""
    names = (cloud_port.BASE_FIELDS + (cloud_port.TAG_FIELDS if tags else ())
             + (cloud_port.MEASURED_FIELDS if measured else ()))
    seen = see(
        _Ctx(_Fields(names)),
        devices=getattr(facts, "devices_on", True) if devices is None else devices,
        rooms=getattr(facts, "rooms_on", True) if rooms is None else rooms,
    )
    return replace(seen, memory=memory)


Features = Mapping[str, bool] | Container[str] | Callable[[str], bool] | None


def flag_on(features: Features, flag_id: str) -> bool:
    """Whether a flag is on in `features`: a mapping of flag id to on, a set of the ids that
    are on, or a function asked for one id. None asks the build (and a request's own bound
    answers). A flag this build does not have is off."""
    try:
        if features is None:
            return bool(flags.on(flag_id))
        if callable(features):
            return bool(features(flag_id))
        if isinstance(features, Mapping):
            return bool(features.get(flag_id))
        return flag_id in features
    except KeyError:
        return False


def measured_for(engine: Engine, workspace_id: str,
                 features: Features = None) -> dict[int, dict[str, Any]] | None:
    """What a plan-path turn passes to `CloudData(ctx, measured=...)`: None when
    `lucy.cloud_measured` is off for the account (nothing measured is read or sent), else its
    measured facts by song id. `features` is how the turn knows its flags (`flag_on`)."""
    if not flag_on(features, MEASURED_FLAG):
        return None
    return cloud_port.read_measured(engine, workspace_id)


def tags_for(features: Features = None) -> bool:
    """Whether a plan-path turn gives songs their genre, style family and year."""
    return flag_on(features, TAGS_FLAG)


def account_view(conn: Any, principal: Any, rules: Any = None) -> CanSee:
    """What this person's Lucy may be given, for the settings routes, inside the caller's
    transaction. Devices and Rooms are decided as a turn decides them (`cloud_facts.read`).
    The measured fields count as sent when both the plan path and `lucy.cloud_measured` are
    on for the account, whether or not one of its songs has been measured yet; genre, style
    family and year likewise with `lucy.cloud_tags`; the house rules with `learning.lucy_memory`
    (only the plan path sends them, `cloud_seeds.house_rules`)."""
    from selecta.billing import live_prices
    from selecta.flags import cloud_gate
    from selecta.flags.rules import RulesCache
    from selecta.lucy import cloud_facts
    from selecta.persistence import db_now

    facts = cloud_facts.read(
        conn, principal.workspace.id, db_now(conn), user_id=principal.user.id, rules=rules,
        prices=live_prices.catalogue(),  # no price is said here, so none is fetched
    )
    wanted = [flag_id for flag_id in (MEASURED_FLAG, TAGS_FLAG, PLANS_FLAG, MEMORY_FLAG)
              if flag_id in flags.registry()]
    if isinstance(rules, RulesCache):
        answers = cloud_gate.decide_many(conn, principal, wanted, rules)
    else:
        answers = {flag_id: flag_on(None, flag_id) for flag_id in wanted}
    plans = bool(answers.get(PLANS_FLAG))
    return for_account(facts, measured=bool(answers.get(MEASURED_FLAG)) and plans,
                       tags=bool(answers.get(TAGS_FLAG)) and plans,
                       memory=bool(answers.get(MEMORY_FLAG)) and plans)


__all__ = ["ASKED", "LABELS", "MEASURED_FLAG", "MEASURED_WORDS", "MEMORY_FLAG", "NEVER",
           "NEVER_SENT",
           "NOT_PERSONAL", "NOW", "PLANS_FLAG", "STATIC_TEXT", "TAGS_FLAG", "WORDS", "CanSee",
           "account_view", "collections", "fields_of", "flag_on", "for_account", "for_turn",
           "listed", "measured_for", "see", "tags_for"]
