# Biblioteka Robot Framework

`ala.robot.AndroidLogAnalyzer` pozwala testom w Robot Framework same sprawdzać logi urządzenia: po pobraniu pliku albo **na żywo, w trakcie każdego testu**. Biblioteka korzysta z tego samego silnika co `ala analyze` / `ala live` (te same reguły, także własne YAML) i, jak tryb na żywo, wykonuje na urządzeniu wyłącznie polecenia tylko do odczytu ([SECURITY_PRIVACY.md](SECURITY_PRIVACY.md)).

Spis treści:

- [Instalacja i import](#instalacja-i-import)
- [Analiza pliku](#analiza-pliku)
- [Analiza na żywo w trakcie testów](#analiza-na-żywo-w-trakcie-testów)
- [Słowa kluczowe](#słowa-kluczowe)
- [Filtry](#filtry)

## Instalacja i import

Pakiet `android-log-analyzer` musi być zainstalowany w tym samym środowisku Pythona co Robot Framework (`pip install -e backend` z repozytorium). Robot Framework nie jest zależnością pakietu.

```robotframework
*** Settings ***
Library    ala.robot.AndroidLogAnalyzer    rules=D:/ivi-rules    year=2026
```

Argumenty biblioteki (opcjonalne):

| Argument | Opis |
|---|---|
| `rules` | Dodatkowe pliki lub foldery reguł YAML, oddzielone `;` (jak `--rules`; `ALA_RULES` też działa). |
| `year` | Rok dla logów bez roku w znacznikach czasu. |
| `baseline` | Plik [znanych problemów](USER_GUIDE.md#znane-problemy): pasujące findingi nie powodują porażki sprawdzeń (i są oznaczone `known` w `Get Findings` z `include_known=True`). |

Biblioteka ma zasięg `GLOBAL`: jedna instancja na cały przebieg, więc analiza na żywo uruchomiona w *Suite Setup* jest widoczna we wszystkich testach.

## Analiza pliku

```robotframework
*** Test Cases ***
Radio Survives Source Switch
    Switch Source To FM                     # słowo kluczowe z Twojej biblioteki
    Pull Logcat    ${OUTPUT DIR}/logcat.txt
    Analyze Logs    ${OUTPUT DIR}/logcat.txt
    Write Log Report    ${OUTPUT DIR}/logcat-report.html
    Log Should Not Contain Crashes
    Findings Should Not Contain    severity=high    category=audio
```

## Analiza na żywo w trakcie testów

Nagrywanie i analiza trwają przez cały przebieg; każdy test sprawdza tylko to, co wydarzyło się **od jego początku** (`Mark Findings` zapamiętuje liczniki, `since=` porównuje z nimi).

```robotframework
*** Settings ***
Library           ala.robot.AndroidLogAnalyzer
Suite Setup       Start Live Analysis    serial=192.168.1.20:5555    dumpsys=meminfo,cpuinfo    interval=60
Suite Teardown    Stop Live Analysis
Test Setup        Mark Test Start
Test Teardown     Check Device Log

*** Keywords ***
Mark Test Start
    ${mark}=    Mark Findings
    Set Test Variable    ${MARK}    ${mark}

Check Device Log
    Log Should Not Contain Crashes    since=${MARK}
    Findings Should Not Contain    severity=high    since=${MARK}

*** Test Cases ***
Bluetooth Call
    Start Call From Phone
    Finding Count Should Be    0    category=bluetooth    since=${MARK}
```

- Przy kilku urządzeniach (IVI po Wi-Fi i telefon testowy po USB) podaj `serial=`; bez niego biblioteka odmawia wyboru.
- `Stop Live Analysis` zapisuje `report.html` w folderze sesji (`ALA_HOME/sessions/<czas>-robot-<hex>`) i wstawia link do logu Robota. Nagrany `logcat.txt` i zrzuty dumpsys zostają w tym folderze; sesję można otworzyć w UI.
- Sprawdzenia przeliczają findingi na bieżąco (nie czekają na okresową aktualizację), więc problem z ostatniej chwili testu jest już widoczny.
- Czas na urządzeniu może być w innej strefie niż na komputerze stanowiska – nie ma to znaczenia, bo `since=` porównuje liczniki, a nie czas.

## Słowa kluczowe

| Słowo kluczowe | Argumenty | Działanie |
|---|---|---|
| `Analyze Logs` | `*paths` | Analizuje pliki, foldery, archiwa; zwraca liczbę findingów. Zastępuje poprzednią analizę pliku (nie działającą analizę na żywo). |
| `Start Live Analysis` | `serial=None`, `dumpsys=meminfo,cpuinfo`, `interval=60` | Startuje analizę na żywo (tylko odczyt); zwraca folder sesji. `dumpsys=` pusty wyłącza zrzuty. |
| `Stop Live Analysis` | – | Zatrzymuje, zapisuje `report.html`, zwraca jego ścieżkę. Findingi zostają dostępne dla sprawdzeń. |
| `Mark Findings` | – | Zwraca znacznik (słownik `id → licznik`) do `since=`. |
| `Get Findings` | `severity`, `category`, `rule`, `since` | Lista słowników (`id`, `rule_id`, `severity`, `title`, `count`, `process`, `first_ts` …). Z `since` licznik to liczba nowych wystąpień. |
| `Finding Count Should Be` | `expected`, filtry | Porażka, jeśli liczba pasujących findingów ≠ `expected`. |
| `Findings Should Not Contain` | filtry, domyślnie `severity=high` | Porażka, jeśli jakiś finding pasuje; komunikat wymienia je (do 20). |
| `Log Should Not Contain Crashes` | `since` | Porażka przy `crash.java`, `crash.native`, `anr`, `system.watchdog`, `system.framework_restart`. |
| `Write Log Report` | `path`, `anonymize=False` | Raport bieżących findingów: `.html`, `.json`, `.md`, `.xml` (JUnit) dla pliku; `.html` dla analizy na żywo. |
| `Close Log Analysis` | – | Zatrzymuje analizę na żywo i zwalnia dane (np. w *Suite Teardown*, gdy nie potrzeba raportu). |

## Filtry

| Filtr | Znaczenie | Przykład |
|---|---|---|
| `severity` | **minimalna** waga (`high` = `high` i `critical`) | `severity=medium` |
| `category` | dokładna kategoria ([RULES.md](RULES.md#wspólne-pola)); nieznana nazwa to błąd | `category=bluetooth` |
| `rule` | `rule_id`, można użyć `*` i `?` | `rule=car.power.*` |
| `since` | znacznik z `Mark Findings` | `since=${MARK}` |
| `include_known` | domyślnie `False`: znane problemy z `baseline` są pomijane | `include_known=True` |
