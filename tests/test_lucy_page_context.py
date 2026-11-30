"""What the page says the person is looking at, on both turn routes (ADR-0490 phase 4).

The page sends its context with every turn (`web/src/lucy/pageStarters.ts`). It is typed on the
way in, a key the server does not know is ignored, and on Cloud the proposal revision it names
reaches the turn only when it is the conversation's own.
"""

from __future__ import annotations

import uuid

import lucy_cloud_paths
import pytest
from cloud_party import ALICE, BOB, auth
from lucy_helpers import current, new_conversation, say
from pydantic import ValidationError

from selecta.lucy import agent, cloud_agent, conversations
from selecta.lucy.cloud_proposals import add_revision
from selecta.lucy.page_context import MAX_SELECTED, PageContext, expected_of
from selecta.persistence import transaction

pytest_plugins = ("cloud_party",)
BASE = "/api/lucy-cloud"
WEB = {"surface": "harmonic", "label": "Harmonic: Ye + Essence", "selected_song_ids": [3, 4, 3],
       "playing_song_id": 3, "playing_index": 0, "selected_seam_index": 2, "room_id": "r",
       "scope_kind": "current", "mix_id": "m1", "a_key_from_a_newer_page": True}
"""What `serializePageContext` sends, and one key this build has never heard of."""


# The typed shape --------------------------------------------------------------------------


def test_the_page_context_is_typed_and_a_key_it_does_not_know_is_ignored():
    page = PageContext.model_validate(WEB)
    assert page.known_surface == "harmonic" and page.label == "Harmonic: Ye + Essence"
    assert page.selected() == [3, 4]  # each song once, in the page's order
    assert page.mix_id == "m1" and page.selected_seam_index == 2
    assert not hasattr(page, "a_key_from_a_newer_page")
    assert PageContext(surface="somewhere-new").known_surface is None


@pytest.mark.parametrize("wrong", [
    {"selected_song_ids": list(range(1, MAX_SELECTED + 2))},
    {"selected_song_ids": [0]},
    {"label": "x" * 161},
    {"scope_kind": "everything"},
    {"playing_index": -1},
])
def test_a_page_context_out_of_shape_is_refused(wrong):
    with pytest.raises(ValidationError):
        PageContext.model_validate({"surface": "listen", **wrong})


def test_the_bodys_own_revision_wins_over_the_pages():
    page = PageContext(expected_revision="from-page")
    assert expected_of("from-body", page) == "from-body"
    assert expected_of(None, page) == "from-page"
    assert expected_of(None, None) is None


# Cloud --------------------------------------------------------------------------------------


@pytest.fixture
def cloud_lucy(party, monkeypatch):
    """Cloud Lucy on the plan path, with the runner holding each job instead of running it."""
    lucy_cloud_paths.use(path=lucy_cloud_paths.PLANS)
    started: list = []
    monkeypatch.setattr(cloud_agent.RUNNER, "start", started.append)
    party.extra["started"] = started
    yield party
    from selecta import flags

    flags.use(None)


def _send(party, token: str, conversation: str, **body):
    return party.client.post(
        f"{BASE}/conversations/{conversation}/turns", headers=auth(token),
        json={"client_id": uuid.uuid4().hex, "text": "Bridge these two", **body})


def _conversation(party, token: str) -> str:
    made = party.client.post(f"{BASE}/conversations", headers=auth(token), json={})
    assert made.status_code == 200, made.text
    return made.json()["id"]


def test_cloud_takes_the_page_context_the_web_sends(cloud_lucy):
    conversation = _conversation(cloud_lucy, ALICE)
    sent = _send(cloud_lucy, ALICE, conversation, expected_revision=None, page_context=WEB)
    assert sent.status_code == 200, sent.text  # it used to be refused as an unknown key
    [job] = cloud_lucy.extra["started"]
    assert job.page == PageContext.model_validate(WEB)
    assert job.expected_revision is None and job.selection is None


def _with_revision(party, token: str) -> tuple[str, str]:
    """A new conversation of this person's, with one proposal revision in it."""
    conversation = _conversation(party, token)
    with transaction(party.engine, party.workspaces[token]) as conn:
        made = add_revision(conn, party.workspaces[token], conversation, None, mix_id=None,
                            base_revision=None, name="Mine", song_ids=[1, 2], summary="")
    return conversation, made["id"]


def test_cloud_passes_on_the_conversations_own_revision_and_selection(cloud_lucy):
    picked = {"occurrence": "0:1"}
    first, own = _with_revision(cloud_lucy, ALICE)
    assert _send(cloud_lucy, ALICE, first, expected_revision=own,
                 selection=picked).status_code == 200
    # the page's own word for the revision counts when the body names none
    second, second_own = _with_revision(cloud_lucy, ALICE)
    assert _send(cloud_lucy, ALICE, second, expected_revision=None, selection=picked,
                 page_context={"surface": "edit", "expected_revision": second_own}
                 ).status_code == 200
    kept, from_page = cloud_lucy.extra["started"]
    assert (kept.expected_revision, kept.selection) == (own, picked)
    assert (from_page.expected_revision, from_page.selection) == (second_own, picked)


def test_cloud_drops_another_persons_or_conversations_revision(cloud_lucy):
    picked = {"occurrence": "0:1"}
    _alices, alices = _with_revision(cloud_lucy, ALICE)
    first, bobs = _with_revision(cloud_lucy, BOB)
    second, _second = _with_revision(cloud_lucy, BOB)
    assert _send(cloud_lucy, BOB, first, expected_revision=alices,
                 selection=picked).status_code == 200
    assert _send(cloud_lucy, BOB, second, expected_revision=None, selection=picked,
                 page_context={"surface": "edit", "expected_revision": bobs}
                 ).status_code == 200
    started = cloud_lucy.extra["started"]
    assert [(job.expected_revision, job.selection) for job in started] == [(None, None)] * 2


def test_cloud_refuses_a_page_context_out_of_shape(cloud_lucy):
    conversation = _conversation(cloud_lucy, ALICE)
    sent = _send(cloud_lucy, ALICE, conversation,
                 page_context={"surface": "library", "selected_song_ids": ["a"]})
    assert sent.status_code == 422
    assert cloud_lucy.extra["started"] == []


# Local --------------------------------------------------------------------------------------


def test_local_takes_the_page_context_and_its_revision(lucy):
    conversation = new_conversation(lucy)
    revision = current(say(lucy, conversation, "make me 5 songs"))["id"]
    sent = lucy.post(f"/api/lucy/conversations/{conversation}/turns", json={
        "client_id": uuid.uuid4().hex, "text": "swap song 2", "expected_revision": None,
        "page_context": {"surface": "edit", "label": "Studio", "selected_seam_index": 1,
                         "expected_revision": revision, "something_newer": 1}})
    assert sent.status_code == 200, sent.text
    agent.RUNNER.wait(60)
    conn = lucy.app_ctx.connect()
    assert conversations.turn_by_id(conn, sent.json()["turn"]["id"])["expected_revision"] \
        == revision
