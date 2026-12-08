"""Cloud Lucy's built-in planner: real help with no AI model and no AI cost (ADR-0490, task 7).

When an account has used its allowance, or no model can be reached, the plan cards promise that
"a simpler built-in planner answers". This is it. `respond` reads the person's words with a few
small rules, writes one WeftAI plan for the Cloud bundle (`cloud_ops`), runs it through the
host's `run_plan`, and writes a short answer from the typed results.

It is deterministic: the same words and the same library give the same plan and the same
answer. There is no randomness and no clock. It never judges tempo, key or mood, and it says so
when it makes a mix. It reads one message at a time and keeps nothing between messages.

Song choices need the library before the plan can name positions, so `respond` first reads
through the turn's data port (`cloud_port.CloudData`, the same reads the plan's own steps make,
kept in memory for the turn) and then writes a plan that stands on its own: search, pick by
position, propose.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from selecta.lucy import intent, policy
from selecta.lucy.cloud_port import label
from selecta.lucy.cloud_tools import STOP, fold
from selecta.mix_contract import MAX_SONGS, NAME_LIMIT

log = logging.getLogger("selecta.lucy.cloud")

Write = Callable[[str], Awaitable[None]]
RunPlan = Callable[[dict], Awaitable[dict]]

KINDS = ("make", "add", "remove", "mix", "have", "count", "artists", "mixes", "long", "help")
"""Every kind of request `read` can return. "long" and "help" run no plan."""

DEFAULT_SONGS = 12
"""Songs in a new mix when the person gave no length and no number."""
DEFAULT_ADD = 3
"""Songs added for an artist or a word when the person gave no number."""
LONG_WORDS = 45
"""A message with more words than this is too long for the rules to read safely."""
SEARCH_WORDS = 6
"""A message the rules cannot read, with at most this many words, is looked for in the library
before the help sentence: "Burna Boy" on its own, or "something by Sade for tonight"."""
SHOWN_LINES = 5
MIX_LINES = 10
UNKNOWN_MINUTES = 4.0
"""The length assumed for a song with no recorded length, when no other song has one."""

HELP = ('Right now I can only follow short, simple requests: making a mix by length or number '
        'of songs, adding or removing songs in your current mix, and looking things up in your '
        'library and mixes, for example "make a 1 hour mix with Burna Boy" or "do I have '
        'anything by Sade?".')
CANNOT_FEEL = "I can't judge tempo, key, energy, genre or mood right now."
NOT_USED = "Tempo and key were not used."
NOTHING_SAVED = "It is in the Your mix pane, and nothing is saved until you press Save."
OFF = "Proposals are switched off in Lucy's settings, so I proposed nothing."
PROBLEM = "SelectaDJ could not do that just now. Nothing was changed. Try once more."
EMPTY_LIBRARY = ("Your library is empty, so there is nothing to work with yet. Connect your "
                 "music first.")
NO_MIX = "There is no current mix yet."

_UNITS = {name: number for number, name in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
# A length is a number and a unit that ends there: "2 hours", "90min", "an hour", never
# "2 house tracks" (the unit must not run on into another word). The same rule as the Cloud
# turn loop's own length patterns, with "an hour" and "half an hour" added.
LENGTH = re.compile(
    rf"\b(half an|half a|half|an|a|\d+(?:\.\d+)?|{'|'.join(_UNITS)})[\s-]*"
    r"(hours?|hrs?|h|minutes?|mins?)(?![a-z])(\s+and a half)?",
    re.IGNORECASE,
)
_NUMBER_WORDS = "|".join(sorted(map(re.escape, intent.NUMBERS), key=len, reverse=True))
COUNT = re.compile(
    rf"\b(\d{{1,3}}|{_NUMBER_WORDS})\s+(?:more\s+|other\s+|extra\s+|new\s+)?"
    r"(?:songs?|tracks?|tunes?|records?)\b",
    re.IGNORECASE,
)
_MIX = r"(?:mix|set|playlist)"
_MY_MIX = rf"(?:my|the|this)(?: current)? {_MIX}"
_LIBRARY = r"(?:library|music|collection|songs)"
GREETING = re.compile(
    r"^\W*(?:(?:hey|hi|hello|yo|ok|okay|so|abeg|please|pls|lucy)\b[\s,!.]*)+", re.IGNORECASE)
POLITE = re.compile(
    r"^(?:(?:can|could|would|will) you (?:please )?|i(?:'d| would) like you to |please )",
    re.IGNORECASE,
)
TAIL = re.compile(
    r"(?:[\s,]+(?:please|pls|thanks|thank you|for me|(?:and|then) save it|now))+$",
    re.IGNORECASE,
)
MIXES = re.compile(
    r"\b(?:what|which|list|show|see|any)\b.*\bmixes\b|\bmy (?:saved )?mixes\b|\bsaved mixes\b",
    re.IGNORECASE,
)
ARTISTS = re.compile(
    r"\b(?:which|what|who)\b.*\bartists?\b.*\bmost\b|\bmost songs by\b|\btop artists\b",
    re.IGNORECASE,
)
REMOVE = re.compile(
    r"^(?:remove|take out|drop|delete|cut|lose|get rid of)\s+(.+?)"
    rf"(?:\s+(?:from|out of|off)\s+{_MY_MIX})?$"
    rf"|^take\s+(.+?)\s+(?:out|off)(?:\s+of\s+{_MY_MIX})?$",
    re.IGNORECASE,
)
ADD = re.compile(
    r"^(?:add|put|include|throw in)\s+(.+?)"
    rf"(?:\s+(?:to|in|into|on|onto|for)\s+(?:it|(?:my|the|this)(?: current)?(?: {_MIX})?))?$",
    re.IGNORECASE,
)
MIX_NEXT = re.compile(r"\b(?:what|whats|what's|which)\b.*\bnext\b|^next$", re.IGNORECASE)
MIX_LENGTH = re.compile(
    rf"\bhow (?:long|many)\b.*\b{_MIX}\b|\b(?:length|duration) of {_MY_MIX}\b", re.IGNORECASE)
MIX_SONGS = re.compile(
    rf"\b(?:what|whats|what's|which|show|list|tell)\b.*\b(?:in|on) {_MY_MIX}\b"
    rf"|\bshow (?:me )?{_MY_MIX}\b|^(?:my |the )?(?:current )?{_MIX}$",
    re.IGNORECASE,
)
COUNT_BY = re.compile(
    r"^how many (?:songs |tracks |tunes )?(?:do i have |have i got |are there )?"
    r"(?:by|from|of)\s+(.+?)"
    rf"(?:\s+do i have|\s+have i got|\s+are there|\s+(?:are )?in my {_LIBRARY})*$",
    re.IGNORECASE,
)
COUNT_OF = re.compile(r"^how many (.+?) (?:songs|tracks|tunes)\b", re.IGNORECASE)
COUNT_ALL = re.compile(
    r"^how many (?:songs|tracks|tunes)\s+(?:do i have|have i got|are there|are in|in)\b",
    re.IGNORECASE,
)
HAVE = (
    re.compile(r"^(?:do i|have i|did i)\s+(?:have|got|own)\s+(?:got\s+)?(.+?)"
               rf"(?:\s+in my {_LIBRARY})?$", re.IGNORECASE),
    re.compile(rf"^(?:is|are)\s+(.+?)\s+in my {_LIBRARY}$", re.IGNORECASE),
    re.compile(rf"^(?:is there|are there|got|any)\s+(.+?)(?:\s+in my {_LIBRARY})?$",
               re.IGNORECASE),
    re.compile(rf"^(?:search|look|find|check)(?: in| through)?(?: my {_LIBRARY})?(?: for)?\s+"
               r"(.+)$", re.IGNORECASE),
)
PLAY_SOME = re.compile(
    r"^play\s+(?:(?:some|anything by|something by|songs by|music by|a song by)\s+)?(.+)$",
    re.IGNORECASE,
)
"""Asking to play something by name: "play some Sade", and plain "play Rema". Lucy cannot start
playback, so the answer says so and then says whether the library has it."""
FEEL = re.compile(r"\b(?:bpm|tempo|key|energy|genre|mood|vibe)\b", re.IGNORECASE)
"""Things the rules cannot judge. A message that depends on one gets an honest no."""
REFERS_BACK = re.compile(
    rf"^(?:actually[\s,]+|no[\s,]+)?make (?:it|this|that|them|{_MY_MIX})\b", re.IGNORECASE)
MAKE = re.compile(
    r"\b(?:make|build|create|put together|give me|i want|i'd like|i need|need|mix me|do me)\b",
    re.IGNORECASE,
)
MIX_WORD = re.compile(rf"\b{_MIX}\b", re.IGNORECASE)
CALLED = re.compile(
    r"\b(?:called|named|titled)\s+[\"'“‘]?(.+?)[\"'”’]?"
    r"(?=\s+(?:with|by|of|from|featuring)\b|$)",
    re.IGNORECASE,
)
WITHOUT = re.compile(
    r"(?:(?:,|\bbut|\band)\s*(?:no|not|without)|\s(?:without|except|minus))\s+(.+)$",
    re.IGNORECASE,
)
NAMED = re.compile(r"\b(?:by|with|of|from|featuring)\s+(.+)$", re.IGNORECASE)
OCCASION = re.compile(r"\s+for\s+(?:a|an|my|the|our|this|tonight|me)\b.*$", re.IGNORECASE)
EVERY = re.compile(r"\b(?:all|every|everything)\b", re.IGNORECASE)
SPLIT = re.compile(r"\s*,\s*(?:and\s+|or\s+)?|\s+and\s+|\s+or\s+|\s*&\s*", re.IGNORECASE)
LEAD = re.compile(
    r"^(?:(?:some|more|any|small|a bit of|a little|a few|a couple of|a couple|all of my|"
    r"all my|all the|all|my|the songs?|the tracks?|songs?|tracks?|tunes|music|anything|"
    r"something|everything|stuff|the artist|artist)(?:\s+(?:by|from|of))?\s+)+",
    re.IGNORECASE,
)
TRAIL = re.compile(
    r"(?:\s+(?:songs?|tracks?|tunes|music|stuff|ones?|too|as well|in it|on it))+$",
    re.IGNORECASE,
)
POSSESSIVE = re.compile(r"['’]s\b", re.IGNORECASE)
WORD = re.compile(r"[\w']+", re.UNICODE)
OPERATION_WORDS = re.compile(r"\b[a-z][A-Za-z]*\.[a-zA-Z]+\b|\$")
SENTENCE = re.compile(r"(?<=[.!?])\s+")
GENERIC = frozenset({
    "it", "that", "this", "them", "one", "something", "anything", "everything", "anyone",
    "someone", "anyone similar", "something similar", "similar", "more", "all", "library",
    "my library", "mix", "the mix", "my mix", "songs", "song", "music", "tracks", "stuff",
})
PLAIN = frozenset({
    "short", "quick", "long", "little", "new", "good", "nice", "great", "big", "small",
    "another", "fresh", "proper", "decent", "whole", "full",
})
"""Words before "mix" that describe its size or quality, not what to search for."""
BEFORE_MIX_STOP = frozenset({
    "a", "an", "me", "some", "the", "my", "make", "build", "create", "want", "need", "like",
    "give", "start", "plan", "together", "do",
})
_GAP = "\x00"


@dataclass(frozen=True)
class Ask:
    """What one message asks for, as the rules read it. Names are the person's own words,
    cleaned; nothing here has been looked up in the library yet."""

    kind: str
    names: tuple[str, ...] = ()
    phrase: str = ""
    """All the names as one search, for an artist whose name holds "and" or a comma."""
    without: tuple[str, ...] = ()
    songs: int | None = None
    minutes: float | None = None
    called: str = ""
    about: str = ""
    """For "mix": "songs", "length" or "next". For "have": "play" when they asked to play.
    For "help": "feel" when the message depends on tempo, key, energy, genre or mood, and
    "search" when a short message no rule reads may be a name (`names`) to look for."""
    everything: bool = False


class _FromHost(Exception):
    """Something `write` or `run_plan` raised (a stop, a timeout): the host's own signal."""

    def __init__(self, cause: BaseException) -> None:
        super().__init__(str(cause))
        self.cause = cause


