from app import presets


def test_three_presets_with_the_step_counts_of_app_spec_7() -> None:
    counts = {p.id: len(p.kroki) for p in presets.presets().values()}
    assert counts == {
        "remont_balkonow_z_inspektorem": 26,
        "remont_balkonow_bez_inspektora": 21,
        "remont_balkonow_dwoch_wykonawcow": 26,
    }


def test_every_preset_uses_the_six_stages_and_known_types() -> None:
    for p in presets.presets().values():
        assert {s.etap_nr for s in p.kroki} == {1, 2, 3, 4, 5, 6}
        for s in p.kroki:
            assert presets.STAGE_NAMES[s.etap_nr] == s.etap_nazwa
            assert s.typ in presets.STEP_TYPES
            assert s.akcja_ai is None or s.akcja_ai in presets.AI_ACTIONS


def test_tracks_run_in_parallel_in_the_inspector_preset() -> None:
    p = presets.get("remont_balkonow_z_inspektorem")
    assert p is not None
    assert {s.tor for s in p.kroki if s.tor} == {"Wykonawca", "Inspektor"}
    assert p.udzial_wlascicieli_proc == 50


def test_optional_steps_are_marked() -> None:
    p = presets.get("remont_balkonow_bez_inspektora")
    assert p is not None
    assert {s.nr for s in p.kroki if s.opcjonalny} == {"2.2", "4.3", "4.4", "6.2", "6.3", "6.4"}


def test_step_kinds_map_to_known_types_and_actions() -> None:
    for value, label in presets.STEP_KINDS:
        typ, akcja = presets.parse_kind(value)
        assert typ in presets.STEP_TYPES and label
        assert akcja is None or akcja in presets.AI_ACTIONS
    assert presets.parse_kind("komunikat:ogloszenie") == ("komunikat", "ogloszenie")
    assert presets.parse_kind("cokolwiek") == ("zadanie", None)
