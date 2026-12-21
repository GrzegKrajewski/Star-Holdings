"""The eight AI actions of APP_SPEC 8.1: output model, prompt file and fallback template for each.

Every output is a draft. Numbers come back as strings with a dot decimal ("1234.50"), so the app
parses them with Decimal and never sees a float. Personal data stays out of the model's output:
drafts carry placeholders such as {imie_nazwisko}, which fill_placeholders() replaces afterwards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, WithJsonSchema

# Placeholders the drafts may contain; the app fills them after the call (APP_SPEC 8.2).
PLACEHOLDERS = ("imie_nazwisko", "adres", "numer_lokalu", "podpis")

_DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")

# Structured outputs allow at most 16 union-typed (anyOf / nullable) parameters per request, so
# missing values travel as "" (text) or 0 (page) in the schema and become None after validation.
# The Python type stays honest (str | None); WithJsonSchema keeps the schema free of unions.


def _text_or_none(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    return value


def _decimal_or_none(value: Any) -> Any:
    """'1 234,50' -> '1234.50'; '' -> None. Anything else must be a plain decimal."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)
    if isinstance(value, str):
        value = value.replace("\u00a0", "").replace(" ", "").replace(",", ".")
        if not value:
            return None
        if not _DECIMAL_RE.match(value):
            raise ValueError(f"not a decimal number with a dot: {value!r}")
    return value


def _page_or_none(value: Any) -> Any:
    return None if value in (None, 0, "") else value


def _lower(value: Any) -> Any:
    return value.strip().lower() if isinstance(value, str) else value


# Text that may be missing: "" in the model's JSON, None in Python.
OptStr = Annotated[str | None, BeforeValidator(_text_or_none),
                   WithJsonSchema({"type": "string", "description": "Pusty tekst, gdy brak."})]
# A decimal number as a string with a dot, e.g. "1234.50". Parse it with Decimal(value).
DecStr = Annotated[str, BeforeValidator(_decimal_or_none),
                   WithJsonSchema({"type": "string", "description": "Liczba z kropką, np. 1234.50."})]
OptDec = Annotated[str | None, BeforeValidator(_decimal_or_none),
                   WithJsonSchema({"type": "string",
                                   "description": "Liczba z kropką, np. 1234.50; pusty tekst, gdy brak."})]
# A PDF page number (1-based): 0 in the model's JSON when unknown, None in Python.
Page = Annotated[int | None, BeforeValidator(_page_or_none),
                 WithJsonSchema({"type": "integer",
                                 "description": "Numer strony PDF (od 1); 0, gdy brak lub spoza PDF."})]
OptInt = Annotated[int | None, BeforeValidator(_page_or_none),
                   WithJsonSchema({"type": "integer", "description": "0, gdy brak."})]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Output models ---------------------------------------------------------------------------


class Pismo(_Out):
    """An email or letter: subject and plain-text body."""

    temat: str
    tresc: str


class PozycjaOferty(_Out):
    opis: str
    jm: OptStr
    ilosc: OptDec
    cena_jedn_netto: OptDec
    pion: OptStr
    strona: Page  # PDF page the line came from


class StronyOferty(_Out):
    """For each offer value, the PDF page it came from (1-based); None when absent or from the email."""

    firma: Page
    nip: Page
    data: Page
    waznosc: Page
    cena_m2_plyty: Page
    razem_netto: Page
    vat: Page
    razem_brutto: Page
    termin_realizacji: Page
    gwarancja_lat: Page
    uwagi: Page


class Oferta(_Out):
    """The offer fields of APP_SPEC 8.3, exactly as written in the document."""

    firma: OptStr
    nip: OptStr
    data: OptStr  # YYYY-MM-DD
    waznosc: OptStr  # as written, e.g. "30 dni" or "2027-06-30"
    pozycje: list[PozycjaOferty]
    cena_m2_plyty: OptDec
    razem_netto: OptDec
    vat: OptDec  # VAT amount in PLN
    razem_brutto: OptDec
    termin_realizacji: OptStr
    gwarancja_lat: OptInt
    uwagi: OptStr
    strony: StronyOferty


Rodzaj = Annotated[
    Literal["oferta", "odpowiedz_zarzadu", "pytanie_mieszkanca", "faktura", "inne"],
    BeforeValidator(_lower),  # enum values can come back with different capitalisation
]