# Reading the request ---------------------------------------------------------------------


def asked_minutes(text: str) -> float | None:
    """The length the words ask for, in minutes: "2 hours 30 min" is 150, "an hour and a half"
    is 90, "half an hour" is 30, and words that name no length give None."""
    hours: list[float] = []
    minutes: list[float] = []
    for amount, unit, half in LENGTH.findall(text):
        word = amount.casefold()
        value = (0.5 if word.startswith("half") else 1.0 if word in {"a", "an"}
                 else float(_UNITS.get(word) or word))
        value += 0.5 if half else 0.0
        (hours if unit.casefold().startswith("h") else minutes).append(value)
    total = max(hours, default=0.0) * 60 + max(minutes, default=0.0)
    return total or None


def asked_songs(text: str) -> int | None:
    """The number of songs the words ask for ("20 songs", "two more tracks"), or None."""
    found = COUNT.search(text)
    if found is None:
        return None
    word = found.group(1).casefold()
    number = int(word) if word.isdigit() else intent.NUMBERS.get(word)
    return number if number and number >= 1 else None


def _tidy(text: str | None) -> str:
    """The message on one line, without a greeting, a "can you" or a "please"."""
    words = " ".join((text or "").split())
    words = GREETING.sub("", words)
    words = POLITE.sub("", words).strip().rstrip(".!?…").strip()
    return TAIL.sub("", words).strip().rstrip(".!?,…").strip()


