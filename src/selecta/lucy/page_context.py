"""What the page says the person is looking at when they send Lucy a message (ADR-0490 phase 4).

Every Lucy entry point (the header pill, the spotlight, the drawer, an inline hook) sends the
page's context with a turn (`web/src/lucy/pageStarters.ts`, `serializePageContext`). This is its
typed shape on the way in, shared by the local and the Cloud turn routes.

It is the page's word, never proof. Every id in it is checked against the account before
anything is seeded from it (`cloud_seeds`); one that is not the account's is dropped, never
refused, so a stale page can always still send. Keys this build does not know are ignored
rather than refused, so a newer page never breaks an older server's turns.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

SURFACES = ("listen", "edit", "library", "rooms", "mixes", "harmonic", "workspace", "devices",
            "uploads", "account", "lucy")
"""The page surfaces a context can name (`LucySurface` in `web/src/lucy/pageStarters.ts`)."""
MAX_SELECTED = 200
"""Songs a page may say are selected: as many as a mix can hold (`mix_contract.MAX_SONGS`)."""
LABEL_CHARS = 160

SongId = Annotated[int, Field(ge=1, le=2**53)]
Index = Annotated[int, Field(ge=0, le=100_000)]


class PageContext(BaseModel):
    """The page's context for one turn. Every field may be missing."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    surface: str | None = Field(default=None, max_length=24)
    """Which page: one of `SURFACES`; anything else reads as no page (`known_surface`)."""
    label: str | None = Field(default=None, max_length=LABEL_CHARS)
    """The context chip's words ("Harmonic: A + B"). Shown to the person, never to a model."""
    scope_kind: Literal["current", "draft"] | None = None
    draft_id: int | None = Field(default=None, ge=0, le=2**53)
    mix_id: str | None = Field(default=None, max_length=64)
    """The mix the page shows, when it shows one."""
    playing_song_id: SongId | None = None
    playing_index: Index | None = None
    """The playing song's place in the mix the page plays, counted from 0."""
    selected_song_ids: list[SongId] = Field(default_factory=list, max_length=MAX_SELECTED)
    selected_seam_index: Index | None = None
    """The transition the page points at, counted from 1: transition N joins the mix's songs
    N and N + 1, as the page's "transition #N" says."""
    room_id: str | None = Field(default=None, max_length=64)
    expected_revision: str | None = Field(default=None, max_length=64)
    """The proposal revision on screen; the turn body's own `expected_revision` wins."""

    @property
    def known_surface(self) -> str | None:
        return self.surface if self.surface in SURFACES else None

    def selected(self) -> list[int]:
        """The selected song ids, each once, in the order the page gave them."""
        return list(dict.fromkeys(self.selected_song_ids))


def expected_of(given: str | None, page: PageContext | None) -> str | None:
    """The proposal revision the person was looking at: the body's own, else the page's."""
    if given:
        return given
    return page.expected_revision if page is not None else None


__all__ = ["LABEL_CHARS", "MAX_SELECTED", "SURFACES", "PageContext", "expected_of"]
