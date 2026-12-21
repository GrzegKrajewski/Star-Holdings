"""Templates (docs/BLOCKS.md, APP_SPEC 7): stages and steps from presets/*.yaml, copied into a project.

A step is one card (name, goal, how-to, track, performer, optional) plus up to four blocks under
`bloki`: pola, email, lista_lokali, rozliczenie. The loader checks the block config, so a broken
template fails at start-up, not in front of the audience. Stage names come from each template.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app import config

PRESET_DIR = config.ROOT / "presets"
WLASNY = "wlasny"  # a project built by hand: the six renovation stages, no steps

DEFAULT_STAGES: tuple[str, ...] = (
    "Zatwierdzenie i wybór stron", "Przygotowanie umów", "Podpisanie umów",
    "Przygotowanie i otwarcie robót", "Realizacja i odbiór", "Rozliczenie",
)

AI_ACTIONS = ("zapytanie_ofertowe", "analiza_skrzynki", "podsumowanie_ofert", "rozbieznosci",
              "pismo_umowa", "ogloszenie", "przypomnienie", "notatka_faktura")

# The blocks, in the order a step shows them, and what each accepts.
BLOCKS = ("pola", "email", "lista_lokali", "rozliczenie")
FIELD_TYPES = {"tekst": "tekst", "liczba": "liczba", "procent": "procent", "kwota": "kwota", "data": "data",
               "oferta": "wybrana oferta"}
RECIPIENTS = {"zarzad": "zarząd", "wykonawcy": "wykonawcy z rejestru", "wykonawca": "wybrany wykonawca",
              "inspektor": "inspektor", "mieszkancy": "mieszkańcy (BCC)"}
ATTACHMENTS = {"zalacznik_nr_1": "Załącznik nr 1 (PDF)", "ogloszenie_pdf": "ogłoszenie na klatkę (PDF)"}
REPLIES = {"oferty": "odpowiedzi to oferty", "podpis": "odpowiedzi to podpisane egzemplarze"}
COLUMNS = {"m2_rejestr": "m² z rejestru", "koszt": "koszt", "m2_umowa": "m² uzgodnione",
           "gotowosc": "gotowość", "m2_przyjete": "m² przyjęte", "glos": "głos"}


class PresetError(ValueError):
    """A template breaks the rules of docs/BLOCKS.md."""


def check_blocks(bloki: Any, where: str = "krok") -> dict[str, Any]:
    """Validate and normalise a step's `bloki` (email.do becomes a list). Raises PresetError."""
    if not bloki:
        return {}
    if not isinstance(bloki, dict):
        raise PresetError(f"{where}: bloki muszą być słownikiem")
    out: dict[str, Any] = {}
    for name, cfg in bloki.items():
        if name not in BLOCKS:
            raise PresetError(f"{where}: nieznany blok '{name}'")
        if name == "pola":
            fields = []
            for f in cfg or []:
                typ = f.get("typ", "tekst")
                if not f.get("klucz") or typ not in FIELD_TYPES:
                    raise PresetError(f"{where}: pole {f!r} bez klucza albo z nieznanym typem")
                fields.append({"klucz": str(f["klucz"]), "etykieta": str(f.get("etykieta") or f["klucz"]), "typ": typ})
            out[name] = fields
        elif name == "email":
            cfg = dict(cfg or {})
            do = cfg.get("do") or []
            do = [do] if isinstance(do, str) else list(do)
            if not do or any(d not in RECIPIENTS for d in do):
                raise PresetError(f"{where}: e-mail do {do!r}")
            for key, allowed in (("szkic_ai", AI_ACTIONS), ("zalacznik", ATTACHMENTS), ("odpowiedzi", REPLIES)):
                if cfg.get(key) and cfg[key] not in allowed:
                    raise PresetError(f"{where}: {key} '{cfg[key]}' nieznane")
            out[name] = {"do": do, **{k: cfg[k] for k in ("szkic_ai", "zalacznik", "odpowiedzi") if cfg.get(k)},
                         "podpis_osobiscie": bool(cfg.get("podpis_osobiscie"))}
        elif name == "lista_lokali":
            cols = list((cfg or {}).get("kolumny") or [])
            if not cols or any(c not in COLUMNS for c in cols):
                raise PresetError(f"{where}: kolumny {cols!r}")
            out[name] = {"kolumny": cols}
        elif name == "rozliczenie" and cfg:
            out[name] = True
    return out