def _search_words(name: str) -> list[str]:
    return [word for word in WORD.findall(fold(name)) if word not in STOP]


def _key(text: str | None) -> str:
    """A title or a name for comparing: folded, without punctuation ("Hey Ya!") and without
    the small words a search skips ("By Your Side")."""
    return " ".join(_search_words(text or ""))


def _name(raw: str) -> str | None:
    """One name to search for, or None when the words name nothing ("it", "some songs")."""
    name = raw.strip().strip("\"'“”‘’").strip()
    led = LEAD.sub("", name + " ").strip()
    name = TRAIL.sub("", led)
    if name != led:
        # "the slow songs" is "slow"; "The Weeknd" keeps its "The"
        name = re.sub(r"^the\s+", "", name, flags=re.IGNORECASE)
    name = POSSESSIVE.sub("", name).strip(" \"'“”‘’.,;:!?")
    if not name or name.casefold() in GENERIC or not _search_words(name):
        return None
    return policy.clean_text(name, 80) or None


def _names(raw: str) -> tuple[tuple[str, ...], str]:
    """The names in a phrase ("Sade, Frank Ocean and Bon Iver") and the phrase as one name."""
    parts = [name for name in map(_name, SPLIT.split(raw)) if name]
    names = tuple(dict.fromkeys(parts))[:8]
    whole = _name(raw) or ""
    return names, whole if len(names) > 1 else (names[0] if names else "")


def _without_numbers(text: str) -> str:
    return re.sub(r"\s+", " ", COUNT.sub(" ", LENGTH.sub(" ", text))).strip()


def _before_mix(text: str) -> str:
    """The describing words just before "mix": "Afrobeats" in "a 30 minute Afrobeats mix"."""
    found = list(MIX_WORD.finditer(text))
    if not found:
        return ""
    kept: list[str] = []
    for word in reversed(text[:found[-1].start()].split()):
        if word == _GAP or word.casefold().strip(",.") in BEFORE_MIX_STOP:
            break
        kept.append(word)
    return " ".join(word for word in reversed(kept) if word.casefold() not in PLAIN)