class EmailKlasyfikacja(_Out):
    indeks: int  # the email's "indeks" from the inputs
    projekt_kod: OptStr
    krok_nr: OptStr  # e.g. "1.3"
    krok_nazwa: OptStr
    rodzaj: Rodzaj
    firma: OptStr
    uzasadnienie: str
    oferta: Oferta | None  # only when rodzaj == "oferta"; the schema's only nullable field


class AnalizaSkrzynki(_Out):
    emaile: list[EmailKlasyfikacja]


class NajtanszaCena(_Out):
    firma: str
    cena_m2: DecStr


class PodsumowanieOfert(_Out):
    podsumowanie: str
    najtansza_cena_m2: NajtanszaCena | None
    roznice_zakresu: list[str]
    braki: list[str]
    ryzyka: list[str]


class Ogloszenie(_Out):
    temat_email: str
    tresc_email: str
    tekst_klatka: str  # stairwell notice (also rendered as PDF)
    tekst_aplikacja: str  # short app text


# --- Fallback templates (Polish, plain, editable) ---------------------------------------------

_ZAPYTANIE = """Szanowni Państwo,

w imieniu Wspólnoty Mieszkaniowej [nazwa wspólnoty] zapraszamy do złożenia oferty na remont balkonów w budynku przy [adres budynku], piony [numery pionów].

Zakres: [liczba] lokali, łącznie [liczba] m² płyt balkonowych.

Prosimy o wpisanie cen netto w tabeli:

Lp. | Pozycja | j.m. | Ilość | Cena jedn. netto (zł) | Wartość netto (zł)
1 | [opis pozycji] | m² | [ilość] | |
2 | [opis pozycji] | [j.m.] | [ilość] | |
Razem netto: 
VAT: 
Razem brutto: 

Prosimy także o podanie terminu realizacji, okresu gwarancji (w latach) i terminu ważności oferty.

Ofertę prosimy przesłać do [termin składania ofert] w odpowiedzi na tę wiadomość.

Z poważaniem
{podpis}"""

_ANALIZA = """Nie udało się automatycznie przypisać wiadomości.

Dla każdej wiadomości wybierz ręcznie:
- projekt,
- krok,
- rodzaj: oferta, odpowiedź zarządu, pytanie mieszkańca, faktura, inne.

Dla oferty wpisz z załącznika: firmę, NIP, datę, ważność, pozycje (opis, j.m., ilość, cena jedn. netto, pion), cenę za m² płyty, razem netto, VAT, razem brutto, termin realizacji, gwarancję (lata) i uwagi."""

_PODSUMOWANIE = """Porównanie ofert – [tor]

Tabela porównawcza powyżej jest wyliczona przez aplikację.

Najniższa cena za m² płyty: [firma], [kwota] zł netto.
Różnice w zakresie: [uzupełnij]
Brakujące informacje: [uzupełnij]
Ryzyka: [uzupełnij]"""

_ROZBIEZNOSCI = """Szanowni Państwo,

w ofercie firmy [firma] powierzchnie balkonów w niektórych pionach różnią się od ewidencji:

Pion [nr]: ewidencja [m²] m², oferta [m²] m².

Prosimy o decyzję, którą powierzchnię przyjąć do dalszych ustaleń.

Z poważaniem
{podpis}"""

_PISMO_UMOWA = """Szanowni Państwo,

przekazujemy do akceptacji projekt umowy z firmą [firma] na remont balkonów, piony [numery pionów].

Najważniejsze warunki:
- wartość: [kwota] zł netto, [kwota] zł brutto,
- termin realizacji: [termin],
- gwarancja: [liczba] lat.

W załączniku przesyłamy Załącznik nr 1 z zestawieniem lokali i powierzchni.

Prosimy o informację, czy możemy przekazać umowę do podpisu.

Z poważaniem
{podpis}"""

_OGLOSZENIE_EMAIL = """Szanowni Państwo,

informujemy, że w dniach [od] – [do] w budynku przy [adres budynku] odbędzie się remont balkonów w pionach [numery pionów].

Prosimy o usunięcie z balkonów do dnia [data]: [co usunąć].

Prosimy o potwierdzenie gotowości balkonu odpowiedzią na tę wiadomość.

Z poważaniem
{podpis}"""

