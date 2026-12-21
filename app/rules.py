"""Status rules (APP_SPEC 6): steps, stages, the Kanban column and owners. Pure functions, unit-tested."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

NIE_ROZPOCZETY = "nie_rozpoczety"
W_TOKU = "w_toku"
ZAKONCZONY = "zakonczony"
POMINIETY = "pominiety"
DONE = frozenset({ZAKONCZONY, POMINIETY})

STATUS_LABEL = {
    NIE_ROZPOCZETY: "Nie rozpoczęty",
    W_TOKU: "W toku",
    ZAKONCZONY: "Zakończony",
    POMINIETY: "Pominięty",
}

COL_NIE_ROZPOCZETE = "Nie rozpoczęte"
COL_W_TOKU = "W toku"
COL_ZABLOKOWANE = "Zablokowane"
COL_ZAKONCZONE = "Zakończone"
COLUMNS = (COL_NIE_ROZPOCZETE, COL_W_TOKU, COL_ZABLOKOWANE, COL_ZAKONCZONE)
# CSS status class for each column (APP_SPEC 4 palette).
COLUMN_STATUS = {
    COL_NIE_ROZPOCZETE: NIE_ROZPOCZETY,
    COL_W_TOKU: W_TOKU,
    COL_ZABLOKOWANE: "zablokowany",
    COL_ZAKONCZONE: ZAKONCZONY,
}


@dataclass(frozen=True)
class Step:
    id: int
    kolejnosc: int
    status: str
    etap_nr: int = 1
    tor: str | None = None
    wlasciciel_id: int | None = None
    termin: date | None = None
    opcjonalny: bool = False


@dataclass(frozen=True)
class Column:
    name: str
    note: str | None = None   # "brak ruchu 6 dni" or the block reason


def is_done(step: Step) -> bool:
    return step.status in DONE


def started(steps: Iterable[Step]) -> bool:
    return any(s.status != NIE_ROZPOCZETY for s in steps)


def progress(steps: Sequence[Step]) -> tuple[int, int]:
    """(done or skipped, total), e.g. 7/23 on a card."""
    return sum(1 for s in steps if is_done(s)), len(steps)


def stage_status(steps: Sequence[Step]) -> str:
    """APP_SPEC 6.2: done when every step is done or skipped; not started when none started."""
    if steps and all(is_done(s) for s in steps):
        return ZAKONCZONY
    if not started(steps):
        return NIE_ROZPOCZETY
    return W_TOKU


def overdue(step: Step, today: date) -> bool:
    return step.termin is not None and step.termin < today and not is_done(step)


def stage_overdue(steps: Iterable[Step], today: date) -> bool:
    """APP_SPEC 6.2: the stage shows amber when any of its steps is past its due date."""
    return any(overdue(s, today) for s in steps)


def days_word(n: int) -> str:
    return "dzień" if n == 1 else "dni"


def kanban_column(
    steps: Sequence[Step],
    *,
    blocked: bool,
    block_reason: str | None,
    last_event: datetime | None,
    today: date,
    inactivity_days: int,
) -> Column:
    """APP_SPEC 6.3, checked in this order: Zakończone, Zablokowane, Nie rozpoczęte, W toku."""
    if steps and all(is_done(s) for s in steps):
        return Column(COL_ZAKONCZONE)
    if blocked:
        return Column(COL_ZABLOKOWANE, block_reason)
    if started(steps) and last_event is not None:
        idle = (today - last_event.date()).days
        if idle > inactivity_days:
            return Column(COL_ZABLOKOWANE, f"brak ruchu {idle} {days_word(idle)}")
    if not started(steps):
        return Column(COL_NIE_ROZPOCZETE)
    return Column(COL_W_TOKU)


def actionable(step: Step, steps: Sequence[Step]) -> bool:
    """APP_SPEC 5.1: in progress, or not started with the previous step on its track done.

    Steps without a track form the main line. Tracks run in parallel; the order is a suggestion.
    """
    if step.status == W_TOKU:
        return True
    if step.status != NIE_ROZPOCZETY:
        return False
    before = [s for s in steps if s.tor == step.tor and s.kolejnosc < step.kolejnosc]
    return not before or is_done(max(before, key=lambda s: s.kolejnosc))


def steps_with_owner(steps: Iterable[Step], owner_id: int) -> list[Step]:
    """APP_SPEC 6.4: the steps that change with Tak when the project's owner changes."""
    return [s for s in steps if s.wlasciciel_id == owner_id]


def can_finish(step: Step) -> bool:
    return step.status != ZAKONCZONY


def can_skip(step: Step) -> bool:
    """APP_SPEC 6.1/13.9: only optional steps can be skipped (a reason is required by the caller)."""
    return step.opcjonalny and not is_done(step)


def can_undo(step: Step) -> bool:
    return is_done(step)


def can_delete(step: Step) -> bool:
    """APP_SPEC 5.3/13.10: only a step that has not started can be deleted."""
    return step.status == NIE_ROZPOCZETY