def _read_make(words: str) -> Ask:
    rest = words
    called = ""
    if (found := CALLED.search(rest)) is not None:
        called = policy.clean_text(found.group(1), NAME_LIMIT).strip()
        rest = (rest[:found.start()] + rest[found.end():]).strip()
    without: tuple[str, ...] = ()
    if (found := WITHOUT.search(rest)) is not None:
        without, _whole = _names(found.group(1))
        rest = rest[:found.start()].strip()
    marked = re.sub(r"\s+", " ", COUNT.sub(f" {_GAP} ", LENGTH.sub(f" {_GAP} ", rest))).strip()
    raw = ""
    if (found := NAMED.search(marked)) is not None:
        raw = OCCASION.sub("", found.group(1).replace(_GAP, " "))
    else:
        raw = _before_mix(OCCASION.sub("", marked))
    names, phrase = _names(raw)
    return Ask("make", names=names, phrase=phrase, without=without, songs=asked_songs(rest),
               minutes=asked_minutes(rest), called=called,
               everything=bool(names and EVERY.search(raw)))


def read(text: str | None) -> Ask:
    """What a message asks for. Pure: the same words always give the same `Ask`."""
    words = _tidy(text)
    if not words:
        return Ask("help")
    if len(words.split()) > LONG_WORDS:
        return Ask("long", songs=asked_songs(words), minutes=asked_minutes(words))
    if FEEL.search(words):
        return Ask("help", about="feel")
    if MIXES.search(words):
        return Ask("mixes")
    if ARTISTS.search(words):
        return Ask("artists")
    if (found := REMOVE.match(words)) is not None:
        names, phrase = _names(found.group(1) or found.group(2))
        return Ask("remove", names=names, phrase=phrase) if names else Ask("help")
    if (found := ADD.match(words)) is not None:
        target = found.group(1)
        songs = asked_songs(target)
        named = _without_numbers(target)
        if songs:
            # "two more songs by Missy Elliott": what is left starts at "by"
            named = re.sub(r"^(?:by|from|of)\s+", "", named, flags=re.IGNORECASE)
        names, phrase = _names(named)
        if names or songs:
            return Ask("add", names=names, phrase=phrase, songs=songs)
        return Ask("help")
    if (found := COUNT_BY.match(words)) is not None:
        names, phrase = _names(found.group(1))
        if names:
            return Ask("count", names=names, phrase=phrase)
    if COUNT_ALL.match(words) and not MIX_WORD.search(words):
        return Ask("count")
    if (found := COUNT_OF.match(words)) is not None and not MIX_WORD.search(words):
        names, phrase = _names(found.group(1))
        if names:
            return Ask("count", names=names, phrase=phrase)
    if MIX_NEXT.search(words):
        return Ask("mix", about="next")
    if MIX_LENGTH.search(words):
        return Ask("mix", about="length")
    if MIX_SONGS.search(words):
        return Ask("mix", about="songs")
    if (found := PLAY_SOME.match(words)) is not None and not MIX_WORD.search(found.group(1)):
        # "play my mix" names no song to look for: it falls through to the plain help
        names, phrase = _names(found.group(1))
        if names:
            return Ask("have", names=names, phrase=phrase, about="play")
    for pattern in HAVE:
        if (found := pattern.match(words)) is not None:
            names, phrase = _names(found.group(1))
            if names:
                return Ask("have", names=names, phrase=phrase)
    if REFERS_BACK.match(words):
        return Ask("help")
    sized = asked_minutes(words) is not None or asked_songs(words) is not None
    if sized or (MAKE.search(words) and MIX_WORD.search(words)):
        return _read_make(words)
    return _unread(words)


def _unread(words: str) -> Ask:
    """A message no rule reads. A short one may still be a name ("Burna Boy", "something by
    Sade for tonight"): its names come along, so the help sentence can follow what the library
    has for them. A mix word or a longer message names nothing to look for."""
    if len(words.split()) > SEARCH_WORDS or MIX_WORD.search(words) or PLAY_SOME.match(words):
        return Ask("help")  # "play it" named nothing to look for
    named = NAMED.search(words)
    names, phrase = _names(OCCASION.sub("", named.group(1) if named else words))
    return Ask("help", names=names, phrase=phrase, about="search") if names else Ask("help")


# Choosing songs --------------------------------------------------------------------------


def _text_of(track: Any) -> str:
    return fold(f"{track.title} {track.artist} {getattr(track, 'album', None) or ''}")


def _matches(track: Any, names: tuple[str, ...]) -> bool:
    hay = _text_of(track)
    wanted = [words for words in map(_search_words, names) if words]
    return any(all(word in hay for word in words) for words in wanted)


def spread(tracks: list[Any]) -> list[int]:
    """1-based positions of `tracks`, taken one artist at a time in the order artists first
    appear, so a mix is not one artist's songs in a row. One artist stays in library order."""
    queues: dict[str, list[int]] = {}
    for at, track in enumerate(tracks, 1):
        queues.setdefault(fold(track.artist), []).append(at)
    order: list[int] = []
    while any(queues.values()):
        for queue in queues.values():
            if queue:
                order.append(queue.pop(0))
    return order


