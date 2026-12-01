"""Why a room said no, in words a guest or host can read. Codes are stable for the API; messages
never mention the host's name or email."""

from __future__ import annotations

from enum import StrEnum


class Refusal(StrEnum):
    NOT_PREMIUM = "not_premium"
    ALREADY_OPEN = "already_open"
    NO_SONGS = "no_songs"
    INVALID_CODE = "invalid_code"
    NO_SUCH_ROOM = "no_such_room"
    ROOM_ENDED = "room_ended"
    ROOM_LOCKED = "room_locked"
    ROOM_FULL = "room_full"
    BANNED = "banned"
    NOT_A_GUEST = "not_a_guest"
    AWAITING_APPROVAL = "awaiting_approval"
    REQUESTS_OFF = "requests_off"
    NOT_REQUESTABLE = "not_requestable"
    COOLDOWN = "cooldown"
    GUEST_PENDING_LIMIT = "guest_pending_limit"
    GUEST_HOURLY_LIMIT = "guest_hourly_limit"
    ROOM_BUSY = "room_busy"
    VOTES_OFF = "votes_off"
    NO_SUCH_REQUEST = "no_such_request"
    NO_SUCH_GUEST = "no_such_guest"
    NOT_ALLOWED = "not_allowed"
    INVALID_NICKNAME = "invalid_nickname"
    INVALID_NAME = "invalid_name"
    NO_SUCH_PAIRING = "no_such_pairing"
    # What a room does together (ADR-0488).
    FEATURE_OFF = "feature_off"
    SONG_CHANGED = "song_changed"
    NO_ROUND = "no_round"
    ROUND_OPEN = "round_open"
    TOO_FEW_SONGS = "too_few_songs"
    JOINED_LATE = "joined_late"
    NOT_AN_OPTION = "not_an_option"
    NO_SUCH_LINE = "no_such_line"
    NO_SPEAKER = "no_speaker"
    # The first room is on us (`rooms.first_free`).
    FREE_ROOM_USED = "free_room_used"
    VERIFY_EMAIL = "verified_email_required"
    # Plan catalogue v3: a plan with a monthly number of rooms has opened them all this month.
    MONTHLY_ROOMS_USED = "monthly_rooms_used"


MESSAGES = {
    Refusal.NOT_PREMIUM: "Rooms are part of Premium.",
    Refusal.ALREADY_OPEN: "You already have a room open. End it to open another.",
    Refusal.NO_SONGS: (
        "There are no mix-ready songs for guests to request yet. "
        "Once some songs are analysed, you can open a room."
    ),
    Refusal.INVALID_CODE: "That isn't a valid code. Check it and try again.",
    Refusal.NO_SUCH_ROOM: "There's no room with that code.",
    Refusal.ROOM_ENDED: "This room has ended.",
    Refusal.ROOM_LOCKED: "This room isn't taking new guests.",
    Refusal.ROOM_FULL: "This room is full.",
    Refusal.BANNED: "You can't join this room.",
    Refusal.NOT_A_GUEST: "You're not in this room. Scan the code to join.",
    Refusal.AWAITING_APPROVAL: "The host hasn't let you in yet.",
    Refusal.REQUESTS_OFF: "Requests are off in this room.",
    Refusal.NOT_REQUESTABLE: "That song can't be requested here.",
    # `requesting` says these with the room's own numbers and the wait; these are the fallbacks.
    Refusal.COOLDOWN: "That song played recently. It can be asked for again a little later.",
    Refusal.GUEST_PENDING_LIMIT: (
        "You have as many songs waiting as this room allows at once. "
        "You can ask again when the host adds one to the mix."
    ),
    Refusal.GUEST_HOURLY_LIMIT: (
        "You've asked for as many songs this hour as this room allows. Try again later."
    ),
    Refusal.ROOM_BUSY: (
        "This room has as many requests waiting as it holds. "
        "You can ask again when the host has added some to the mix."
    ),
    Refusal.VOTES_OFF: "Votes are off in this room.",
    Refusal.NO_SUCH_REQUEST: "That request isn't here any more.",
    Refusal.NO_SUCH_GUEST: "That guest isn't in this room.",
    Refusal.NOT_ALLOWED: "That can't be done to this request now.",
    Refusal.INVALID_NICKNAME: "Pick one of the nicknames offered.",
    Refusal.INVALID_NAME: "Give the room a name of up to 40 characters.",
    Refusal.NO_SUCH_PAIRING: "That display code isn't showing anywhere. Check the screen.",
    Refusal.FEATURE_OFF: "That isn't on in this room.",
    Refusal.SONG_CHANGED: "That song has finished.",
    Refusal.NO_ROUND: "That vote has closed.",
    Refusal.ROUND_OPEN: "The room is already voting.",
    Refusal.TOO_FEW_SONGS: "There aren't enough songs to vote on right now.",
    Refusal.JOINED_LATE: "This vote opened before you joined. You can vote in the next one.",
    Refusal.NOT_AN_OPTION: "That song isn't in this vote.",
    Refusal.NO_SUCH_LINE: "Pick one of the dedications offered.",
    Refusal.NO_SPEAKER: "No device is playing the music right now, so the room can't vote.",
    Refusal.FREE_ROOM_USED: "You've hosted your free room. Rooms are part of Premium.",
    Refusal.VERIFY_EMAIL: "Verify your email address first, then open your free room.",
    Refusal.MONTHLY_ROOMS_USED: (
        "You've opened this month's rooms on your plan. They come back on the 1st."
    ),
}


class RoomError(Exception):
    def __init__(
        self, refusal: Refusal, message: str | None = None, *, retry_after_s: float | None = None
    ) -> None:
        self.refusal = refusal
        self.code = refusal.value
        self.message = message or MESSAGES[refusal]
        self.retry_after_s = retry_after_s
        super().__init__(self.message)
