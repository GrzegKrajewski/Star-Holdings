-- crm: the property manager's register: wspólnoty, buildings, lokale, owners, zarząd, contractors.
-- Tables follow docs/context/vava-remonty-integration.md, Appendix C. The app reads them
-- (APP_SPEC 11); the demo seed fills them with synthetic data. Run by db/seed.py.

SET LOCAL search_path = crm, public;

CREATE TABLE administrator (
    id        integer PRIMARY KEY,
    imie      text NOT NULL,
    nazwisko  text NOT NULL,
    email     text NOT NULL UNIQUE,
    telefon   text NOT NULL
);

CREATE TABLE wspolnota (
    id                        integer PRIMARY KEY,
    kod                       text    NOT NULL UNIQUE,         -- short code used in project codes, e.g. WM-BIE
    nazwa                     text    NOT NULL,
    dzielnica                 text    NOT NULL,
    nip                       text    NOT NULL UNIQUE,
    administrator_id          integer NOT NULL REFERENCES administrator(id),
    wymagane_podpisy_zarzadu  integer NOT NULL DEFAULT 2 CHECK (wymagane_podpisy_zarzadu >= 1)
);

CREATE TABLE budynek (
    id                 integer PRIMARY KEY,
    wspolnota_id       integer NOT NULL REFERENCES wspolnota(id),
    oznaczenie         text    NOT NULL,
    ulica              text    NOT NULL,
    numer              text    NOT NULL,
    kod_pocztowy       text    NOT NULL CHECK (kod_pocztowy LIKE '__-___'),
    miasto             text    NOT NULL DEFAULT 'Warszawa',
    rok_budowy         integer NOT NULL,
    technologia        text    NOT NULL CHECK (technologia IN ('cegła', 'wielka płyta', 'monolit')),
    liczba_pieter      integer NOT NULL CHECK (liczba_pieter >= 0),
    liczba_klatek      integer NOT NULL CHECK (liczba_klatek >= 1),
    lokali_na_pietrze  integer NOT NULL CHECK (lokali_na_pietrze >= 1),
    liczba_lokali      integer NOT NULL CHECK (liczba_lokali >= 0),
    ma_winde           integer NOT NULL CHECK (ma_winde IN (0, 1)),
    UNIQUE (ulica, numer, miasto),
    UNIQUE (wspolnota_id, oznaczenie)
);

CREATE TABLE klatka (
    id          integer PRIMARY KEY,
    budynek_id  integer NOT NULL REFERENCES budynek(id),
    numer       integer NOT NULL CHECK (numer >= 1),
    UNIQUE (budynek_id, numer)
);

CREATE TABLE wlasciciel (
    id                integer PRIMARY KEY,
    imie              text NOT NULL,
    nazwisko          text NOT NULL,
    email             text UNIQUE,                            -- NULL: no email on file
    telefon           text NOT NULL,
    rachunek_bankowy  text
);

CREATE TABLE lokal (
    id                        integer PRIMARY KEY,
    klatka_id                 integer       NOT NULL REFERENCES klatka(id),
    wlasciciel_id             integer       NOT NULL REFERENCES wlasciciel(id),
    numer_lokalu              integer       NOT NULL,         -- building-wide, as in the address ("m. 17")
    pietro                    integer       NOT NULL CHECK (pietro >= 0),
    pion                      integer       NOT NULL CHECK (pion >= 1),
    liczba_pokoi              integer       NOT NULL CHECK (liczba_pokoi >= 1),
    powierzchnia_m2           numeric(6, 2) NOT NULL CHECK (powierzchnia_m2 > 0),
    udzial                    numeric(8, 6) NOT NULL CHECK (udzial > 0 AND udzial <= 1),
    liczba_balkonow           integer       NOT NULL DEFAULT 0 CHECK (liczba_balkonow >= 0),
    powierzchnia_balkonow_m2  numeric(5, 2) NOT NULL DEFAULT 0 CHECK (powierzchnia_balkonow_m2 >= 0),
    CHECK ((liczba_balkonow = 0) = (powierzchnia_balkonow_m2 = 0)),
    UNIQUE (klatka_id, numer_lokalu),
    UNIQUE (klatka_id, pietro, pion)
);

CREATE TABLE zarzad_czlonek (
    id             integer PRIMARY KEY,
    wspolnota_id   integer NOT NULL REFERENCES wspolnota(id),
    wlasciciel_id  integer NOT NULL REFERENCES wlasciciel(id),
    funkcja        text    NOT NULL CHECK (funkcja IN ('prezes zarządu', 'członek zarządu')),
    UNIQUE (wspolnota_id, wlasciciel_id)
);