def choose(tracks: list[Any], ask: Ask) -> tuple[list[int], dict[str, int]]:
    """Which of the found songs go in a new mix, as 1-based positions, and what was left out.

    Songs marked never play and songs the person ruled out are skipped. The rest are spread
    across artists, then cut to the number of songs asked for, or to the length asked for (the
    cut nearest to it), or to `DEFAULT_SONGS` when neither was given."""
    never = sum(1 for track in tracks if track.never_play)
    ruled = [track for track in tracks if not track.never_play and ask.without
             and _matches(track, ask.without)]
    out = {id(track) for track in ruled}
    usable = [at for at in spread(tracks)
              if not tracks[at - 1].never_play and id(tracks[at - 1]) not in out]
    left = {"never": never, "ruled": len(ruled), "usable": len(usable)}
    usable = usable[:MAX_SONGS]
    if ask.songs is not None:
        return usable[:max(ask.songs, 2)], left
    if ask.minutes is None:
        return (usable if ask.everything else usable[:DEFAULT_SONGS]), left
    known = [tracks[at - 1].minutes for at in usable if tracks[at - 1].minutes]
    usual = sum(known) / len(known) if known else UNKNOWN_MINUTES
    chosen: list[int] = []
    total = 0.0
    for at in usable:
        length = tracks[at - 1].minutes or usual
        if len(chosen) >= 2 and (total >= ask.minutes
                                 or total + length - ask.minutes > ask.minutes - total):
            break
        chosen.append(at)
        total += length
    return chosen, left


def _search_input(data: Any, ask: Ask) -> tuple[dict[str, Any], list[Any]]:
    """The `tracks.search` input for these names and what it finds now. Several names are
    first tried as one name, so "Earth, Wind & Fire" is one artist, not three searches."""
    if not ask.names:
        return {}, data.search()[0]
    if len(ask.names) == 1:
        given: dict[str, Any] = {"text": ask.names[0]}
        return given, data.search(ask.names[0])[0]
    whole = data.search(ask.phrase)[0] if ask.phrase and _search_words(ask.phrase) else []
    if whole:
        return {"text": ask.phrase}, whole
    queries = list(ask.names)
    return {"queries": queries}, data.search(None, queries)[0]


def _in_mix(mix: Any, ask: Ask) -> list[Any]:
    """The songs of the current mix a name points at: an exact title first, then an exact
    artist, then every song with all of the name's words in its title or artist."""
    songs = list(mix.songs)
    for wanted in ({_key(ask.phrase)}, {_key(name) for name in ask.names}):
        for field in ("title", "artist"):
            exact = [song for song in songs if _key(getattr(song, field)) in wanted]
            if exact:
                return exact
    return [song for song in songs if _matches(song, ask.names)]


# Saying it -------------------------------------------------------------------------------


def _quoted(ask: Ask) -> str:
    return " or ".join(f'"{name}"' for name in ask.names[:4])


def _count_words(count: int, noun: str = "song") -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def _these(count: int) -> str:
    return "This is the song" if count == 1 else f"These are the {count} songs"


def _length_words(minutes: float) -> str:
    whole = round(minutes)
    if whole >= 60 and whole % 60 == 0:
        return "1 hour" if whole == 60 else f"{whole // 60} hours"
    return f"{whole} minutes"


def _lines(items: list[Any], limit: int = SHOWN_LINES, numbered: bool = False) -> str:
    shown = [(f"{at}. " if numbered else "- ") + label(item.artist, item.title)
             for at, item in enumerate(items[:limit], 1)]
    if len(items) > limit:
        shown.append(f"and {len(items) - limit} more.")
    return "\n".join(shown)


def _step(result: dict, name: str) -> dict:
    steps = result.get("steps") or []
    return next((step for step in steps if isinstance(step, dict) and step.get("id") == name),
                {})


def _items(result: dict, name: str) -> list[Any]:
    return list(_step(result, name).get("items") or [])


def _plain(sentence: Any) -> str:
    """An operation's refusal in plain words: its own sentences, without the ones that are
    instructions to a model (they name operations or `$results`)."""
    kept = [one for one in SENTENCE.split(policy.clean_text(str(sentence or ""), 400))
            if one and not OPERATION_WORDS.search(one)]
    return " ".join(kept) or PROBLEM


def _refusal(result: Any) -> str | None:
    """Why a plan did not finish, or None when every step ran."""
    if not isinstance(result, dict):
        return PROBLEM
    for step in result.get("steps") or []:
        if isinstance(step, dict) and step.get("error"):
            return _plain(step["error"])
    return None if result.get("ok") else PROBLEM


def _nothing_found(ask: Ask, tags: bool = False) -> str:
    """Nothing matched: say what was looked at. With `lucy.cloud_tags` a genre tag was looked at
    too, but many songs carry none, so a style is never said to be missing."""
    if tags:
        return (f"Nothing in your library has {_quoted(ask)} in a title, artist, album or genre "
                "tag. Many songs have no genre tag, so I can't rule a style out.")
    return (f"Nothing in your library has {_quoted(ask)} in a title, artist or album. I match "
            "names only right now, not genres or moods.")


def _mix_name(ask: Ask) -> str:
    if ask.called:
        return ask.called
    base = ask.phrase or (_length_words(ask.minutes) if ask.minutes else "Library")
    return f"{base[:NAME_LIMIT - 4].strip()} mix"


# One handler per kind --------------------------------------------------------------------


@dataclass
class _Turn:
    ask: Ask
    data: Any
    run_plan: RunPlan
    write: Write
    proposals_on: bool