@dataclass(frozen=True)
class PresetStep:
    etap_nr: int
    etap_nazwa: str
    nr: str
    nazwa: str
    opis: str | None
    wskazowki: tuple[str, ...]
    tor: str | None
    kto: str | None
    opcjonalny: bool
    mapa: str | None
    bloki: dict[str, Any]


@dataclass(frozen=True)
class Preset:
    id: str
    nazwa: str
    opis: str
    parametry: dict[str, Any]
    etapy: tuple[str, ...]
    kroki: tuple[PresetStep, ...]

    @property
    def udzial_wlascicieli_proc(self) -> Any:
        return self.parametry.get("udzial_wlascicieli_proc")

    @property
    def nazwa_projektu(self) -> str:
        return str(self.parametry.get("nazwa_projektu") or self.nazwa)

    @property
    def cala_wspolnota(self) -> bool:
        """True when the project covers every lokal of the wspólnota (an uchwała), not chosen piony."""
        return self.parametry.get("zakres") == "wspolnota"


def load(path: Path) -> Preset:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    steps: list[PresetStep] = []
    seen: set[str] = set()
    etapy: list[str] = []
    for i, etap in enumerate(data["etapy"], start=1):
        nr, nazwa = int(etap["nr"]), str(etap["nazwa"])
        if nr != i:
            raise PresetError(f"{path.name}: etapy muszą mieć numery 1, 2, 3… (jest {nr})")
        etapy.append(nazwa)
        for k in etap.get("kroki") or []:
            step = PresetStep(
                etap_nr=nr, etap_nazwa=nazwa, nr=str(k["nr"]), nazwa=str(k["nazwa"]),
                opis=k.get("opis"), wskazowki=tuple(str(w) for w in k.get("wskazowki") or ()),
                tor=k.get("tor"), kto=k.get("kto"), opcjonalny=bool(k.get("opcjonalny", False)), mapa=k.get("mapa"),
                bloki=check_blocks(k.get("bloki"), f"{path.name}: krok {k['nr']}"),
            )
            if step.nr in seen:
                raise PresetError(f"{path.name}: numer kroku {step.nr} się powtarza")
            seen.add(step.nr)
            steps.append(step)
    return Preset(id=str(data["id"]), nazwa=str(data["nazwa"]), opis=str(data.get("opis", "")),
                  parametry=dict(data.get("parametry") or {}), etapy=tuple(etapy), kroki=tuple(steps))


@lru_cache(maxsize=1)
def presets() -> dict[str, Preset]:
    found = [load(p) for p in sorted(PRESET_DIR.glob("*.yaml"))]
    order = {"remont": 0, "remont_z_inspektorem": 1}
    return {p.id: p for p in sorted(found, key=lambda p: (order.get(p.id, 9), p.nazwa))}


def get(preset_id: str) -> Preset | None:
    return presets().get(preset_id)


def blocks_from_form(form: dict[str, Any]) -> dict[str, Any]:
    """"Dodaj krok": the minimal block config from the form (whom to email, AI draft, list columns).
    Fields: one per line, "Etykieta" or "Etykieta: typ"."""
    bloki: dict[str, Any] = {}
    lines = [line.strip() for line in str(form.get("pola") or "").splitlines() if line.strip()]
    if lines:
        fields = []
        for i, line in enumerate(lines, start=1):
            label, _, typ = line.partition(":")
            fields.append({"klucz": f"pole_{i}", "etykieta": label.strip(),
                           "typ": typ.strip() if typ.strip() in FIELD_TYPES else "tekst"})
        bloki["pola"] = fields
    if form.get("email_do"):
        bloki["email"] = {"do": [form["email_do"]], "szkic_ai": form.get("szkic_ai") or None,
                          "odpowiedzi": form.get("odpowiedzi") or None,
                          "podpis_osobiscie": bool(form.get("podpis_osobiscie"))}
    if form.get("kolumny"):
        bloki["lista_lokali"] = {"kolumny": list(form["kolumny"])}
    if form.get("rozliczenie"):
        bloki["rozliczenie"] = True
    return check_blocks(bloki, "Dodaj krok")