_OGLOSZENIE_KLATKA = """OGŁOSZENIE

Remont balkonów – piony [numery pionów]
Termin: [od] – [do]

Prosimy o usunięcie z balkonów do dnia [data]: [co usunąć].

Administrator: {podpis}"""

_OGLOSZENIE_APP = ("Remont balkonów w pionach [numery pionów]: [od] – [do]. "
                   "Prosimy opróżnić balkony do [data].")

_PRZYPOMNIENIE = """Szanowni Państwo,

przypominamy o remoncie balkonów w pionach [numery pionów] w dniach [od] – [do].

Nie otrzymaliśmy jeszcze potwierdzenia gotowości balkonu w Państwa lokalu. Prosimy o odpowiedź do dnia [data].

Z poważaniem
{podpis}"""

_NOTATKA_FAKTURA = """Szanowni Państwo,

otrzymaliśmy fakturę nr [numer] z dnia [data] od firmy [firma] na kwotę [kwota] zł brutto.

Faktura [jest / nie jest] zgodna z umową nr [numer umowy].

Prosimy o akceptację faktury do zapłaty.

Z poważaniem
{podpis}"""


# --- Registry ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Action:
    name: str
    step_type: str  # APP_SPEC 6.7
    output: type[BaseModel]
    prompt_file: str  # in prompts/
    template: str  # plain-text fallback shown with "AI niedostępne – użyj szablonu"
    fallback: dict[str, Any] = field(default_factory=dict)  # the template in the output's shape
    effort: str = "low"  # output_config.effort
    max_tokens: int = 16000


def _letter(name: str, step_type: str, subject: str, body: str) -> Action:
    return Action(name, step_type, Pismo, f"{name}.md", body, {"temat": subject, "tresc": body})


ACTIONS: dict[str, Action] = {
    a.name: a
    for a in (
        _letter("zapytanie_ofertowe", "zapytanie",
                "Zapytanie ofertowe – remont balkonów, piony [numery pionów]", _ZAPYTANIE),
        Action("analiza_skrzynki", "oferty", AnalizaSkrzynki, "analiza_skrzynki.md", _ANALIZA,
               {"emaile": []}, effort="medium"),
        Action("podsumowanie_ofert", "oferty", PodsumowanieOfert, "podsumowanie_ofert.md",
               _PODSUMOWANIE,
               {"podsumowanie": _PODSUMOWANIE, "najtansza_cena_m2": None,
                "roznice_zakresu": [], "braki": [], "ryzyka": []},
               effort="medium"),
        _letter("rozbieznosci", "zakres",
                "Rozbieżność powierzchni balkonów – prośba o decyzję", _ROZBIEZNOSCI),
        _letter("pismo_umowa", "umowa", "Umowa na remont balkonów – do akceptacji", _PISMO_UMOWA),
        Action("ogloszenie", "komunikat", Ogloszenie, "ogloszenie.md", _OGLOSZENIE_EMAIL,
               {"temat_email": "Remont balkonów – piony [numery pionów], [od] – [do]",
                "tresc_email": _OGLOSZENIE_EMAIL, "tekst_klatka": _OGLOSZENIE_KLATKA,
                "tekst_aplikacja": _OGLOSZENIE_APP}),
        _letter("przypomnienie", "komunikat",
                "Przypomnienie – gotowość balkonu do remontu", _PRZYPOMNIENIE),
        _letter("notatka_faktura", "faktura",
                "Faktura za remont balkonów – do akceptacji", _NOTATKA_FAKTURA),
    )
}


def get(name: str) -> Action:
    try:
        return ACTIONS[name]
    except KeyError:
        raise ValueError(f"Unknown AI action: {name!r}") from None


_PLACEHOLDER_RE = re.compile(r"\{(" + "|".join(PLACEHOLDERS) + r")\}")


def fill_placeholders(text: str, values: dict[str, str]) -> str:
    """Replace the known placeholders ({imie_nazwisko}, {adres}, ...) present in `values`.

    Unknown or missing ones stay as they are, so a person sees what is still to fill.
    """
    return _PLACEHOLDER_RE.sub(lambda m: str(values.get(m.group(1), m.group(0))), text)