async def _make(turn: _Turn) -> None:
    ask = turn.ask
    if not turn.data.songs():
        result = await turn.run_plan({"steps": [{"id": "found", "op": "tracks.search",
                                                "input": {}}]})
        await turn.write(_refusal(result) or EMPTY_LIBRARY)
        return
    given, found = _search_input(turn.data, ask)
    ordinals, left = choose(found, ask)
    steps: list[dict] = [{"id": "found", "op": "tracks.search", "input": given}]
    proposing = turn.proposals_on and len(ordinals) >= 2
    name = _mix_name(ask)
    if len(ordinals) >= 2:
        steps.append({"id": "picked", "op": "tracks.pick",
                      "input": {"from": "$found", "ordinals": ordinals}})
    if proposing:
        source = _quoted(ask) if ask.names else "your whole library"
        steps.append({"id": "proposal", "op": "proposals.new", "input": {
            "from": "$picked", "name": name,
            "summary": (f"{_count_words(len(ordinals))} from {source}, in library order "
                        "spread across artists.")[:600]}})
    result = await turn.run_plan({"steps": steps})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    matched = _items(result, "found")
    picked = _items(result, "picked")
    if not picked:
        await turn.write(_too_few(ask, matched, left, turn.data.tags))
        return
    made = _step(result, "proposal").get("data") or {}
    parts: list[str] = []
    if proposing:
        parts.append(f'I\'ve proposed a new mix, "{name}": {_count_words(made.get("songs", 0))}, '
                     f'about {made.get("minutes", 0)} minutes. {NOTHING_SAVED}')
    else:
        parts.append(f"{OFF} {_these(len(picked))} I would have used:")
    parts.append(_lines(picked))
    parts.append(" ".join(_make_notes(ask, len(matched), len(picked), made, left)))
    await turn.write("\n".join(parts))


def _too_few(ask: Ask, matched: list[Any], left: dict[str, int], tags: bool = False) -> str:
    if not matched:
        return _nothing_found(ask, tags) + " I proposed nothing."
    if left["usable"] == 1:
        only = next(track for track in matched if not track.never_play
                    and not (ask.without and _matches(track, ask.without)))
        return (f"I found only one song to use: {label(only.artist, only.title)}. A mix needs "
                "at least two songs, so I proposed nothing.")
    return (f"I found {_count_words(len(matched))}, but none I can use: they are marked never "
            "play or you ruled them out. I proposed nothing.")


def _make_notes(ask: Ask, matched: int, picked: int, made: dict,
                left: dict[str, int]) -> list[str]:
    source = f"the {_count_words(matched)} matching {_quoted(ask)}" if ask.names else \
        f"all {_count_words(matched)} in your library"
    notes = [f"I chose from {source}, in library order spread across artists. {NOT_USED}"]
    if ask.songs is not None and picked < ask.songs:
        notes.append(f"You asked for {ask.songs}, and that is every one I could use.")
    elif ask.songs is None and ask.minutes is not None and made and \
            made.get("minutes", 0) < ask.minutes * 0.8 and picked >= left["usable"]:
        notes.append(f"That is shorter than the {_length_words(ask.minutes)} you asked for: "
                     "it is every song I could use.")
    elif ask.songs is None and ask.minutes is None and not ask.everything \
            and left["usable"] > picked:
        notes.append(f"You gave no length, so I stopped at {DEFAULT_SONGS} songs.")
    if left["never"]:
        notes.append(f"I left out {_count_words(left['never'])} you marked never play.")
    if left["ruled"]:
        notes.append(f"I left out {_count_words(left['ruled'])} you ruled out.")
    return notes


async def _add(turn: _Turn) -> None:
    ask = turn.ask
    mix = turn.data.current_mix()
    given, found = _search_input(turn.data, ask)
    steps: list[dict] = [{"id": "found", "op": "tracks.search", "input": given}]
    there = {song.song_id for song in mix.songs} if mix is not None else set()
    titles = {_key(name) for name in (*ask.names, ask.phrase)}
    named = [at for at, track in enumerate(found, 1) if _key(track.title) in titles]
    pool = named if named and ask.names else [
        at for at, track in enumerate(found, 1) if not track.never_play]
    fresh = [at for at in pool if found[at - 1].id not in there]
    limit = ask.songs or (1 if named else DEFAULT_ADD)
    ordinals = fresh[:limit]
    proposing = turn.proposals_on and mix is not None and bool(ordinals)
    if mix is not None and ordinals:
        steps.append({"id": "picked", "op": "tracks.pick",
                      "input": {"from": "$found", "ordinals": ordinals}})
    if proposing:
        steps.append({"id": "proposal", "op": "proposals.change", "input": {
            "add": "$picked",
            "summary": f"Adds {_count_words(len(ordinals))} to the end of the mix."}})
    result = await turn.run_plan({"steps": steps})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    matched = _items(result, "found")
    picked = _items(result, "picked")
    if not matched:
        empty = not turn.data.songs()
        await turn.write(EMPTY_LIBRARY if empty else _nothing_found(ask, turn.data.tags)
                         + " I added nothing.")
        return
    if mix is None:
        example = f"make a mix with {ask.names[0]}" if ask.names else "make a 1 hour mix"
        await turn.write(f"{NO_MIX} I found {_count_words(len(matched))}:\n{_lines(matched)}\n"
                         f'Say "{example}" to start one.')
        return
    if not picked:
        why = ("already in your mix" if pool else "marked never play, so I left them out")
        await turn.write(f"I found {_count_words(len(matched))}, and every one is {why}. "
                         "I changed nothing.")
        return
    parts: list[str] = []
    if proposing:
        made = _step(result, "proposal").get("data") or {}
        parts.append(f"I've proposed adding {_count_words(len(picked))} to the end of your "
                     f"mix, which would make it {_count_words(made.get('songs', 0))}, about "
                     f"{made.get('minutes', 0)} minutes. {NOTHING_SAVED}")
    else:
        parts.append(f"{OFF} {_these(len(picked))} I would have added:")
    parts.append(_lines(picked))
    notes: list[str] = []
    if len(fresh) > len(picked):
        notes.append(f"Those are the first {len(picked)} of {len(fresh)} songs not already "
                     f"in your mix, in library order. {NOT_USED}")
    marked = [track for track in picked if track.never_play]
    if marked:
        notes.append(f"{label(marked[0].artist, marked[0].title)} is marked never play; I "
                     "used it because you asked for it by name.")
    if notes:
        parts.append(" ".join(notes))
    await turn.write("\n".join(parts))


