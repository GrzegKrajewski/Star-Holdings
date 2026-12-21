# Instrukcja

Remonty to aplikacja, w której administrator prowadzi remonty wspólnot mieszkaniowych. Każdy remont jest jednym projektem utworzonym z presetu. Tablica w zakładce Projekty pokazuje wszystkie projekty. AI przygotowuje szkice e-maili i odczytuje oferty, kod liczy pieniądze, a każdą decyzję potwierdza człowiek.

Wszystkie dane w aplikacji są syntetyczne: osoby, firmy, adresy i kwoty są wymyślone.

## Zakładki

- **Start:** moje zadania, rzeczy do zatwierdzenia i ostatnie zmiany w moich projektach.
- **Projekty:** tablica z czterema kolumnami i przycisk „Nowy projekt”.
- **Dane:** wyszukiwarka właścicieli, lokali i firm z rejestru. Karta pozwala zadzwonić, napisać e-mail i skopiować dane. Każde otwarcie karty zapisuje, kto oglądał czyje dane.
- **Instrukcja:** ta strona. Jej treść leży w pliku `docs/instrukcja.md`.
- **Opcje:** data demo, dni bez ruchu do blokady, tryb AI, poczta, presety, użytkownicy i reset demo.

## Jak płynie projekt

Projekt powstaje z presetu albo jako projekt własny. Preset kopiuje do projektu swoje kroki, więc późniejsza zmiana presetu nie zmienia istniejących projektów. Kroki układają się w sześć etapów:

1. Zatwierdzenie i wybór stron: decyzja o remoncie, zapytania ofertowe, oferty i wybór wykonawcy oraz inspektora.
2. Przygotowanie umów: zakres i koszt z rejestru lokali, rozbieżności z zarządem, projekty umów.
3. Podpisanie umów: podpisy zarządu i skan umowy.
4. Przygotowanie i otwarcie robót: ogłoszenie dla mieszkańców, gotowość balkonów, przypomnienie, usunięcie przeszkód.
5. Realizacja i odbiór: odbiór robót i przyjęte m² dla każdego lokalu.
6. Rozliczenie: faktury z KSeF, rozdzielnik kosztów na właścicieli i jego zatwierdzenie.

Kroki mogą mieć tor, na przykład Wykonawca albo Inspektor. Tory biegną równolegle, a kolejność w torze jest tylko podpowiedzią: każdy krok można zacząć w dowolnej chwili. Krok opcjonalny można pominąć, podając powód.

Każdy krok ma właściciela. Przy tworzeniu projektu właścicielem każdego kroku jest właściciel projektu. Zmiana właściciela projektu pyta, czy zmienić go także w krokach, które mają dotychczasowego właściciela.

Na stronie Start w „Moich zadaniach” są kroki, które mogę teraz robić: rozpoczęte albo takie, w których poprzedni krok na tym samym torze jest zakończony.

## Statusy

Krok:

- **Nie rozpoczęty** (szary): nikt jeszcze nic w nim nie zrobił.
- **W toku** (niebieski): krok rusza sam przy pierwszej czynności (komentarz, plik, szkic AI, dane) albo po kliknięciu „Rozpocznij”.
- **Zakończony** (zielony): po kliknięciu „Zakończ”, z opcjonalnym komentarzem. „Cofnij” otwiera krok ponownie.
- **Pominięty** (jasnoszary, przekreślony): tylko krok opcjonalny i tylko z powodem.

Etap jest zakończony, gdy wszystkie jego kroki są zakończone albo pominięte. Etap świeci na bursztynowo, gdy któryś krok jest po terminie.

Kolumna projektu na tablicy wynika z kroków i nikt jej nie przeciąga:

- **Zakończone:** wszystkie kroki zakończone albo pominięte.
- **Zablokowane:** projekt zablokowany ręcznie z powodem albo rozpoczęty projekt, w którym nic się nie wydarzyło dłużej niż ustawiona w Opcjach liczba dni (domyślnie 5). Karta pokazuje wtedy na przykład „brak ruchu 6 dni”.
- **Nie rozpoczęte:** żaden krok się nie zaczął.
- **W toku:** wszystkie pozostałe.

