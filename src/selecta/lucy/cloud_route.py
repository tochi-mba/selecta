"""How a Cloud Lucy turn is routed when it is admitted (ADR-0490 phase 4).

`core.routing` asks two questions of every turn; this is Cloud's side of them:

- the words are classed by Cloud's own rules (`cloud_words.request_class`, the same rules that
  already decide which allowance a turn counts against), each with how sure the rule is;
- the page slices are Cloud's, offered only while `lucy.dj_tools` is on for the account: the
  Rooms page's alone (`cloud_ops.SLICES`), or with `lucy.page_jobs` on, every page that has
  jobs of its own (`cloud_jobs.JOB_SLICES`);
- the class decides the model only in a build with `lucy.hybrid_routing` on, whose starting map
  routes by class (`registry.HYBRID_ROUTING`). Off, the request class is exactly what it always
  was, and every class of a plan is answered by that plan's one model.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.engine import Connection

from selecta.ai import registry
from selecta.ai.registry import RequestClass
from selecta.lucy import cloud_jobs, cloud_seeds
from selecta.lucy.cloud_words import request_class
from selecta.lucy.core import routing
from selecta.lucy.page_context import PageContext

SURE: dict[RequestClass, float] = {
    RequestClass.DEEP_PLAN: 0.9,  # a length of two hours or more, or a whole event, was named
    RequestClass.PLANNING: 0.85,  # a whole new mix was asked for
    RequestClass.QUICK: 0.8,  # a short question that asks for no new mix
    RequestClass.EVERYDAY: 0.7,
}
"""How sure each of Cloud's rules is. Every one clears `routing.TURN_GATE` today, so the class
is the one `request_class` gives; a decider that is less sure falls back to an everyday turn."""


def classify(text: str) -> tuple[str, float]:
    """A message's turn class by Cloud's own rules, and how sure that rule is."""
    found = request_class(text)
    return routing.FROM_REQUEST_CLASS[found], SURE[found]


DECIDER = routing.RuleDecider(classify)
"""Cloud's decider: rules only, no model and no state, so one serves every turn."""


def route(conn: Connection, workspace_id: str, rules: Any, text: str,
          page: PageContext | None = None) -> tuple[routing.Route, RequestClass]:
    """This turn's route, and the request class it is admitted as."""
    from selecta.lucy import cloud_weft

    slices: Any = {}
    if cloud_weft.flag_on(conn, workspace_id, rules, cloud_seeds.FLAG):
        slices = cloud_jobs.slices(cloud_jobs.jobs_on(conn, workspace_id, rules))
    found = routing.route(
        routing.Signals(text=text, surface=page.known_surface if page is not None else None),
        slices=slices, decider=DECIDER)
    if not registry.hybrid_routing_on() or found.request_class is None:
        return found, request_class(text)
    return found, found.request_class


__all__ = ["DECIDER", "SURE", "classify", "route"]