async def _remove(turn: _Turn) -> None:
    ask = turn.ask
    mix = turn.data.current_mix()
    going = _in_mix(mix, ask) if mix is not None else []
    staying = len(mix.songs) - len(going) if mix is not None else 0
    if not going or staying < 2:
        result = await turn.run_plan({"steps": [{"id": "now", "op": "mix.current",
                                                "input": {}}]})
        if (refused := _refusal(result)) is not None:
            await turn.write(refused)
        elif mix is None:
            await turn.write(f"{NO_MIX} There is nothing to remove from.")
        elif not going:
            await turn.write(f"No song in your current mix has {_quoted(ask)} in its title or "
                             "artist, so I changed nothing. I match names only right now, not "
                             "genres or moods.")
        else:
            await turn.write(f"Removing {_quoted(ask)} would leave "
                             f"{'no songs' if staying < 1 else 'only one song'} in your mix, "
                             "and a mix needs at least two, so I proposed nothing.")
        return
    steps: list[dict] = [{"id": "out", "op": "mixSongs.pick", "input": {
        "from": "$mix", "ordinals": [song.position for song in going]}}]
    if turn.proposals_on:
        steps.append({"id": "proposal", "op": "proposals.change", "input": {
            "remove": "$out", "summary": f"Removes {_count_words(len(going))} from the mix."}})
    result = await turn.run_plan({"steps": steps})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    out = _items(result, "out")
    if turn.proposals_on:
        made = _step(result, "proposal").get("data") or {}
        first = (f"I've proposed removing {_count_words(len(out))} from your mix, which would "
                 f"leave {_count_words(made.get('songs', 0))}, about {made.get('minutes', 0)} "
                 f"minutes. {NOTHING_SAVED}")
    else:
        first = f"{OFF} {_these(len(out))} I would have removed:"
    await turn.write(f"{first}\n{_lines(out)}")


async def _mix(turn: _Turn) -> None:
    result = await turn.run_plan({"steps": [{"id": "now", "op": "mix.current", "input": {}}]})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    songs = _items(result, "now")
    if not songs:
        await turn.write(f'{NO_MIX} Say "make a 1 hour mix" and I\'ll propose one.')
        return
    notices = _step(result, "now").get("notices") or ()
    minutes = round(sum(song.minutes or 0 for song in songs))
    facts = next((str(notice) for notice in notices
                  if str(notice).startswith("The current mix is")),
                 f"The current mix has {_count_words(len(songs))}, about {minutes} minutes.")
    if turn.ask.about == "length":
        await turn.write(facts)
    elif turn.ask.about == "next":
        await turn.write("I can't see what is playing right now, so I can't say which song is "
                         f"next. {facts} It starts with:\n{_lines(songs, 3, numbered=True)}")
    else:
        await turn.write(f"{facts}\n{_lines(songs, MIX_LINES, numbered=True)}")


async def _have(turn: _Turn) -> None:
    ask = turn.ask
    given, _found = _search_input(turn.data, ask)
    result = await turn.run_plan({"steps": [{"id": "found", "op": "tracks.search",
                                            "input": given}]})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    matched = _items(result, "found")
    lead = "I can't start playback from here. " if ask.about == "play" else ""
    if not matched:
        empty = not turn.data.songs()
        await turn.write(lead + (EMPTY_LIBRARY if empty else
                                 f"No, nothing in your library matches {_quoted(ask)}."))
        return
    have = "You have" if lead else "Yes, you have"
    await turn.write(f"{lead}{have} {_count_words(len(matched))} matching {_quoted(ask)}:\n"
                     f"{_lines(matched)}")


async def _count(turn: _Turn) -> None:
    ask = turn.ask
    given, _found = _search_input(turn.data, ask)
    result = await turn.run_plan({"steps": [
        {"id": "found", "op": "tracks.search", "input": given},
        {"id": "count", "op": "tracks.count", "input": {"from": "$found"}}]})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    counted = _step(result, "count").get("data")
    count = counted if isinstance(counted, int) else len(_items(result, "found"))
    if not ask.names:
        await turn.write(f"You have {_count_words(count)} in your library." if count
                         else EMPTY_LIBRARY)
    elif count:
        await turn.write(f"You have {_count_words(count)} matching {_quoted(ask)}.")
    else:
        await turn.write(f"You have no songs matching {_quoted(ask)}.")