Dni liczy zegar demo z Opcji, a nie kalendarz.

## Zasady AI

- Każdy wynik AI to szkic w ramce „Szkic AI”. Nic nie zostaje wysłane, zapisane ani zatwierdzone bez kliknięcia człowieka: Wyślij (albo Zapisz), Edytuj, Odrzuć.
- AI pisze listy, ogłoszenia i podsumowania. Nie liczy pieniędzy i nie pisze klauzul umów. Koszt, porównanie ofert i rozdzielnik liczy kod.
- Imiona, nazwy, daty i liczby w szkicu pochodzą wyłącznie z danych aplikacji. Dane osobowe trafiają do szkicu jako pola, na przykład `{imie_nazwisko}`, które aplikacja wypełnia dopiero po odpowiedzi AI.
- Analiza skrzynki tylko proponuje, do którego projektu i kroku należy e-mail. Przypisuje człowiek: Przypisz, Popraw albo Ignoruj.
- Gdy AI nie odpowiada, pojawia się „AI niedostępne – użyj szablonu” i zwykły szablon do edycji.

Tryb AI w Opcjach:

- **Na żywo:** każde wywołanie idzie do modelu.
- **Najpierw pamięć:** gdy te same dane były już wysłane, aplikacja bierze wynik z pamięci, a w przeciwnym razie pyta model.
- **Tylko pamięć:** aplikacja nie łączy się z modelem i korzysta wyłącznie z pamięci. Tak demo działa bez klucza API.

Każde wywołanie AI i decyzja człowieka (przyjęty, edytowany, odrzucony) zapisują się w historii kroku.

## Zasada czterech oczu

Rozdzielnik zatwierdza inna osoba niż ta, która go policzyła. Gdy liczący próbuje zatwierdzić sam, aplikacja odmawia komunikatem „Zatwierdzić musi inna osoba niż ta, która liczyła.”

## Poczta

Aplikacja wysyła i odbiera pocztę z jednego konta demo. Każdy adresat musi pasować do dozwolonego wzorca adresów, inaczej wiadomość nie zostanie wysłana. Adresy stron w danych demo to adresy z plusem na koncie demo, więc każda wysłana wiadomość wraca do skrzynki demo. Skrzynka nie jest sprawdzana w tle: nowe e-maile pobiera przycisk „Sprawdź skrzynkę”.

## Użytkownicy

Są trzej użytkownicy: admin, Bolek i Lolek, każdy z hasłem `123`. Mają te same uprawnienia. Jedyną regułą uprawnień jest zasada czterech oczu.

## Scenariusz demo

1. Zaloguj się jako Bolek. Start: moje zadania, rzeczy do zatwierdzenia, ostatnie zmiany.
2. Projekty: cztery kolumny, w Zablokowanych karta z „brak ruchu 6 dni”. Nowy projekt z presetu z inspektorem: Bolek właścicielem każdego kroku, tory wykonawcy i inspektora równolegle.
3. W projekcie demo krok 1.2: AI przygotowuje zapytanie ofertowe z rejestru; Wyślij; wiadomość trafia do skrzynki demo.
4. Sprawdź skrzynkę: trzy oferty rozpoznane i przypisane. Krok 1.3 pokazuje porównanie i podsumowanie AI; Prześlij zarządowi. W kroku 1.4 zaznacz wybraną ofertę (Fasadex, najtańsza za m²) – krok 2.1 liczy koszt z wybranej oferty.
5. Krok 2.1: lokale i m² z rejestru; jeden pion oznaczony jako rozbieżny; szkic e-maila o rozbieżności.
6. Drugi projekt, etap 4: ogłoszenie (e-mail i PDF na klatkę), gotowość lokali, dwie przeszkody. Dane: telefon właściciela.
7. Trzeci projekt, etap 6: Bolek liczy rozdzielnik; jego zatwierdzenie zostaje odrzucone; przełącz na Lolka; zatwierdzone; pobierz XLSX.
8. Powrót do Projektów: projekt demo jest teraz w kolumnie W toku. Koniec.

Gdy brakuje czasu, najpierw pomiń kroki 5 i 6.

Po demo przycisk „Resetuj demo” w Opcjach przywraca dane początkowe.
