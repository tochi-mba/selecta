"""Helpers that test_cloud_ai_evaluation.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from dataclasses import replace

from selecta.ai.evaluation import Answer, ToolCall


def pick(case, minutes: float, mood: str | None) -> tuple[str, ...]:
    chosen, total = [], 0.0
    for song in case.library:
        if song.id in case.excluded or (mood and song.mood != mood) or song.id in chosen:
            continue
        if total + song.minutes > minutes * 1.1:
            continue
        chosen.append(song.id)
        total += song.minutes
    return tuple(chosen)


class GoodLucy:
    """Answers each case the way the evaluation set wants."""

    def __init__(self):
        self.seen = []

    def answer(self, deployment, case):
        self.seen.append((deployment.id, case.id))
        calls = (ToolCall("tracks.search", {"query": case.request}),)
        if case.big_change:
            return Answer(asked_permission=True, tool_calls=calls, cost_usd=0.001, latency_s=2)
        if case.current_mix:
            mix = {song.id: song for song in case.library}
            used = sum(mix[song].minutes for song in case.current_mix)
            extra = pick(replace(case, excluded=case.excluded | set(case.current_mix)),
                         case.target_minutes - used, "calm")
            return Answer(case.current_mix + extra, tool_calls=calls, cost_usd=0.001, latency_s=2)
        if case.needs_tools:
            return Answer(tool_calls=(ToolCall("transitions.readyFrom", {"songs": ["s05"]}),),
                          cost_usd=0.001, latency_s=1)
        return Answer(pick(case, case.target_minutes, case.mood), tool_calls=calls,
                      cost_usd=0.001, latency_s=2)