async def _artists(turn: _Turn) -> None:
    result = await turn.run_plan({"steps": [
        {"id": "found", "op": "tracks.search", "input": {}},
        {"id": "artists", "op": "tracks.countBy", "input": {"from": "$found",
                                                             "field": "artist"}}]})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    groups = [(_part(group, "key"), _part(group, "count"))
              for group in (_step(result, "artists").get("data") or [])]
    groups = [(key, count) for key, count in groups if key and isinstance(count, int)]
    if not groups:
        await turn.write(EMPTY_LIBRARY)
        return
    lines = "\n".join(f"- {policy.clean_text(str(key), 80)}: {_count_words(count)}"
                      for key, count in groups[:SHOWN_LINES])
    await turn.write(f"The artists you have the most songs by:\n{lines}")


def _part(group: Any, name: str) -> Any:
    return group.get(name) if isinstance(group, dict) else getattr(group, name, None)


async def _mixes(turn: _Turn) -> None:
    result = await turn.run_plan({"steps": [{"id": "mixes", "op": "mixes.list", "input": {}}]})
    if (refused := _refusal(result)) is not None:
        await turn.write(refused)
        return
    mixes = _items(result, "mixes")
    if not mixes:
        await turn.write('You have no saved mixes yet. Say "make a 1 hour mix" and I\'ll '
                         "propose one.")
        return
    lines = []
    for mix in mixes[:MIX_LINES]:
        facts = ([_count_words(mix.songs)] if mix.songs is not None else []) + \
            (["current"] if mix.current else [])
        lines.append(f"- {mix.name}" + (f" ({', '.join(facts)})" if facts else ""))
    if len(mixes) > MIX_LINES:
        lines.append(f"and {len(mixes) - MIX_LINES} more.")
    noun = "saved mix" if len(mixes) == 1 else "saved mixes"
    await turn.write(f"You have {len(mixes)} {noun}:\n" + "\n".join(lines))


async def _long(turn: _Turn) -> None:
    ask = turn.ask
    size = (_length_words(ask.minutes).replace("minutes", "minute").replace("hours", "hour")
            if ask.minutes else f"{ask.songs} song" if ask.songs else "1 hour")
    caught = (f" I did catch a length of about {_length_words(ask.minutes)}."
              if ask.minutes else "")
    await turn.write("That is more than I can read right now: I can only follow short, simple "
                     f'requests.{caught} Try "make a {size} mix", or name the artists: "make a '
                     f'{size} mix with Burna Boy and Wizkid".')


async def _help(turn: _Turn) -> None:
    ask = turn.ask
    if ask.about == "search" and ask.names:
        # the same plan step "do I have" uses; a match is said first, nothing found says nothing
        given, _found = _search_input(turn.data, ask)
        result = await turn.run_plan({"steps": [{"id": "found", "op": "tracks.search",
                                                "input": given}]})
        matched = [] if _refusal(result) is not None else _items(result, "found")
        if matched:
            await turn.write(f"You have {_count_words(len(matched))} matching {_quoted(ask)}:\n"
                             f"{_lines(matched)}\n\n{HELP}")
            return
    feel = ask.about == "feel"
    await turn.write((CANNOT_FEEL + " " if feel else "") + HELP)


HANDLERS = {"make": _make, "add": _add, "remove": _remove, "mix": _mix, "have": _have,
            "count": _count, "artists": _artists, "mixes": _mixes, "long": _long, "help": _help}


async def respond(*, text: str, data: Any, run_plan: RunPlan, write: Write, why: str,
                  proposals_on: bool) -> None:
    """Answer one message with no model.

    `why` is the caller's honest sentence for why the simpler Lucy is answering; it is written
    once, first. `data` is the turn's `cloud_port.CloudData`. `run_plan(plan)` runs a WeftAI
    plan on the Cloud bundle and returns `{"ok", "text", "steps"}`; `write(text)` adds to the
    reply. With `proposals_on` false no plan holds a propose step.

    Nothing of its own is raised: a refusal or a failed read becomes a plain sentence. Only
    what `write` or `run_plan` themselves raise (the host's stop or timeout) passes through,
    unchanged."""

    async def host_write(words: str) -> None:
        try:
            await write(words)
        except Exception as problem:  # noqa: BLE001 - wrapped, re-raised unchanged below
            raise _FromHost(problem) from None

    async def host_run(plan: dict) -> dict:
        try:
            return await run_plan(plan)
        except Exception as problem:  # noqa: BLE001 - wrapped, re-raised unchanged below
            raise _FromHost(problem) from None

    try:
        said = " ".join((why or "").split())
        if said:
            await host_write(said + "\n\n")
        ask = read(text)
        await HANDLERS[ask.kind](_Turn(ask, data, host_run, host_write, bool(proposals_on)))
    except _FromHost as host:
        raise host.cause from None
    except Exception as problem:  # noqa: BLE001 - logged, and the person gets a sentence
        # the person's words never reach a log: only what kind of fault it was
        log.warning("Cloud Lucy's built-in planner could not answer: %s",
                    type(problem).__name__)
        await write(PROBLEM)


__all__ = ["Ask", "HELP", "KINDS", "asked_minutes", "asked_songs", "choose", "read",
           "respond", "spread"]
