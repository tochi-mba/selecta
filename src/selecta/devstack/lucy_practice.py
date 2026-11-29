"""Practice Lucy for the local Cloud stack: no AI is called (ADR-0476).

With `SELECTA_DEV_LUCY_PRACTICE=1` the development API answers every Lucy turn with this
scripted stand-in instead of a model, so the conversation, several devices on it, Stop and
Save can be walked in a browser without a key or any spend. It answers slowly on purpose (a
word every quarter second), so a second device has time to send, stop or join. When the
message mentions a mix and the account's catalogue has songs, it proposes a new mix of the
first few. Development only: `application()` refuses to start outside development.

It proposes on whichever path the turn was admitted on (ADR-0490): given the one plan tool, it
writes a plan (search the library, pick the first few, propose); given the older plain tools,
it calls `propose_new_mix`. With proposals switched off in Lucy's settings neither is offered,
and it only answers.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy.engine import Engine

from selecta.local_media import versions
from selecta.local_media.schema import local_songs
from selecta.lucy.providers import ToolCall, TurnResult
from selecta.persistence import transaction

ENV = "SELECTA_DEV_LUCY_PRACTICE"
WORD_SECONDS = 0.25
NO_KEY = "practice-lucy-calls-no-ai"
"""Stands in for a deployment key so the gateway admits practice turns; never sent anywhere."""
PLAN_TOOL = "selecta"
"""The one tool of the plan path (`cloud_weft.TOOL_NAME`)."""
PLAIN_TOOL = "propose_new_mix"
PRACTICE_SONGS = 4


class PracticeLucy:
    name = "scripted"
    model = "practice"

    def __init__(self, engine: Engine, workspace_id: str) -> None:
        self.engine, self.workspace_id = engine, workspace_id
        self.proposed = False

    def tool(self, name: str, description: str, schema: dict) -> dict:
        # the description says which operations the plan tool holds for this person
        return {"name": name, "description": description}

    def user(self, text: str) -> dict:
        return {"role": "user", "content": text}

    def results(self, turn: TurnResult, outputs: list) -> list[dict]:
        return [{"role": "assistant", "content": turn.text},
                {"role": "user", "content": "tool results"}]

    def _songs(self) -> list[int]:
        """The first few songs of the catalogue, one line per song as Lucy's own reads list
        them (never a song's extra copies)."""
        with transaction(self.engine, self.workspace_id) as conn:
            return [int(i) for i in conn.execute(
                versions.listed_songs(self.workspace_id, local_songs.c.id)
                .order_by(local_songs.c.id).limit(PRACTICE_SONGS)
            ).scalars()]

    def _proposal(self, tools: list[dict], songs: list[int]) -> ToolCall | None:
        """The call that proposes a practice mix with the tools this turn was given, or None
        when it was given none that can propose."""
        offered = {tool["name"]: tool.get("description") or "" for tool in tools}
        if PLAIN_TOOL in offered:
            return ToolCall("practice-1", PLAIN_TOOL, {
                "name": "Practice mix", "song_ids": songs, "summary": "A practice proposal."})
        if "proposals.new" in offered.get(PLAN_TOOL, ""):
            return ToolCall("practice-1", PLAN_TOOL, {"steps": [
                {"id": "library", "op": "tracks.search", "input": {}},
                {"id": "first", "op": "tracks.pick",
                 "input": {"from": "$library", "ordinals": list(range(1, len(songs) + 1))}},
                {"id": "practice", "op": "proposals.new",
                 "input": {"from": "$first", "name": "Practice mix",
                           "summary": "A practice proposal."}},
            ]})
        return None

    async def turn(self, system: list[str], messages: list[dict], tools: list[dict],
                   on_text: Any) -> TurnResult:
        asked = str(messages[-1].get("content") or "") if messages else ""
        songs = self._songs()
        if "mix" in asked.lower() and not self.proposed and len(songs) >= 2:
            call = self._proposal(tools, songs)
            if call is not None:
                self.proposed = True
                return TurnResult(calls=[call])
        reply = ("I proposed a practice mix; it is in the Your mix pane, and nothing is saved "
                 "until you press Save." if self.proposed else
                 "This is practice Lucy on the local stack: no AI is called. I answer slowly "
                 "so you can try Stop and a second device while I type.")
        for word in reply.split(" "):
            await on_text(word + " ")
            await asyncio.sleep(WORD_SECONDS)
        return TurnResult(text=reply)


def factory(engine: Engine):
    return lambda settings, plan: PracticeLucy(engine, plan.workspace_id)


__all__ = ["ENV", "PracticeLucy", "factory"]
