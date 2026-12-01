::: {align="center"}
# 🎯 NickName Sniper v2

### Generator nicków i wieloplatformowy checker dostępności

**Znajdź krótki, unikalny nick --- bez ręcznego sprawdzania każdej
platformy.**

![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)
![GUI](https://img.shields.io/badge/GUI-Tkinter-7C5CFF?style=for-the-badge)
![Dependencies](https://img.shields.io/badge/Dependencies-Brak-2FD47A?style=for-the-badge)
![Version](https://img.shields.io/badge/Version-2.0-242936?style=for-the-badge)
:::

------------------------------------------------------------------------

## ✨ O projekcie

**NickName Sniper** to desktopowa aplikacja napisana w Pythonie, która
generuje propozycje nazw użytkownika i sprawdza ich dostępność na kilku
platformach jednocześnie.

Program ma prosty, ciemny interfejs. Możesz generować losowe nicki,
tworzyć je według własnego wzorca albo sprawdzać listę przygotowanych
nazw. Znalezione wolne nicki trafiają do osobnej tabeli i mogą być
kopiowane lub eksportowane do pliku.

> **Ważne:** wynik „WOLNY" oznacza, że platforma/API zwróciła odpowiedź
> wskazującą na dostępność w chwili sprawdzania. Nie jest to rezerwacja
> nicku --- ktoś może zająć go chwilę później. Przed użyciem sprawdź
> nazwę bezpośrednio na danej platformie.

## 🖥️ Platformy

  ------------------------------------------------------------------------
  Platforma                     Sprawdzanie            Uwagi
  ------------------- -------------------------------- -------------------
  Minecraft                          ✅                Minecraft profile
                                                       lookup API

  Roblox                             ✅                Walidacja nazwy
                                                       przez endpoint
                                                       Roblox

  GitHub                             ✅                Sprawdzenie
                                                       odpowiedzi profilu

  Steam                              ✅                Sprawdzenie
                                                       niestandardowego
                                                       adresu profilu;
                                                       wynik opiera się na
                                                       heurystyce

  Reddit                             ✅                Endpoint
                                                       dostępności nazwy

  Chess.com                          ✅                Publiczne API
                                                       graczy
  ------------------------------------------------------------------------

Każda platforma ma własne zasady dotyczące długości i dozwolonych
znaków. Program pomija zapytanie, jeśli nick nie przechodzi walidacji
danej platformy.

## 🚀 Funkcje

-   **Trzy tryby pracy:** losowe generowanie, wzorzec oraz własna lista
    nicków.
-   **Kilka platform naraz:** wybierz serwisy, które chcesz sprawdzać.
-   **Wielowątkowość:** od 1 do 16 wątków roboczych.
-   **Ochrona przed limitami:** osobne odstępy dla platform i ponawianie
    prób po odpowiedzi o limicie.
-   **Monitor listy:** cykliczne ponawianie sprawdzania własnej listy.
-   **Wyniki na żywo:** osobna tabela wolnych nicków, log oraz
    statystyki.
-   **Eksport i kopiowanie:** zapis wyników do TXT lub skopiowanie ich
    do schowka.
-   **Automatyczny zapis:** znalezione wolne nicki mogą być dopisywane
    do `wolne_nicki.txt`.
-   **Powiadomienia:** sygnał dźwiękowy i komunikat po znalezieniu
    wolnej nazwy.

## 📦 Wymagania

-   Windows, Linux lub macOS z obsługą Tkinter.
-   **Python 3.8 lub nowszy.**
-   Dostęp do internetu.
-   Tkinter --- zwykle dołączony do instalacji Pythona.

**Nie trzeba instalować żadnych pakietów przez `pip`.** Program korzysta
z bibliotek standardowych Pythona.

### Sprawdzenie Pythona

Otwórz terminal lub CMD i wpisz:

``` bash
python --version
```

Jeśli ta komenda nie działa w Windows, spróbuj:

``` bash
py --version
```

Możesz też sprawdzić, czy Tkinter jest dostępny:

``` bash
python -m tkinter
```

Powinno otworzyć się małe okno testowe. Jeśli go nie ma, zainstaluj
wersję Pythona zawierającą Tcl/Tk. Na niektórych dystrybucjach Linux
Tkinter trzeba doinstalować z menedżera pakietów systemu.

## ⚡ Instalacja i uruchomienie

### 1. Pobierz projekt

Pobierz plik programu `nick_sniper.py` i zapisz go w wybranym folderze,
np.:

``` text
NickName-Sniper/
└── nick_sniper.py
```

### 2. Otwórz terminal w folderze programu

W Windows możesz wejść do folderu, kliknąć pasek adresu Eksploratora,
wpisać `cmd` i nacisnąć Enter.

### 3. Uruchom aplikację

**Windows:**

``` bash
py nick_sniper.py
```

lub:

``` bash
python nick_sniper.py
```

**Linux / macOS:**

``` bash
python3 nick_sniper.py
```

Po chwili powinno pojawić się okno **NickName Sniper**.

### 4. (Opcjonalnie) Uruchamianie dwuklikiem w Windows

Możesz utworzyć obok programu plik `start.bat` z zawartością:

``` bat
@echo off
cd /d "%~dp0"
py nick_sniper.py
pause
```

Zapisz go i uruchamiaj aplikację dwuklikiem. Jeśli komenda `py` nie jest
dostępna, zamień ją na `python`.

## 🎮 Jak korzystać z programu?

Schemat działania:

``` text
┌──────────────────────┐
│  Wybierz platformy   │
└──────────┬───────────┘
           ▼
┌──────────────────────┐
│  Wybierz źródło      │
│  nicków              │
└──────────┬───────────┘
           ▼
┌──────────────────────┐
│  Ustaw opcje i       │
│  kliknij START       │
└──────────┬───────────┘
           ▼
┌──────────────────────┐
│  Sprawdzanie na żywo │
└──────────┬───────────┘
           ▼
┌──────────────────────┐
│  Wolne nicki →       │
│  kopiuj / eksportuj  │
└──────────────────────┘
```

### Krok 1 --- wybierz platformy

Po lewej stronie zaznacz platformy, na których chcesz szukać wolnych
nazw. Możesz wybrać kilka jednocześnie.

### Krok 2 --- wybierz źródło nicków

Dostępne są trzy tryby:

#### 🎲 Losowe

Program sam tworzy kolejne kombinacje znaków.

Ustaw: - **Długość od / do** --- minimalna i maksymalna długość nicku. -
**Znaki** --- małe litery `a-z`, cyfry `0-9` i/lub `_`. - **Początek**
--- tekst dodawany na początku każdej nazwy. - **Koniec** --- tekst
dodawany na końcu każdej nazwy.

Przykład ustawień:

``` text
Długość: 3–4
Znaki: a-z
Początek: x
Koniec: brak

Przykładowe wyniki:
xabc
xqwe
xmn
x7ab  ← tylko jeśli włączysz cyfry
```

#### 🧩 Wzorzec

Wpisz wzór, a program wygeneruje kombinacje pasujące do niego.

  Znak        Znaczenie
  ----------- -------------------------------
  `?`         Dowolna mała litera `a-z`
  `#`         Dowolna cyfra `0-9`
  `*`         Dowolna mała litera lub cyfra
  Inny znak   Zostaje wpisany dosłownie

Przykłady:

``` text
ab??  → abaa, abab, abac...
x_##  → x_00, x_01, x_02...
g*?   → g0a, g0b, g1a...
```

#### 📝 Lista

Wklej własne nicki --- każdy może być w osobnej linii lub oddzielony
spacją.

Możesz również kliknąć **Wczytaj .txt**, aby załadować listę z pliku
tekstowego. Duplikaty są pomijane.

Przykładowy plik:

``` text
shadow
ghost
nex
void
pixel
```

**Monitor (powtarzaj):** włącza ponowne sprawdzanie listy po zakończeniu
bieżącego przebiegu. Ustaw odstęp, po którym ma rozpocząć się kolejna
runda. Ta opcja dotyczy trybu listy.

### Krok 3 --- ustaw wydajność

-   **Wątki:** liczba równoległych pracowników (1--16). Więcej wątków
    nie musi oznaczać szybszego sprawdzania.
-   **Odstęp (s):** dodatkowy odstęp między zapytaniami. Program
    uwzględnia również minimalne opóźnienie przypisane do każdej
    platformy.
-   **Zapisuj wolne do pliku:** automatycznie dopisuje znalezione wyniki
    do `wolne_nicki.txt`.
-   **Dźwięk:** odtwarza sygnał po znalezieniu wolnego nicku.

### Krok 4 --- Start i Stop

Kliknij **Start**, aby rozpocząć generowanie i sprawdzanie. Kliknij
**Stop**, aby zatrzymać zadanie.

## 📊 Panel wyników

W głównym oknie znajdziesz:

  -----------------------------------------------------------------------
  Element                             Co pokazuje
  ----------------------------------- -----------------------------------
  Sprawdzone                          Liczbę wykonanych sprawdzeń

  Wolne                               Liczbę odpowiedzi wskazujących
                                      wolną nazwę

  Zajęte                              Liczbę zajętych nazw

  Błędy / limity                      Błędy połączenia, odpowiedzi inne
                                      niż oczekiwane i limity

  Zapytań / s                         Przybliżoną chwilową szybkość
                                      sprawdzania

  Czas                                Czas działania bieżącego zadania

  Pasek postępu                       Postęp, jeśli liczba kombinacji
                                      jest znana
  -----------------------------------------------------------------------

**Wolne nicki** --- tabela znalezionych nazw. Możesz zaznaczyć pozycje i
skopiować je, użyć przycisku **Kopiuj**, **Eksportuj** albo **Wyczyść**.
Dwukrotne kliknięcie wyniku kopiuje nick.

**Na żywo** --- ostatnie odpowiedzi z platform, wraz ze statusem,
informacją i godziną.

### Znaczenie statusów

-   🟢 `WOLNY` --- odpowiedź wskazuje, że nazwa jest dostępna.
-   ⚪ `ZAJĘTY` --- nazwa jest już używana.
-   🟡 `LIMIT` --- platforma ograniczyła liczbę zapytań.
-   🔴 `BŁĄD` --- wystąpił problem z połączeniem, odpowiedzią lub
    obsługą zapytania.

## 💾 Gdzie zapisywane są wyniki?

Domyślny plik automatycznego zapisu:

``` text
wolne_nicki.txt
```

Tworzony jest w tym samym folderze co `nick_sniper.py`. Program dopisuje
do niego znalezione wpisy w formacie:

``` text
nick    platforma    data i godzina
```

Przycisk **Eksportuj** pozwala wybrać własną lokalizację pliku TXT.

## 🛠️ Rozwiązywanie problemów

```{=html}
<details>
```
```{=html}
<summary>
```
`<strong>`{=html}Program nie uruchamia się`</strong>`{=html}
```{=html}
</summary>
```
1.  Sprawdź wersję Pythona: `python --version`.
2.  Sprawdź Tkinter: `python -m tkinter`.
3.  Uruchom program z terminala, aby zobaczyć komunikat błędu.
4.  Upewnij się, że uruchamiasz właściwy plik `nick_sniper.py`.

```{=html}
</details>
```
```{=html}
<details>
```
```{=html}
<summary>
```
`<strong>`{=html}Wyskakuje dużo błędów lub limitów`</strong>`{=html}
```{=html}
</summary>
```
Platformy mogą ograniczać częstotliwość zapytań. Zmniejsz liczbę wątków,
zwiększ odstęp między zapytaniami i odczekaj przed kolejną próbą. Nie
próbuj omijać zabezpieczeń ani limitów serwisów.

```{=html}
</details>
```
```{=html}
<details>
```
```{=html}
<summary>
```
`<strong>`{=html}Nick jest oznaczony jako wolny, ale nie mogę go
zarejestrować`</strong>`{=html}
```{=html}
</summary>
```
Wynik może być nieaktualny, platforma może stosować dodatkowe zasady, a
część endpointów nie odzwierciedla wszystkich ograniczeń rejestracji.
Sprawdź nazwę bezpośrednio w oficjalnym formularzu danej platformy.

```{=html}
</details>
```
```{=html}
<details>
```
```{=html}
<summary>
```
`<strong>`{=html}Program działa wolniej, niż
oczekiwałem`</strong>`{=html}
```{=html}
</summary>
```
Szybkość zależy od odpowiedzi serwerów, połączenia internetowego i
limitów poszczególnych platform. Zwiększenie liczby wątków nie usuwa
limitów --- dla każdej platformy działa wspólny limiter zapytań.

```{=html}
</details>
```
## 🔒 Prywatność i odpowiedzialne używanie

-   Program nie wymaga logowania ani podawania haseł.
-   Zapytania są wysyłane do usług i endpointów obsługiwanych platform.
-   Do sprawdzania potrzebne jest połączenie z internetem.
-   Korzystaj z programu z poszanowaniem regulaminów platform i ich
    limitów zapytań.
-   Nie traktuj wyniku jako gwarancji możliwości rejestracji lub
    zarezerwowania nazwy.

## 🧑‍💻 Informacje techniczne

Projekt wykorzystuje wyłącznie moduły standardowe Pythona, m.in.:

`tkinter`, `threading`, `queue`, `urllib`, `json`, `itertools`,
`random`, `re`, `datetime`.

Architektura w skrócie:

``` text
Generator nicków
      │
      ▼
Kolejka zadań
      │
      ▼
Wątki robocze ─────► Walidacja nicku
      │
      ▼
Limiter zapytań
      │
      ▼
API / endpoint platformy
      │
      ▼
Zdarzenia do interfejsu
      │
      ├──► Log na żywo
      ├──► Statystyki
      └──► Lista wolnych nicków
```

### Dodawanie kolejnej platformy

Kod jest przygotowany do rozszerzania o kolejne serwisy. W uproszczeniu
należy:

1.  Napisać funkcję `check_nazwa(nick)`, zwracającą parę
    `(status, info)`.
2.  Przygotować walidator nazwy.
3.  Dodać platformę do słownika `PLATFORMS` wraz z minimalnym odstępem
    między zapytaniami.

Funkcja sprawdzająca powinna korzystać ze statusów zdefiniowanych w
programie (`AVAILABLE`, `TAKEN`, `RATE`, `ERROR`).

## 📄 Licencja

Nie określono licencji projektu. Przed publiczną dystrybucją dodaj
własny plik `LICENSE` i określ zasady kopiowania, modyfikowania oraz
dalszego udostępniania kodu.

------------------------------------------------------------------------

::: {align="center"}
**NickName Sniper v2**\
*Wygeneruj. Sprawdź. Złap wolny nick.* 🎯
:::
