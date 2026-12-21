"""Presets (APP_SPEC 6.5, 7): stages and steps from presets/*.yaml, copied into a project at creation."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app import config

PRESET_DIR = config.ROOT / "presets"
WLASNY = "wlasny"  # a project built by hand: the six stages, no steps

STAGES: tuple[tuple[int, str], ...] = (
    (1, "Zatwierdzenie i wybór stron"),
    (2, "Przygotowanie umów"),
    (3, "Podpisanie umów"),
    (4, "Przygotowanie i otwarcie robót"),
    (5, "Realizacja i odbiór"),
    (6, "Rozliczenie"),
)
STAGE_NAMES = dict(STAGES)

STEP_TYPES = ("zadanie", "decyzja", "zapytanie", "oferty", "zakres", "umowa",
              "komunikat", "gotowosc", "odbior", "faktura", "rozdzielnik")
AI_ACTIONS = ("zapytanie_ofertowe", "analiza_skrzynki", "podsumowanie_ofert", "rozbieznosci",
              "pismo_umowa", "ogloszenie", "przypomnienie", "notatka_faktura")


# What "Dodaj krok" offers: (value "typ:akcja", label). Each kind brings its step panel (APP_SPEC 6.7).
STEP_KINDS: tuple[tuple[str, str], ...] = (
    ("zadanie:", "Zadanie"),
    ("decyzja:", "Decyzja zarządu"),
    ("zapytanie:zapytanie_ofertowe", "Zapytanie ofertowe (AI)"),
    ("oferty:podsumowanie_ofert", "Oferty i porównanie (AI)"),
    ("zakres:", "Zakres i koszt z rejestru"),
    ("zakres:rozbieznosci", "Rozbieżności metraży (AI)"),
    ("umowa:pismo_umowa", "Umowa i pismo przewodnie (AI)"),
    ("komunikat:ogloszenie", "Ogłoszenie dla mieszkańców (AI)"),
    ("komunikat:przypomnienie", "Przypomnienie dla mieszkańców (AI)"),
    ("gotowosc:", "Gotowość lokali"),
    ("odbior:", "Odbiór – m² przyjęte"),
    ("faktura:notatka_faktura", "Faktura KSeF (AI)"),
    ("rozdzielnik:", "Rozdzielnik kosztów"),
)


def parse_kind(value: str) -> tuple[str, str | None]:
    """'komunikat:ogloszenie' -> ('komunikat', 'ogloszenie'); unknown kinds fall back to a plain zadanie."""
    if value not in dict(STEP_KINDS):
        return "zadanie", None
    typ, _, akcja = value.partition(":")
    return typ, akcja or None


class PresetError(ValueError):
    """A preset file breaks the rules of APP_SPEC 7."""


@dataclass(frozen=True)
class PresetStep:
    etap_nr: int
    etap_nazwa: str
    nr: str
    nazwa: str
    typ: str
    opis: str | None
    wskazowki: tuple[str, ...]
    tor: str | None
    kto: str | None
    akcja_ai: str | None
    opcjonalny: bool
    mapa: str | None


@dataclass(frozen=True)
class Preset:
    id: str
    nazwa: str
    opis: str
    parametry: dict[str, Any]
    kroki: tuple[PresetStep, ...]

    @property
    def udzial_wlascicieli_proc(self) -> Any:
        return self.parametry.get("udzial_wlascicieli_proc")


def load(path: Path) -> Preset:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    steps: list[PresetStep] = []
    seen: set[str] = set()
    for etap in data["etapy"]:
        nr, nazwa = int(etap["nr"]), str(etap["nazwa"])
        if STAGE_NAMES.get(nr) != nazwa:
            raise PresetError(f"{path.name}: etap {nr} '{nazwa}' nie jest etapem mapy procesu")
        for k in etap.get("kroki") or []:
            step = PresetStep(
                etap_nr=nr, etap_nazwa=nazwa, nr=str(k["nr"]), nazwa=str(k["nazwa"]), typ=str(k["typ"]),
                opis=k.get("opis"), wskazowki=tuple(str(w) for w in k.get("wskazowki") or ()),
                tor=k.get("tor"), kto=k.get("kto"), akcja_ai=k.get("akcja_ai"),
                opcjonalny=bool(k.get("opcjonalny", False)), mapa=k.get("mapa"),
            )
            if step.typ not in STEP_TYPES:
                raise PresetError(f"{path.name}: krok {step.nr} ma nieznany typ '{step.typ}'")
            if step.akcja_ai and step.akcja_ai not in AI_ACTIONS:
                raise PresetError(f"{path.name}: krok {step.nr} ma nieznaną akcję AI '{step.akcja_ai}'")
            if step.nr in seen:
                raise PresetError(f"{path.name}: numer kroku {step.nr} się powtarza")
            seen.add(step.nr)
            steps.append(step)
    return Preset(id=str(data["id"]), nazwa=str(data["nazwa"]), opis=str(data.get("opis", "")),
                  parametry=dict(data.get("parametry") or {}), kroki=tuple(steps))


@lru_cache(maxsize=1)
def presets() -> dict[str, Preset]:
    found = [load(p) for p in sorted(PRESET_DIR.glob("*.yaml"))]
    return {p.id: p for p in sorted(found, key=lambda p: p.nazwa)}


def get(preset_id: str) -> Preset | None:
    return presets().get(preset_id)
