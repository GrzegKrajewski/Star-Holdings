import pytest

from app import presets


def test_three_templates_two_processes() -> None:
    counts = {p.id: len(p.kroki) for p in presets.presets().values()}
    assert counts == {"remont": 19, "remont_z_inspektorem": 23, "uchwala": 7}
    assert [p.nazwa for p in presets.presets().values()][:2] == ["Remont", "Remont z inspektorem"]


def test_stage_names_come_from_each_template() -> None:
    assert presets.get("remont").etapy == presets.DEFAULT_STAGES
    uchwala = presets.get("uchwala")
    assert uchwala.etapy == ("Projekt uchwały", "Zawiadomienie właścicieli", "Głosowanie", "Wynik")
    assert uchwala.cala_wspolnota and not presets.get("remont").cala_wspolnota
    for p in presets.presets().values():
        for s in p.kroki:
            assert p.etapy[s.etap_nr - 1] == s.etap_nazwa


def test_every_step_uses_only_the_four_blocks() -> None:
    used = set()
    for p in presets.presets().values():
        for s in p.kroki:
            assert set(s.bloki) <= set(presets.BLOCKS)
            used |= set(s.bloki)
            if "email" in s.bloki:
                assert isinstance(s.bloki["email"]["do"], list)
    assert used == set(presets.BLOCKS)


def test_the_uchwala_reuses_the_same_blocks_without_renovation_ai() -> None:
    steps = {s.nr: s for s in presets.get("uchwala").kroki}
    assert steps["3.1"].bloki == {"lista_lokali": {"kolumny": ["glos"]}}
    assert "szkic_ai" not in steps["3.2"].bloki["email"]          # the reminder prompt is for balconies


def test_signing_offers_email_and_in_person() -> None:
    sign = next(s for s in presets.get("remont").kroki if s.nr == "3.1").bloki["email"]
    assert sign == {"do": ["zarzad", "wykonawca"], "szkic_ai": "pismo_umowa", "zalacznik": "zalacznik_nr_1",
                    "odpowiedzi": "podpis", "podpis_osobiscie": True}


def test_tracks_run_in_parallel_in_the_inspector_template() -> None:
    p = presets.get("remont_z_inspektorem")
    assert {s.tor for s in p.kroki if s.tor} == {"Wykonawca", "Inspektor"}
    assert p.udzial_wlascicieli_proc == 50 and p.nazwa_projektu == "Remont balkonów"


def test_optional_steps_are_marked() -> None:
    p = presets.get("remont")
    assert {s.nr for s in p.kroki if s.opcjonalny} == {"2.2", "4.3", "4.4"}


@pytest.mark.parametrize("bloki, error", [
    ({"tabela": {}}, "nieznany blok"),
    ({"email": {"do": "sasiedzi"}}, "e-mail do"),
    ({"email": {"do": "zarzad", "szkic_ai": "wiersz"}}, "szkic_ai"),
    ({"lista_lokali": {"kolumny": ["kolor"]}}, "kolumny"),
    ({"pola": [{"klucz": "x", "typ": "obrazek"}]}, "pole"),
])
def test_a_broken_block_config_is_refused(bloki: dict, error: str) -> None:
    with pytest.raises(presets.PresetError, match=error):
        presets.check_blocks(bloki)


def test_dodaj_krok_form_becomes_a_block_config() -> None:
    cfg = presets.blocks_from_form({"pola": "Numer protokołu\nKwota: kwota", "email_do": "zarzad",
                                    "szkic_ai": "", "kolumny": ["gotowosc"], "podpis_osobiscie": "1"})
    assert cfg["pola"] == [{"klucz": "pole_1", "etykieta": "Numer protokołu", "typ": "tekst"},
                           {"klucz": "pole_2", "etykieta": "Kwota", "typ": "kwota"}]
    assert cfg["email"] == {"do": ["zarzad"], "podpis_osobiscie": True}
    assert cfg["lista_lokali"] == {"kolumny": ["gotowosc"]}
    assert presets.blocks_from_form({}) == {}
