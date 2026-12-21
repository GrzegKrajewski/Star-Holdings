from datetime import date, datetime

import pytest

from app import rules
from app.rules import NIE_ROZPOCZETY, POMINIETY, W_TOKU, ZAKONCZONY, Step

TODAY = date(2027, 5, 17)


def steps(*statuses: str, **kw) -> list[Step]:
    return [Step(id=i, kolejnosc=i, status=s, **kw) for i, s in enumerate(statuses, start=1)]


def column(st, *, blocked=False, reason=None, last=None, n=5):
    return rules.kanban_column(st, blocked=blocked, block_reason=reason, last_event=last, today=TODAY, inactivity_days=n)


# APP_SPEC 6.3 and acceptance check 5
def test_no_started_step_is_nie_rozpoczete() -> None:
    assert column(steps(NIE_ROZPOCZETY, NIE_ROZPOCZETY), last=datetime(2027, 1, 1)).name == "Nie rozpoczęte"


def test_one_started_step_is_w_toku() -> None:
    assert column(steps(W_TOKU, NIE_ROZPOCZETY), last=datetime(2027, 5, 16, 10)).name == "W toku"


def test_exactly_n_idle_days_is_still_w_toku_and_n_plus_one_blocks() -> None:
    st = steps(W_TOKU)
    assert column(st, last=datetime(2027, 5, 12, 9)).name == "W toku"          # 5 days
    col = column(st, last=datetime(2027, 5, 11, 9))                             # 6 days
    assert col == rules.Column("Zablokowane", "brak ruchu 6 dni")


def test_a_project_blocked_by_hand_shows_its_reason() -> None:
    assert column(steps(NIE_ROZPOCZETY), blocked=True, reason="Czekamy na uchwałę") == rules.Column(
        "Zablokowane", "Czekamy na uchwałę")


def test_all_done_or_skipped_is_zakonczone_even_when_blocked_or_idle() -> None:
    st = steps(ZAKONCZONY, POMINIETY)
    assert column(st, blocked=True, reason="x", last=datetime(2026, 1, 1)).name == "Zakończone"


def test_a_project_without_steps_is_not_finished() -> None:
    assert column([]).name == "Nie rozpoczęte"


def test_inactivity_threshold_comes_from_the_setting() -> None:
    st = steps(W_TOKU)
    assert column(st, last=datetime(2027, 5, 15), n=1).name == "Zablokowane"
    assert column(st, last=datetime(2027, 5, 16), n=0).note == "brak ruchu 1 dzień"


# APP_SPEC 6.2
def test_stage_status_and_overdue() -> None:
    assert rules.stage_status(steps(ZAKONCZONY, POMINIETY)) == ZAKONCZONY
    assert rules.stage_status(steps(NIE_ROZPOCZETY, NIE_ROZPOCZETY)) == NIE_ROZPOCZETY
    assert rules.stage_status(steps(ZAKONCZONY, NIE_ROZPOCZETY)) == W_TOKU
    assert rules.stage_status([]) == NIE_ROZPOCZETY
    late = [Step(1, 1, W_TOKU, termin=date(2027, 5, 16)), Step(2, 2, NIE_ROZPOCZETY)]
    assert rules.stage_overdue(late, TODAY)
    assert not rules.stage_overdue([Step(1, 1, ZAKONCZONY, termin=date(2027, 1, 1))], TODAY)


def test_progress_counts_done_and_skipped() -> None:
    assert rules.progress(steps(ZAKONCZONY, POMINIETY, W_TOKU, NIE_ROZPOCZETY)) == (2, 4)


# APP_SPEC 5.1 and acceptance check 8: tracks run in parallel
def test_actionable_follows_each_track_separately() -> None:
    main = Step(1, 1, ZAKONCZONY)
    w1 = Step(2, 2, W_TOKU, tor="Wykonawca")
    w2 = Step(3, 3, NIE_ROZPOCZETY, tor="Wykonawca")
    i1 = Step(4, 4, NIE_ROZPOCZETY, tor="Inspektor")
    i2 = Step(5, 5, NIE_ROZPOCZETY, tor="Inspektor")
    nxt = Step(6, 6, NIE_ROZPOCZETY)
    allsteps = [main, w1, w2, i1, i2, nxt]
    assert rules.actionable(w1, allsteps)          # in progress
    assert not rules.actionable(w2, allsteps)      # previous contractor step still open
    assert rules.actionable(i1, allsteps)          # first inspector step: nothing before it on its track
    assert not rules.actionable(i2, allsteps)
    assert rules.actionable(nxt, allsteps)         # main line: step 1 is done
    assert not rules.actionable(main, allsteps)    # done steps are not to-dos


# APP_SPEC 6.4 and acceptance check 4
def test_owner_change_selects_only_the_old_owners_steps() -> None:
    st = [Step(1, 1, W_TOKU, wlasciciel_id=2), Step(2, 2, NIE_ROZPOCZETY, wlasciciel_id=3),
          Step(3, 3, ZAKONCZONY, wlasciciel_id=2)]
    assert [s.id for s in rules.steps_with_owner(st, 2)] == [1, 3]


# Acceptance checks 9 and 10
@pytest.mark.parametrize(("status", "optional", "skip", "delete"), [
    (NIE_ROZPOCZETY, True, True, True),
    (NIE_ROZPOCZETY, False, False, True),
    (W_TOKU, True, True, False),
    (ZAKONCZONY, True, False, False),
    (POMINIETY, True, False, False),
])
def test_skip_and_delete_rules(status: str, optional: bool, skip: bool, delete: bool) -> None:
    s = Step(1, 1, status, opcjonalny=optional)
    assert rules.can_skip(s) is skip
    assert rules.can_delete(s) is delete


def test_finish_and_undo() -> None:
    assert rules.can_finish(Step(1, 1, NIE_ROZPOCZETY)) and rules.can_finish(Step(1, 1, W_TOKU))
    assert not rules.can_finish(Step(1, 1, ZAKONCZONY))
    assert rules.can_undo(Step(1, 1, ZAKONCZONY)) and rules.can_undo(Step(1, 1, POMINIETY))
    assert not rules.can_undo(Step(1, 1, W_TOKU))