CREATE TABLE kontrahent (
    id                integer PRIMARY KEY,
    typ               text NOT NULL CHECK (typ IN ('wykonawca', 'inspektor nadzoru', 'księgowość')),
    nazwa             text NOT NULL,
    nip               text NOT NULL UNIQUE,
    ulica             text NOT NULL,
    numer             text NOT NULL,
    kod_pocztowy      text NOT NULL CHECK (kod_pocztowy LIKE '__-___'),
    miasto            text NOT NULL,
    osoba_kontaktowa  text NOT NULL,
    email             text NOT NULL UNIQUE,
    telefon           text NOT NULL,
    rachunek_bankowy  text,
    uprawnienia       text
);

-- One row per lokal with building, klatka, owner and contact. Most CRM questions start here.
CREATE VIEW v_lokal AS
SELECT l.id AS lokal_id,
       w.id AS wspolnota_id, w.kod AS wspolnota_kod, w.nazwa AS wspolnota, w.dzielnica,
       a.imie || ' ' || a.nazwisko AS administrator,
       b.id AS budynek_id, b.oznaczenie AS budynek, b.ulica || ' ' || b.numer AS adres_budynku, b.kod_pocztowy,
       k.numer AS klatka, l.pietro, l.pion, l.numer_lokalu,
       b.ulica || ' ' || b.numer || ' m. ' || l.numer_lokalu AS adres_lokalu,
       l.liczba_pokoi, l.powierzchnia_m2, l.udzial,
       (l.liczba_balkonow > 0)::integer AS ma_balkon, l.liczba_balkonow, l.powierzchnia_balkonow_m2,
       o.id AS wlasciciel_id, o.imie, o.nazwisko, o.email, o.telefon, o.rachunek_bankowy
FROM lokal l
JOIN klatka k        ON k.id = l.klatka_id
JOIN budynek b       ON b.id = k.budynek_id
JOIN wspolnota w     ON w.id = b.wspolnota_id
JOIN administrator a ON a.id = w.administrator_id
JOIN wlasciciel o    ON o.id = l.wlasciciel_id;

-- Contact channel per lokal: email when the owner has one, otherwise phone.
CREATE VIEW v_kontakt AS
SELECT wspolnota_kod, budynek_id, adres_budynku, klatka, numer_lokalu, adres_lokalu,
       wlasciciel_id, imie, nazwisko, email, telefon,
       CASE WHEN email IS NOT NULL THEN 'email' ELSE 'telefon' END AS kanal_kontaktu
FROM v_lokal;

-- Building sizing: lokale, balconies, balcony area, owners without email.
CREATE VIEW v_budynek AS
SELECT b.id AS budynek_id, w.kod AS wspolnota_kod, w.dzielnica, b.oznaczenie,
       b.ulica || ' ' || b.numer AS adres, b.kod_pocztowy, b.rok_budowy, b.technologia,
       b.liczba_pieter, b.liczba_klatek, b.lokali_na_pietrze, b.liczba_lokali, b.ma_winde,
       a.imie || ' ' || a.nazwisko AS administrator,
       COALESCE(SUM(l.powierzchnia_m2), 0)                     AS powierzchnia_lokali_m2,
       COUNT(l.id) FILTER (WHERE l.liczba_balkonow > 0)        AS lokale_z_balkonem,
       COALESCE(SUM(l.powierzchnia_balkonow_m2), 0)            AS powierzchnia_balkonow_m2,
       COUNT(l.id) FILTER (WHERE o.id IS NOT NULL AND o.email IS NULL) AS lokale_bez_emaila
FROM budynek b
JOIN wspolnota w          ON w.id = b.wspolnota_id
JOIN administrator a      ON a.id = w.administrator_id
LEFT JOIN klatka k        ON k.budynek_id = b.id
LEFT JOIN lokal l         ON l.klatka_id = k.id
LEFT JOIN wlasciciel o    ON o.id = l.wlasciciel_id
GROUP BY b.id, w.id, a.id;

-- Who signs for a wspólnota, with contacts and the number of signatures required.
CREATE VIEW v_zarzad AS
SELECT w.id AS wspolnota_id, w.kod AS wspolnota_kod, w.wymagane_podpisy_zarzadu, z.funkcja,
       o.id AS wlasciciel_id, o.imie, o.nazwisko, o.email, o.telefon
FROM zarzad_czlonek z
JOIN wspolnota w  ON w.id = z.wspolnota_id
JOIN wlasciciel o ON o.id = z.wlasciciel_id;
