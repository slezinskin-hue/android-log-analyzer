# Podręcznik użytkownika

Jak zainstalować i uruchomić Android Log Analyzer, jak analizować pliki i urządzenia na żywo, jak czytać wyniki. Formaty wejścia opisuje [FORMATS.md](FORMATS.md), znaczenie poszczególnych reguł [ANALYZERS.md](ANALYZERS.md).

Spis treści:

1. [Instalacja](#1-instalacja)
2. [Uruchomienie](#2-uruchomienie)
3. [Polecenia CLI](#3-polecenia-cli)
4. [Raporty i CI](#4-raporty-i-ci)
5. [Interfejs w przeglądarce](#5-interfejs-w-przeglądarce)
6. [Język zapytań przeglądarki logów](#6-język-zapytań-przeglądarki-logów)
7. [Tryb na żywo](#7-tryb-na-żywo)
8. [Zmienne środowiskowe](#8-zmienne-środowiskowe)
9. [Rozwiązywanie problemów](#9-rozwiązywanie-problemów)

---

## 1. Instalacja

Wymagania: **Python 3.12+**, **Node.js 22+** (tylko do zbudowania interfejsu), dla trybu na żywo **adb** z Android SDK Platform-Tools.

### Najprościej (Windows): `start.bat`

Dwuklik na `start.bat` w katalogu repozytorium (albo `start.bat` w konsoli):

1. przy pierwszym uruchomieniu tworzy `backend\.venv` (szuka `python`, potem `py`, w wersji co najmniej 3.12) i instaluje pakiet,
2. jeśli nie ma zbudowanego interfejsu, buduje go (`npm ci`, `npm run build`); bez Node.js uruchamia samo API i mówi, co doinstalować,
3. uruchamia `ala serve` i otwiera przeglądarkę na http://127.0.0.1:8000. Okno konsoli to serwer: zamknięcie okna albo Ctrl+C go zatrzymuje.

Po `git pull` pakiet jest instalowany ponownie automatycznie, gdy zmienił się `backend\pyproject.toml` (np. nowa zależność). Interfejs przebudujesz poleceniem `start.bat --rebuild`. Pozostałe argumenty trafiają do `ala serve`, np. `start.bat --port 8080 --no-open --rules D:\ivi-rules`.

**`ala.bat`** uruchamia polecenia z linii poleceń w tym samym środowisku, bez aktywowania `.venv`, i przekazuje kod wyjścia (do skryptów i CI):

```bat
ala analyze logcat.txt -o raport.html
ala compare ok.txt fail.txt --fail-on-new high
ala live --connect 192.168.1.20
```

**`collect.bat`** zbiera logi z urządzenia do folderu `logs\<model>_<data-godzina>` (tylko odczyt, szczegóły: [`collect`](#collect)). Dwuklik wystarczy, gdy podłączone jest jedno urządzenie; przy kilku skrypt pokazuje listę i pyta o numer:

```bat
collect.bat
collect.bat -s 192.168.1.20:5555 --bugreport
collect.bat --analyze
```

### Ręcznie (każdy system)

Backend (z katalogu `backend/`):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -e .                    # albo pip install -e ".[dev]" dla narzędzi deweloperskich
```

Frontend (z katalogu `frontend/`, raz i po każdej zmianie frontendu):

```powershell
npm ci
npm run build                       # wynik w frontend/dist
```

Backend sam znajduje zbudowany interfejs w `frontend/dist`, licząc ścieżkę względem kodu źródłowego (`backend/ala/api/app.py`). Przy instalacji innej niż `pip install -e` (np. pakiet w `site-packages`) wskaż katalog zmienną `ALA_UI_DIR`.

## 2. Uruchomienie

Zalecany sposób to `python -m ala` (z aktywnym `.venv`). Polecenie `ala` działa tak samo, ale na Windows jest to wygenerowany przez pip plik `ala.exe`, który niektóre antywirusy błędnie oznaczają jako podejrzany ([§9](#9-rozwiązywanie-problemów)).

```powershell
python -m ala --help
python -m ala --version             # ala 0.1.0
python -m ala serve                 # UI + API na http://127.0.0.1:8000, otwiera przeglądarkę
python -m ala analyze logcat.txt    # analiza w konsoli
```

Bez argumentów `ala` pokazuje pomoc.

## 3. Polecenia CLI

Definicje: `backend/ala/cli.py`.

| Polecenie | Do czego |
|---|---|
| [`analyze`](#analyze) | analiza plików, lista problemów w konsoli, raport HTML/JSON/Markdown/JUnit, kod wyjścia dla CI |
| [`compare`](#compare) | porównanie dwóch logów: nowe, zniknięte i zmienione problemy, tagi, KPI startu |
| [`anonymize`](#anonymize) | maskowanie danych osobowych w logach przed udostępnieniem |
| [`detect`](#detect) | jaki to plik: rodzaj, format, kodowanie |
| [`devices`](#devices) | urządzenia widoczne dla adb, opcjonalnie `adb connect` |
| [`live`](#live) | analiza podłączonego urządzenia na żywo, w konsoli |
| [`collect`](#collect) | jednorazowe zebranie logów z urządzenia do folderu (logcat, dmesg, getprop, dumpsys, opcjonalnie bugreport) |
| [`serve`](#serve) | lokalny serwer interfejsu i API |
| [`rules list`, `rules test`](#rules) | aktywne reguły YAML; test własnych reguł na przykładowym logu |
| [`testlab import`, `list`, `show`, `compare`](#testlab) | wyniki testów Google (CTS, VTS, CATBox): import, podgląd, porównanie przebiegów |

Opcja globalna: `--version` / `-V` (wypisuje wersję i kończy).

### `analyze`

```text
ala analyze [OPCJE] ŚCIEŻKA...
```

| Argument / opcja | Domyślnie | Opis |
|---|---|---|
| `ŚCIEŻKA...` | wymagane | Pliki, katalogi, archiwa `.zip`/`.gz`. Muszą istnieć (inaczej błąd użycia, kod 2). Kilka plików jest analizowanych jako jedna sesja (np. `logcat.0 … logcat.N`, bugreport + osobne tombstone'y). |
| `--output`, `-o PLIK` | – | Zapisz raport. Format z rozszerzenia (`.html`, `.htm`, `.json`, `.md`, `.xml` = JUnit) albo z `--format`. |
| `--format`, `-f FORMAT` | z rozszerzenia, a bez niego `html` | `html`, `json`, `md` (Markdown) albo `junit`. |
| `--junit PLIK` | – | Dodatkowo zapisz findingi jako JUnit XML ([§4](#raport-junit-xml)); próg porażki z `--fail-on`, domyślnie `high`. |
| `--anonymize` | wyłączone | Zamaskuj dane osobowe w zapisywanych raportach (`-o`, `--junit`), także w liniach dowodu; konsola pokazuje tabelę *Masked*. Zob. [`anonymize`](#anonymize). |
| `--baseline PLIK` | – | Plik [znanych problemów](#znane-problemy): pasujące findingi są oznaczone *known* i nie powodują kodu 1 przy `--fail-on` ani porażki w JUnit (są tam `skipped` z powodem). Wygasłe wpisy (`until`) są pomijane z ostrzeżeniem. |
| `--write-baseline PLIK` | – | Zapisz wszystkie findingi tego logu jako znane problemy (punkt startowy listy; powód: nazwa pliku i data). |
| `--year ROK` | wnioskowany | Rok dla logów bez roku w znacznikach czasu ([FORMATS.md §11.1](FORMATS.md#111-czas-i-rok)). |
| `--db PLIK` | baza w pamięci | Zachowaj sparsowane dane w pliku DuckDB (do własnych zapytań SQL). Plik nie może istnieć (inaczej błąd parametru i kod 2), żeby stare dane nie mieszały się z nowymi. |
| `--fail-on WAGA` | – | Kod wyjścia 1, jeśli jest finding o wadze co najmniej `WAGA` (`critical`, `high`, `medium`, `low`, `info`, wielkość liter bez znaczenia). Nieznana wartość → błąd użycia (kod 2). |
| `--limit N` | 25 | Ile findingów wypisać w konsoli (raport zawiera wszystkie). |
| `--rules ŚCIEŻKA` | – | Dodatkowy plik albo folder reguł YAML (opcję można powtórzyć); działa razem z `ALA_RULES`. Reguła o tym samym `id` zastępuje wbudowaną. Błąd w regułach → kod 2. Format: [RULES.md](RULES.md). |

Wynik w konsoli: tabela *Inputs* (plik, format, liczba sparsowanych linii, notatka) i tabela *Findings* (waga, kategoria, tytuł, licznik). Przykład dla pliku testowego:

```text
> python -m ala analyze tests/fixtures/logcat/threadtime_mixed.txt --year 2026 --fail-on high
Inputs
 File                                       │ Format     │ Lines │ Notes
────────────────────────────────────────────┼────────────┼───────┼───────
 tests\fixtures\logcat\threadtime_mixed.txt │ threadtime │    29 │
Findings (4)
 Severity │ Category │ Finding                                                  │ Count
──────────┼──────────┼──────────────────────────────────────────────────────────┼───────
 high     │ crash    │ Crash com.example.media: FileNotFoundException           │     1
 high     │ anr      │ ANR in com.example.launcher: Input dispatching timed out │     1
 low      │ memory   │ LMK killed cached processes (1 distinct)                 │     1
 info     │ logging  │ logd collapsed 14 repeated lines (chatty)                │     1
> echo $LASTEXITCODE
1
```

Bugreport z osobnymi tombstone'ami i śladem ANR:

```text
> python -m ala analyze tests/fixtures/bugreport -o wynik.json
Inputs
 File                                                 │ Format    │ Lines │ Notes
──────────────────────────────────────────────────────┼───────────┼───────┼──────────────────────────────────────
 tests\fixtures\bugreport\anr_2026-12-10-10-00-30-700 │ traces    │    25 │ ANR traces of com.example.nav
 tests\fixtures\bugreport\bugreport-demo.txt          │ bugreport │    15 │ bugreport: 1 anr, 2 dumpsys, 1 kernel, 2 logcat, 1 other, 1 props
 tests\fixtures\bugreport\tombstone_00                │ tombstone │    17 │ native crash of com.example.audio (SIGSEGV)
 …
Findings (10)
 critical │ native_crash │ Native crash android.hardware.camera.provider@2.7-service: SIGABRT in camera.demo.so (Pipeline::configure(int))
 high     │ anr          │ ANR in com.example.nav: Input dispatching timed out
 high     │ anr          │ Deadlock in com.example.nav: main ↔ TileLoader
 …
JSON report: wynik.json
```

Kolumna *Lines* pokazuje linie sparsowane jako wpisy logu (dla bugreportu: linie sekcji logcata).

### `detect`

```text
ala detect ŚCIEŻKA...
```

Dla każdego wejścia (po rozwinięciu katalogów i archiwów) wypisuje: *File*, *Kind* (`logcat`, `dumpsys`, `bugreport`, `kernel`, `tombstone`, `anr_traces` albo `?`), *Format* (np. `threadtime`, `long`, `meminfo`, `full`, `traces`), *Encoding* i *Confidence* (udział pasujących linii). Przydatne, gdy plik jest raportowany jako `unrecognized file format`. Reguły detekcji: [FORMATS.md §4](FORMATS.md#4-jak-działa-detekcja).

### `devices`

```text
ala devices [--connect HOST[:PORT]]
```

Wypisuje urządzenia z `adb devices -l`: *Serial*, *State* (`device`, `unauthorized`, `offline` …), *Model*, *Transport* (`usb` albo `network`, gdy serial ma postać `host:port`). `--connect` najpierw wykonuje `adb connect HOST[:PORT]` (port domyślny 5555) i wypisuje odpowiedź adb. Gdy adb jest niedostępne albo `connect` się nie uda – komunikat i kod 2.

### `live`

```text
ala live [--serial S] [--connect HOST[:PORT]] [--dumpsys LISTA] [--interval SEK] [--duration SEK]
```

| Opcja | Domyślnie | Opis |
|---|---|---|
| `--serial`, `-s` | jedyne gotowe urządzenie | Serial z `ala devices`. Gdy podłączonych gotowych urządzeń jest kilka, trzeba go podać (narzędzie nigdy nie wybiera urządzenia „po cichu”, jeśli jest wybór). |
| `--connect` | – | Najpierw `adb connect`; jeśli nie podano `--serial`, serialem staje się `HOST:PORT` (port 5555, gdy nie podano). |
| `--dumpsys` | `meminfo,cpuinfo` | Lista usług dumpsys oddzielona przecinkami (np. `meminfo,cpuinfo,activity processes,car_service`); `''` wyłącza zrzuty. Nazwa usługi: litery, cyfry, `_ . -`; po spacji dozwolone są tylko argumenty wybierające zrzut (`processes`, `activities`, `services`, `packages`, `-a` … – pełna lista w [SECURITY_PRIVACY.md §1.2](SECURITY_PRIVACY.md#12-ensure_read_only)), np. `battery unplug` jest odrzucane. |
| `--interval` | 60 | Sekundy między zrzutami dumpsys; minimum 5. |
| `--duration` | do Ctrl+C | Zatrzymaj po tylu sekundach. |
| `--rules ŚCIEŻKA` | – | Dodatkowy plik albo folder reguł YAML (opcję można powtórzyć); działa razem z `ALA_RULES`. Reguła o tym samym `id` zastępuje wbudowaną. Błąd w regułach → kod 2. Format: [RULES.md](RULES.md). |

Przebieg: tworzony jest folder sesji w `ALA_HOME` ([ARCHITECTURE.md §9](ARCHITECTURE.md#9-sesje-i-foldery-sesji-ala_home)), nowe i „urosłe” findingi są wypisywane z godziną, wagą i licznikiem. Po Ctrl+C (albo `--duration`) w folderze sesji powstaje `report.html`, a w konsoli podsumowanie:

```text
Live session 20261210-101500-live-3fa2 on R58M12ABCDE. Press Ctrl+C to stop.
Recording to C:\Users\<użytkownik>\.ala\sessions\20261210-101500-live-3fa2
10:15:07 high     Crash com.example.app: NullPointerException
10:16:40 high     Crash com.example.app: NullPointerException (2x)
Stopped: 48,512 lines, 3 findings, 4 dumpsys snapshots.
HTML report: C:\Users\<użytkownik>\.ala\sessions\20261210-101500-live-3fa2\report.html
```

(Przykład ilustracyjny – format linii zgodny z kodem, wartości przykładowe.)

Sesję nagraną z CLI można później otworzyć w UI (lista *Recent sessions*). Szczegóły trybu na żywo: [§7](#7-tryb-na-żywo).

### `collect`

```text
ala collect [--serial S] [--connect HOST[:PORT]] [--out FOLDER] [--dumpsys LISTA] [--bugreport] [--analyze]
```

Jednorazowo zbiera z urządzenia komplet do analizy, żeby z każdego stanowiska przychodziło to samo. Na Windows: `collect.bat` z tymi samymi opcjami. Wszystkie polecenia przechodzą przez listę dozwolonych poleceń tylko do odczytu ([SECURITY_PRIVACY.md §1.2](SECURITY_PRIVACY.md#12-ensure_read_only)): bez `logcat -c`, `am`, `pm` i restartu.

| Opcja | Domyślnie | Opis |
|---|---|---|
| `--serial`, `-s` | jedyne gotowe urządzenie | Gdy podłączonych jest kilka urządzeń, w konsoli pojawia się ponumerowana lista i pytanie o numer; bez konsoli (skrypt, CI) trzeba podać `--serial`. |
| `--connect` | – | Najpierw `adb connect`, jak w `live`. |
| `--out`, `-o` | `logs\<model>_<RRRRMMDD-GGMMSS>` | Folder docelowy (tworzony). |
| `--dumpsys` | `meminfo,cpuinfo,car_service,audio,thermalservice,bluetooth_manager` | Usługi dumpsys; `none` wyłącza (w PowerShell 5.1 pusty argument `''` znika). Usługi, których nie ma na urządzeniu (np. `car_service` na telefonie), są pomijane. |
| `--bugreport` | wyłączone | Także `adb bugreport` (zwykle 1–3 min). |
| `--analyze` | wyłączone | Od razu analiza i `report.html` w folderze. |

Zawartość folderu:

| Plik | Skąd |
|---|---|
| `logcat.txt` | `logcat -d -b all -v threadtime -v year` (cały bieżący bufor, łącznie z jądrem i `events`) |
| `dmesg.txt` | `dmesg`; na buildach `user` zwykle brak uprawnień – wtedy krok jest pomijany (bufor jądra i tak jest w `logcat.txt`) |
| `getprop.txt` | `getprop` (model, build, strefa czasowa) |
| `dumpsys_<usługa>.txt` | `dumpsys <usługa>`, z nagłówkiem `DUMP OF SERVICE <usługa>:`, żeby `ala analyze` rozpoznał usługę |
| `bugreport.zip` | `adb bugreport` (z `--bugreport`) |
| `collect.json` | urządzenie (model, fingerprint, wersja Androida), lista kroków z rozmiarem, czasem i ewentualnym błędem |

Krok, który się nie udał, jest zapisany w `collect.json` i pominięty, a reszta zbierana dalej. Kod wyjścia 2 oznacza brak urządzenia albo nieudany `logcat`. Na końcu skrypt wypisuje polecenie analizy. Bugreport zawiera już logcat, dmesg i dumpsys, więc analizuje się go osobno (`ala analyze ...\bugreport.zip`), a bez bugreportu cały folder.

### `serve`

```text
ala serve [--host 127.0.0.1] [--port 8000] [--reload] [--open/--no-open] [--rules ŚCIEŻKA]
```

| Opcja | Domyślnie | Opis |
|---|---|---|
| `--host` | `127.0.0.1` | Interfejs sieciowy. Zostaw domyślny: API nie ma uwierzytelniania ([SECURITY_PRIVACY.md](SECURITY_PRIVACY.md#3-praca-lokalna)). |
| `--port` | 8000 | Port. |
| `--reload` | wyłączone | Automatyczny restart po zmianie kodu (dla deweloperów). |
| `--open` / `--no-open` | `--open` | Po ok. 1,5 s otwórz UI w domyślnej przeglądarce. |
| `--rules ŚCIEŻKA` | – | Reguły YAML dla wszystkich sesji otwartych w UI (wgrane pliki i tryb na żywo). Serwer sprawdza je przy starcie i wypisuje ich liczbę. |
| `--baseline PLIK` | `ALA_HOME/known.yaml` | Plik znanych problemów pokazywany i edytowany w UI (*Mark as known*). |

Jeśli frontend nie jest zbudowany, pod `/` serwer zwraca krótką informację, jak go zbudować (`npm run build`) albo uruchomić tryb deweloperski (`npm run dev`, http://localhost:5173). API działa niezależnie od UI.

### `rules`

```text
ala rules list [--rules ŚCIEŻKA]
ala rules test PLIK_REGUŁ LOG... [--year ROK] [--limit N]
```

- **`rules list`**: tabela aktywnych reguł YAML (wbudowane, potem `ALA_RULES`, potem `--rules`): *Id*, *Type*, *Category*, *Severity*, *Output* (`finding`, `timeline:<tor>`), *Source* (`builtin` albo ścieżka pliku).
- **`rules test`**: uruchamia **tylko** reguły z podanego pliku (albo folderu) na logach, bez reguł wbudowanych i bez analizatorów w Pythonie. Wypisuje `N rule(s) are valid.`, tabelę *Inputs*, findingi i tabelę *Per rule* (findingi, wystąpienia, zdarzenia osi czasu). Kody wyjścia: 0 – każda reguła coś znalazła, 1 – któraś nic nie znalazła (`No result from: …`), 2 – błąd w pliku reguł.

Pisanie reguł: [RULES.md](RULES.md).

### `testlab`

```text
ala testlab import ŚCIEŻKA... [--no-analyze]
ala testlab list
ala testlab show PRZEBIEG
ala testlab compare BAZA NOWY [--fail-on-new]
```

Wyniki zestawów testów Google uruchamianych przez Trade Federation (CTS, VTS, CATBox i inne): wszystkie zapisują ten sam `test_result.xml`. Co to za zestawy i jak czytać wynik: [CTS_VTS.md](CTS_VTS.md) oraz zakładka *Learn* w Test Lab.

- **`import`**: przyjmuje zip z wynikami (`android-cts/results/<czas>.zip`), sam `test_result.xml` albo folder `results/<czas>`, a obok folder lub zip z logami (`android-cts/logs/<czas>`). Logi, które wynik przypisuje nieudanym testom (logcat, bugreport), są kopiowane do `ALA_HOME/testruns/<id>/logs/` i analizowane (bez `--no-analyze`). Przy każdym błędzie konsola pokazuje findingi z jego logcata, np. crash albo ANR z chwili błędu. Na końcu wypisuje `Imported as <id>; logs found for X of Y failures.`.
- **`list`**: zaimportowane przebiegi: zestaw, urządzenie, start, liczba zaliczonych i nieudanych testów, ukończone moduły.
- **`show`**: przyjmuje id przebiegu albo plik/zip/folder z wynikiem (wtedy bez importu). Wypisuje zestaw, urządzenie (model, typ builda, fingerprint), liczby (`pass`, `failed`, `ignored`, *not applicable* = `ASSUMPTION_FAILURE`, `incomplete`), tabelę modułów (niedokończone i z błędami na górze, z powodem przerwania) i do 50 błędów z komunikatem.
- **`compare`**: porównuje dwa przebiegi test po teście: *new failure* (zaliczony albo nowy → nieudany), *fixed*, *still failing*, *new test*, *removed*. `--fail-on-new` kończy z kodem 1, gdy jest nowy błąd (regresja w CI).

Kody wyjścia: 0; 1 tylko przy `compare --fail-on-new` z nowymi błędami; 2 przy nierozpoznanym pliku albo nieznanym przebiegu.

**Uruchamianie testów na emulatorze** (wymaga Linuksa; na Windows WSL2 z Ubuntu przygotowanego według [CTS_VTS.md §4.7](CTS_VTS.md#47-przygotowanie-hosta-zrobione-w-t2)):

```text
ala testlab host
ala testlab download cts-14
ala testlab run -m MODUŁ -s SERIAL [--suite cts-14] [-t Klasa#metoda] [--bugreport]
```

- **`host`**: stan hosta Linux: Java, adb, `ADB_SERVER_SOCKET`, urządzenia, emulatory dozwolone jako cel i zainstalowane zestawy (`cts-14`, `catbox-14`). Kod 2, gdy host nie jest gotowy, razem z opisem, czego brakuje.
- **`download`**: pobiera zestaw z dl.google.com do `~/testlab/suites/<id>/` w Linuksie i rozpakowuje go, z postępem w konsoli. CTS 14 to 11,4 GB.
- **`run`**: uruchamia `cts-tradefed run commandAndExit cts -m <moduł> -s <serial> --logcat-on-failure` (polecenie jest wypisane przed startem) i pokazuje wyjście Tradefeda na bieżąco. Na koniec importuje wynik razem z logami błędów, analizuje logi i wypisuje podsumowanie jak `show`. **Tylko emulatory** (`emulator-NNNN`): Tradefed instaluje aplikacje i zmienia ustawienia urządzenia. Inne urządzenie trzeba świadomie dopisać do `ALA_TESTLAB_DEVICES`, nigdy urządzenia ze współdzielonego stanowiska. Na emulatorze `ala_aaos` moduł `CtsGestureTestCases` trwa ok. 45 s (58 testów, w tym wariant `[instant]`).

```text
ala testlab retry PRZEBIEG -s SERIAL [--bugreport]
ala testlab lessons
ala testlab hals -s SERIAL [--car]
```

- **`retry`**: uruchamia ponownie **tylko nieudane testy** przebiegu, po jednym `--include-filter "<abi> <moduł> <Klasa>#<metoda>"` na test (do 200). Nowy przebieg ma zapisane `retry_of`. Konsola pokazuje, które testy przeszły tym razem (**flaky**, czyli niestabilne), które padły znowu (powtarzalne), a które się nie uruchomiły.
- **`lessons`**: lekcje z kolejnymi krokami i informacją, które są zaliczone. Lekcja zalicza się sama, gdy któryś zaimportowany przebieg ją potwierdza (np. przebieg `-m CtsGestureTestCases`). Lekcje bez automatycznego sprawdzenia oznaczasz ręcznie w UI.
- **`hals`**: HAL-e urządzenia (tylko odczyt: `service list` dla AIDL i `lshal --neat` dla HIDL), najpierw samochodowe, z nazwą modułu VTS, który by je testował (według konwencji nazw AOSP). Działa na każdym urządzeniu, także na stanowisku, bo nic nie zmienia.

Wynik z emulatora albo z buildu `userdebug` nie jest wynikiem certyfikacyjnym (CTS wymaga buildu `user`). UI pokazuje to ostrzeżenie przy przebiegu.

### `compare`

```text
ala compare [OPCJE] BAZA NOWY
```

Analizuje dwa logi (każdy może być plikiem, folderem albo archiwum, np. dwa bugreporty) i porównuje wyniki: przebieg OK z przebiegiem z błędem albo stary build z nowym.

| Opcja | Domyślnie | Opis |
|---|---|---|
| `--output`, `-o PLIK` | – | Zapisz porównanie: `.html`, `.json` albo `.md`. |
| `--format`, `-f` | z rozszerzenia | `html`, `json` albo `md`. |
| `--year ROK` | wnioskowany | Rok dla obu logów. |
| `--fail-on-new WAGA` | – | Kod 1, gdy jest **nowy** finding o wadze ≥ `WAGA` albo finding, którego waga **wzrosła** do co najmniej `WAGA`. |
| `--limit N` | 40 | Ile zmian wypisać w konsoli. |
| `--rules`, `--anonymize`, `--baseline` | – | Jak w `analyze`; znane problemy nie są regresją dla `--fail-on-new`. |

Co zawiera wynik:

- **Findingi** dopasowane po `id` (reguła + sygnatura): `new` (tylko w nowym logu), `gone` (tylko w bazowym), `changed` (inna waga albo liczba wystąpień), `same`. Najpierw nowe, potem zmienione, zniknięte, bez zmian; w obrębie grupy po wadze.
- **Tagi**: udział tagu w liniach logu (żeby porównywać logi różnej długości); pokazywane są tagi nowe, zniknięte oraz takie, których udział wzrósł lub spadł co najmniej 3× (przy co najmniej 20 liniach); osobno tagi błędów (E/F), które pojawiły się lub zniknęły.
- **Podsumowanie** obu stron: pliki, build, czas, liczba linii, starty (zakończone), mediana *Screen on after boot*, linie błędów na 1000, liczba findingów; tabela poziomów logu.

Konsola: liczby `new` / `changed` / `gone` / `same`, tabela zmian (status, waga – także `medium → high`, tytuł, liczniki) i do 8 zmian tagów.

Uwaga: sygnatury części reguł zawierają PID (np. `dumpsys.meminfo.growth`), więc ten sam problem w nowym przebiegu może się pokazać jako `gone` + `new`.

### `anonymize`

```text
ala anonymize ŚCIEŻKA... -o WYJŚCIE [--keep RODZAJ]... [--map PLIK]
```

Zamienia dane osobowe na pseudonimy, zachowując resztę logu bez zmian (formaty dalej się parsują). **Ta sama wartość dostaje ten sam pseudonim** w całym przebiegu, także między plikami, więc da się dalej śledzić np. jedno urządzenie Bluetooth.

| Rodzaj (`--keep`) | Co jest wykrywane | Pseudonim |
|---|---|---|
| `mac` | adresy MAC (`:` albo `-`, także przed dwukropkiem `…:56: CONNECTING`); bez `00:00:…` i `ff:ff:…` | `02:00:00:00:00:01` (adres lokalny, kształt MAC zachowany) |
| `ip` | IPv4; bez `0.0.0.0`, `127.*`, `255.*` | adresy dokumentacyjne `192.0.2.1`, … |
| `email` | adresy e-mail | `user1@example.com` |
| `phone` | numery z `+` (np. `+48 000 111 222`) oraz liczby po `number=`, `phone=`, `msisdn=`, `caller=`, `tel:` | same zera i numer kolejny, ta sama długość |
| `imei` | wartości po `imei`, `imsi`, `iccid`, `meid` | cyfry tej samej długości |
| `serial` | `ro.serialno`, `ro.boot.serialno`, `androidboot.serialno`, `serial=`, `serialno=` | `SERIAL000001` |
| `vin` | 17-znakowe numery VIN (wielkie litery bez I, O, Q i cyfry, co najmniej jedna litera i cyfra) | `ANONVIN0000000001` |
| `ssid` | `ssid="…"` | `ssid-1` |
| `location` | `Location[gps lat,lon …`, `lat=`, `lon=`, `lng=` | `0.000000` |

- **WYJŚCIE**: dla jednego pliku – plik; dla kilku plików, folderu albo archiwum – folder, w którym powstaje ta sama struktura (folder wejściowy odtworzony względnie, archiwum `x.zip` jako folder `x/`, `.gz` bez rozszerzenia `.gz`). Pliki binarne są pomijane z komunikatem *Skipped (not text)*. Plik wyjściowy nie może być plikiem wejściowym.
- Wynik zawsze w UTF-8 z końcami linii `\n`.
- `--keep` pozostawia wskazany rodzaj bez zmian (można powtórzyć); nieznana nazwa → kod 2.
- `--map PLIK` zapisuje tabelę *oryginał → pseudonim* (JSON). **Zawiera prawdziwe dane** – nie udostępniaj jej razem z logiem.
- Konsola pokazuje tabelę *Masked* (rodzaj, różnych wartości, zamian).

**Ograniczenia:** wykrywanie opiera się na wzorcach. Nie rozpoznaje imion i nazwisk z kontaktów, nazw urządzeń Bluetooth („Telefon Jana”), nazw kont ani treści wiadomości. Przed udostępnieniem przejrzyj wynik. Więcej: [SECURITY_PRIVACY.md](SECURITY_PRIVACY.md#5-dane-osobowe-w-logach).

## 4. Raporty i CI

### Raport HTML

`-o raport.html` (albo przycisk *HTML report* w UI, albo `report.html` po `ala live`) tworzy **jeden samodzielny plik** (style w środku, bez skryptów i zewnętrznych zasobów), który można dołączyć do zgłoszenia. Zawartość:

- nagłówek: wersja narzędzia, czas wygenerowania, id sesji; karty *Inputs*, *Log entries*, *From*, *To*, *Duration*, *Boots*, *Findings*, *Health score*; liczniki wag; odcisk builda,
- **Findings**: każdy finding jako rozwijany blok (pierwsze 10 o wadze `critical`/`high` są rozwinięte) z opisem, podpowiedzią, liniami dowodu (do 40), powiązanymi findingami (*Related*), regułą, procesem, „last seen” i pierwszym miejscem w pliku,
- **Timeline** (do 300 zdarzeń), **Lines per minute** (wykres wszystkich linii i błędów E/F; przerwy w czasie nie są w skali),
- **Statistics**: poziomy, najczęstsze tagi, tagi błędów (E/F), najbardziej gadatliwe procesy (po 15),
- **Boots** (od–do, liczba wpisów, czy start jest w logu, *Screen on after*, plik:linia), **Inputs** (rodzaj, format, kodowanie, linie: wszystkie, sparsowane, kontynuacje, pominięte, notatki).

Uwaga: raport zawiera fragmenty logu (linie dowodu), więc dotyczą go te same zasady prywatności co samego logu ([SECURITY_PRIVACY.md](SECURITY_PRIVACY.md)).

### Raport JSON

`-o wynik.json` (albo `-f json`). Struktura (taka sama jak `report` w API, plus pole `lines` w findingach):

```json
{
  "tool": {"name": "android-log-analyzer", "version": "0.1.0"},
  "session": {
    "id": "b6a38605faf0", "clock": "wall",
    "start_ts": "2026-12-10 09:59:55.000", "end_ts": "2026-12-10 10:04:00.000",
    "duration": "4 min 05 s", "entries": 20, "boots": 1,
    "device": {"build_fingerprint": "example/demo_ivi/demo:14/…", "manufacturer": "Example",
               "model": "Demo IVI", "android_version": "14", "sdk_int": 34,
               "timezone": "Europe/Warsaw", "kernel_version": "Linux version 5.15.0-example …"}
  },
  "inputs": [{"path": "…/bugreport-demo.txt", "kind": "bugreport", "format": "bugreport",
              "encoding": "utf-8", "size_bytes": 6302, "lines_total": 106, "lines_parsed": 15,
              "lines_continuation": 0, "lines_skipped": 4,
              "note": "bugreport: 1 anr, 2 dumpsys, 1 kernel, 2 logcat, 1 other, 1 props"}],
  "boots": [{"boot_id": 0, "started_in_log": true, "start_ts": "…", "end_ts": "…", "entries": 20,
             "enable_screen_ms": 25000, "boot_completed": false, "source_file": "…", "first_line": 21}],
  "summary": {"findings": 10, "by_severity": {"critical": 1, "high": 5, "medium": 2, "low": 2}},
  "findings": [{
    "id": "anr:com.example.nav|Input dispatching timed out", "rule_id": "anr",
    "category": "anr", "severity": "high", "title": "ANR in com.example.nav: Input dispatching timed out",
    "description": "Process: com.example.nav (PID 1600)\n…", "hint": "The main thread is blocked on a lock …",
    "signature": "com.example.nav|Input dispatching timed out", "count": 1, "process": "com.example.nav",
    "first_ts_ns": 1796896830600000000, "last_ts_ns": 1796896830600000000,
    "first_ts": "2026-12-10 10:00:30.600", "last_ts": "2026-12-10 10:00:30.600",
    "evidence": [{"source_file": "…/bugreport-demo.txt", "start_line": 30, "end_line": 32}],
    "related": ["anr.deadlock:com.example.nav|TileLoader|main", "memory.lmk:*|cached"],
    "lines": ["     30  12-10 10:00:30.600   800   833 E ActivityManager: ANR in com.example.nav …", "…"]
  }],
  "stats": {"levels": {"info": 13, "warn": 1, "error": 5, "fatal": 1},
            "top_tags": [["ActivityManager", 4]], "top_error_tags": [], "top_processes": []},
  "timeline": [{"ts": "2026-12-10 09:59:55.000", "ts_ns": 1796896795000000000, "lane": "boot",
                "kind": "boot_start", "label": "Boot #0", "finding_id": null}]
}
```

`ts_ns` to nanosekundy, ale zegar urządzenia jest w nich zapisany „jak UTC”, bez konwersji strefy ([FORMATS.md §11.1](FORMATS.md#111-czas-i-rok)). `id` findingu (`rule_id:signature`) jest stabilny między uruchomieniami na tym samym logu, więc nadaje się do porównań i list wyjątków w CI.

Nieznane rozszerzenie pliku wyjściowego (np. `-o raport.txt`) jest odrzucane **przed** analizą jako błąd parametru `unknown report format 'txt': use .html, .json, .md or .xml (or --format)`, z kodem wyjścia 2 – podaj obsługiwane rozszerzenie albo `--format`.

### Raport Markdown

`-o raport.md` (albo `-f md`): nagłówek z plikami, liczbą linii, czasem, startami i buildem, liczniki wag, potem każdy finding jako sekcja `### [HIGH] Tytuł` z regułą, kategorią, licznikiem, procesem i czasem, opisem (wieloliniowy w bloku kodu), podpowiedzią (cytat) i do 20 linii dowodu w bloku kodu. Nadaje się do wklejenia w opis PR, wiki albo zgłoszenie (GitHub, GitLab, Jira Cloud).

### Raport JUnit XML

`--junit wynik.xml` (albo `-o wynik.xml`, `-f junit`): findingi jako przypadki testowe, które Jenkins (*Publish JUnit test result report*), GitLab i GitHub Actions pokazują w wynikach testów.

- jeden `testsuite` o nazwie z plikami wejściowymi; właściwości `fail_at`, `entries`, `build`,
- każdy finding to `testcase` (`classname="ala.<kategoria>"`, `name="[waga] tytuł"`); findingi o wadze ≥ progu mają `<failure>` (`type` = `rule_id`, treść: reguła, licznik, opis, podpowiedź, do 40 linii logu), pozostałe przechodzą (szczegóły w `<system-out>`),
- próg to `--fail-on`, a bez niego `high`; bez findingów suite ma jeden przechodzący przypadek *no problems found*,
- znaki sterujące z logów (np. kody ANSI) są zastępowane `�`, żeby XML był poprawny.

### Znane problemy

Na prawdziwym IVI część problemów jest znana i czeka na poprawkę. Żeby nie psuły wyniku w CI, zapisz je w pliku znanych problemów (YAML) i podawaj go przez `--baseline`:

```yaml
known:
  - id: "crash.java:com.example.media|java.lang.IllegalStateException|…"   # dokładny finding (id z raportu JSON)
    reason: "BUG-123, poprawka w buildzie 42"
    until: 2027-01-31                       # opcjonalnie: po tej dacie wpis przestaje działać
  - rule: "bt.profile_disconnects"          # cała reguła (można użyć * i ?)
    reason: "telefon X zrywa HFP, BUG-77"
  - rule: "selinux.*"
    title: "*vendor_file*"                  # opcjonalnie zawężenie po tytule …
    process: "com.example.*"                # … i po procesie
    reason: "polityka dostawcy w przygotowaniu"
```

- **Co robi:** pasujący finding **nie znika** z raportu, tylko dostaje oznaczenie *known* (z powodem). Nie liczy się do `--fail-on`, w JUnit jest `skipped` zamiast `failure`, nie jest regresją w `compare --fail-on-new`, a w Robot Framework nie przerywa testu (chyba że `include_known=True`). Health score liczy wszystkie findingi, także znane.
- **Start listy:** `ala analyze log_referencyjny.txt --write-baseline known.yaml` zapisuje wszystkie obecne findingi z ich `id`; potem przejrzyj plik i zostaw tylko to, co naprawdę jest znane.
- **W UI:** karta findingu ma przycisk **Mark as known** (pyta o powód) i **Unmark known**; plakietka *known* przy tytule, przełącznik *Hide known* nad listą. Zmiany trafiają do pliku `ALA_HOME/known.yaml` (albo z `ala serve --baseline PLIK`). Wpisy z `rule` (wzorce) zmienia się tylko w pliku.
- Błąd w pliku (zły YAML, brak `reason`, nieznany klucz, zła data) kończy polecenie kodem 2 z komunikatem wskazującym wpis.

### Zgłoszenie do Jiry

W UI karta findingu ma przyciski **Copy for Jira** (wiki markup Jira Server / Data Center: `h3.`, `{noformat}` z liniami logu, znaki `{ } [ ] |` escapowane) i **Copy as Markdown** (Jira Cloud, GitHub, GitLab). Tekst trafia do schowka; ten sam tekst daje API `GET /api/sessions/{id}/export?finding=…&format=jira|markdown` ([API.md](API.md#get-apisessionssession_idexport)). Narzędzie niczego nie wysyła do Jiry samo.

### Kody wyjścia

| Kod | Kiedy |
|---|---|
| 0 | Analiza się udała i (jeśli podano `--fail-on`) nie ma findingów o wadze ≥ progu. |
| 1 | `--fail-on`: jest finding o wadze ≥ progu (`EXIT_FINDINGS`); `compare --fail-on-new`: nowy albo cięższy finding ≥ progu; `rules test`: któraś reguła nic nie znalazła. Również nieobsłużony wyjątek. |
| 2 | Żadne wejście nie zostało rozpoznane (`None of the inputs is a log file this tool understands.`, `EXIT_NO_INPUT`); błąd adb w `devices`/`live` (brak adb, brak urządzenia, kilka urządzeń bez `--serial`, nieudany `connect`); błąd użycia (nieistniejąca ścieżka, zła wartość opcji – zwraca Typer/Click). |

### Użycie w CI

```bash
# Jenkins / GitHub Actions: zbierz log po teście i przerwij przy problemach high lub gorszych
adb -s "$SERIAL" logcat -d -b all -v threadtime -v year > logcat.txt
python -m ala analyze logcat.txt --fail-on high -o ala-report.html --junit ala-junit.xml
# kod 1 → są findingi >= high; kod 2 → plik nierozpoznany; raport HTML jako artefakt buildu,
# JUnit XML do wyników testów (Jenkins: junit 'ala-junit.xml')

# regresja względem przebiegu referencyjnego
python -m ala compare reference/logcat.txt logcat.txt --fail-on-new high -o ala-diff.html
```

- Raport jest zapisywany przed sprawdzeniem `--fail-on`, więc jest dostępny także przy kodzie 1.
- Do automatycznych porównań używaj raportu JSON i pól `rule_id`, `severity`, `id` albo `ala compare`.
- Raporty, które opuszczają firmę, generuj z `--anonymize`.
- Testy w Robot Framework mogą sprawdzać logi same, także na żywo w trakcie każdego testu: [ROBOT_FRAMEWORK.md](ROBOT_FRAMEWORK.md).

## 5. Interfejs w przeglądarce

Uruchom `python -m ala serve` i otwórz http://127.0.0.1:8000. Plakietka w prawym górnym rogu pokazuje stan backendu (*Backend 0.1.0*, *Connecting to backend…* albo *Backend unavailable — run ala serve*).

### Ekran startowy

| Panel | Działanie |
|---|---|
| **Open log file** | Przeciągnij pliki albo kliknij, by wybrać (`.txt`, `.log`, `.gz`, `.zip`; kilka plików naraz, np. `logcat.0 … logcat.N`, analizowane razem). Pliki są kopiowane do folderu sesji i analizowane w tle; od razu otwiera się widok sesji. |
| **Live device** | Lista urządzeń z `adb devices` (przycisk *Refresh*); niegotowe (np. `unauthorized`) są wyszarzone ze stanem. Pole *Wi-Fi: IP address[:port]* + *Connect* wykonuje `adb connect`. *dumpsys snapshots* (domyślnie `meminfo, cpuinfo`) i *every* (30 s, 1, 2, 5, 10 min). *Start live analysis* zaczyna sesję. Gdy jest dokładnie jedno gotowe urządzenie, jest wybrane automatycznie. |
| **Recent sessions** | Do 20 ostatnich sesji (z pamięci serwera i z dysku): id, źródło (pliki albo model + serial), stan, liczba linii, findingów. Kliknięcie otwiera sesję. Pod listą formularz **Compare two sessions**: wybierz sesję bazową i nową (zakończone: `ready` albo `stopped`) i kliknij *Compare* ([porównanie](#porównanie-sesji)). |

### Widok sesji

Nagłówek: tytuł (nazwy plików albo model i serial), rodzaj (*File analysis* / *Live session*), stan, liczba linii, dla sesji na żywo linie/s, liczba findingów, przycisk *Stop* (aktywna sesja na żywo), *HTML report* (otwiera raport w nowej karcie) i *Anonymized report* (ten sam raport z zamaskowanymi danymi osobowymi, zob. [`anonymize`](#anonymize)). Aktywne sesje są odpytywane co sekundę; raport odświeża się, gdy zmieni się jego wersja. Adres zakładki ma postać `#/session/<id>/<zakładka>`, więc można go zapisać.

| Zakładka | Zawartość |
|---|---|
| **Overview** | Karty (*Log entries*, *From*, *To*, *Duration*, *Boots*, *Findings*, *Health score* – podpowiedź po najechaniu mówi, które kategorie kosztowały najwięcej punktów), liczniki wag, urządzenie (producent, model, Android, strefa czasowa, jądro, build). Dla sesji na żywo: stan, linie, usługi dumpsys i interwał, liczba zrzutów i ponownych połączeń, folder nagrania. Wykres *Lines per minute*; gdy są co najmniej 2 zrzuty: *Free RAM over time*, *Biggest processes over time* (6 procesów o najwyższym szczycie), *CPU over time*. Tabele *Top tags*, *Top error tags (E/F)*, *Chattiest processes*, *Levels*, *Boots*, *Inputs*. |
| **Findings** | Przyciski wag (włącz/wyłącz), filtr tekstowy (tytuł, kategoria, proces, reguła). Karta findingu: opis, podpowiedź, linie dowodu (pierwsze 3 zakresy), *Related* (klik przenosi do powiązanego findingu), reguła, proces, *last seen*, **Copy for Jira** / **Copy as Markdown** – kopiuje finding z liniami logu do schowka ([§4](#zgłoszenie-do-jiry)), **Show in log** – przechodzi do zakładki *Log* i podświetla pierwszą linię dowodu. Pierwsze 3 findingi `critical`/`high` są rozwinięte. |
| **Timeline** | Tory *Boot & clock*, *System*, *Crashes & ANRs*, *Processes*, *Memory*, a z reguł YAML także *Power*, *Car*, *Bluetooth*, *Audio*, *Network*, *Thermal* i tory własnych reguł (przyciski ukrywają tory). Kropki na osi; większe dla findingów `critical`/`high`; klik przenosi do findingu. Gdy zakres czasu przekracza 2 dni (skoki zegara), kropki są rozmieszczone po kolejności, nie po czasie (z informacją pod osią). Tabela zdarzeń (do 1000). |
| **Log** | Wirtualizowana przeglądarka (płynna przy milionach linii, strony po 200 wierszy pobierane w miarę przewijania): numer linii, czas, PID, TID, poziom, tag, treść; podpowiedź z nazwą procesu po najechaniu. Lista poziomów (*All levels*, *Debug+*, *Info+*, *Warning+*, *Error+*) i pole zapytania ([§6](#6-język-zapytań-przeglądarki-logów)); filtr działa po 300 ms bez pisania. W sesji na żywo opcja *Follow* (przewijanie na koniec; wyłącza się po przewinięciu w górę). Niedostępna, dopóki analiza pliku trwa. |
| **dumpsys** (na żywo) / **Sections** (pliki) | Widoczna dla sesji na żywo i dla sesji z sekcjami (dumpsys, sekcje bugreportu, tombstone'y, ślady ANR). Lista sekcji (najnowsze na górze, plakietka *parsed* dla sparsowanych, nieudane zrzuty jako *failed*). Widok *Summary* dla meminfo (RAM, ZRAM, procesy, grupy OOM i kategorie), cpuinfo (load, CPU, I/O wait, procesy), gfxinfo (klatki, % zacinających się, percentyle), package (wersje, SDK, instalator; pakiety systemowe opcjonalnie), activity (wznowiona aktywność, fokus, lista LRU), thermalservice (status termiczny, czujniki, chłodzenie), bluetooth_manager (stan, liczba crashy, BLE, sparowane urządzenia – tylko liczba, *Enable log*), car_service (stan zasilania, garage mode, stan jazdy, użytkownik), audio (stos audio focus, tryb dzwonka, głośność i wyciszenie strumieni). Widok *Raw* z filtrem linii. |

### Porównanie sesji

Adres `#/compare/<bazowa>/<nowa>` (formularz pod *Recent sessions*). To samo porównanie co [`ala compare`](#compare), dla dowolnych sesji: wgranych plików, nagrań na żywo i sesji otwartych ponownie z dysku.

- tabela obu stron: pliki, build, liczba linii, czas trwania, starty (zakończone), mediana *Screen on after boot*, linie błędów na 1000, findingi, **health score**; nazwy sesji prowadzą do ich widoków,
- przyciski statusów `new` / `changed` / `gone` / `same` (domyślnie ukryte `same`) filtrują tabelę findingów (waga, także `medium → high`, tytuł, reguła, kategoria, liczniki),
- tabela *Tags that changed*, przycisk *HTML comparison* (ten sam raport co `ala compare -o x.html`).

### Test Lab

Link *Test Lab* w nagłówku (`#/testlab`). Wyniki zestawów testów Google (CTS, VTS, CATBox), te same co w [`ala testlab`](#testlab).

- **Lessons**: 7 lekcji (pierwszy moduł, jeden test, API samochodowe, czytanie błędu, retry i testy niestabilne, porównanie, co testowałby VTS) z paskiem postępu. Każda lekcja ma kroki i listę „Look for”. Przycisk *Put … into the run form* wpisuje moduł (i test) do formularza. Zaliczone lekcje linkują do przebiegu, który je potwierdził. Lekcje bez automatycznego sprawdzenia mają *Mark as done*.
- **Run tests on an emulator**: stan hosta Linux (WSL), emulatory (inne urządzenia są wymienione, ale nie da się ich wybrać), zestawy z przyciskiem *Download* (z potwierdzeniem rozmiaru) i formularz *New run*: zestaw, emulator, moduł (z podpowiedziami: `CtsGestureTestCases`, `CtsCarTestCases`, `CtsCarBuiltinApiTestCases`, `CtsUtilTestCases`), opcjonalnie jeden test i bugreport przy błędach. Pod formularzem widać polecenie, które zostanie wykonane. Przycisk *Run on <serial>* otwiera widok zadania (`#/testlab/job/<id>`): etapy (*starting → preconditions → installing → running → collecting → reporting → importing → imported*), postęp pobierania, wyjście Tradefeda na żywo (*follow*), *Stop*, a na końcu link do zaimportowanego przebiegu i do logów błędów w analizatorze. Pod formularzem jest **HALs of the device**: wybór urządzenia, *Show HALs* i tabela HAL-i z nazwą modułu VTS (domyślnie tylko samochodowe).
- W widoku przebiegu z błędami przycisk **Retry failed tests on <emulator>** ponawia tylko nieudane testy. Widok zadania pokazuje wtedy, które z nich są niestabilne (*flaky*), a które padły znowu. Przebieg z retry ma wiersz *Retry of* z linkiem do porównania z oryginałem: *fixed* oznacza test niestabilny.
- **Import a test run**: przeciągnij zip z wynikami (`results/<czas>.zip`) albo `test_result.xml` i, opcjonalnie, folder `logs/<czas>` spakowany do zip. Logi nieudanych testów są analizowane w tle.
- **Imported runs**: lista przebiegów (zestaw i polecenie, urządzenie, start, zaliczone i nieudane) oraz formularz **Compare two runs**.
- **Learn**: czym są CTS, CTS Verifier, VTS, CATBox i GTS, jak przebiega uruchomienie w Trade Federation, statusy wyników, jak czytać wynik, polecenia konsoli i ćwiczenia.
- **Widok przebiegu** (`#/testlab/run/<id>`): wynik, urządzenie (model, typ builda, fingerprint), polecenie, czas, link do sesji z logami błędów; ostrzeżenie, gdy build nie jest `user`. Tabela modułów (domyślnie tylko z błędami albo nieukończone, z powodem przerwania). Karta każdego nieudanego testu: komunikat, **findingi z logów w chwili błędu** (np. crash z logcata, prowadzą do sesji w analizatorze), stack trace i logi zapisane przez Tradefed (z informacją, czy zostały zaimportowane).
- **Porównanie** (`#/testlab/compare/<bazowy>/<nowy>`): zestaw, build i wynik obu przebiegów, przyciski zmian (*new failure*, *fixed*, *still failing*, *new test*, *removed*) i tabela testów.

### Health score

Jedna liczba 0–100 na pierwszy rzut oka: w *Overview*, w raportach (HTML, Markdown, właściwość `health_score` w JUnit, pole `health` w JSON), w konsoli `ala analyze` (*Health score: 65/100 (poor) · most points lost: crash -10, anr -10, selinux -4*) i w porównaniach.

- każdy **różny** finding kosztuje punkty według wagi: `critical` 25, `high` 10, `medium` 4, `low` 1, `info` 0; powtórzenia tego samego problemu dokładają do drugie tyle (logarytmicznie, pełne podwojenie przy 10 wystąpieniach),
- wynik to `100 × e^(−punkty/60)`: jeden `medium` daje ok. 94, jeden `high` ok. 85, jeden `critical` ok. 66; wynik nigdy nie spada do zera, więc dwa złe logi da się porównać,
- ocena: `good` ≥ 90, `fair` ≥ 70, `poor` ≥ 40, `bad` poniżej,
- to podsumowanie do triażu i porównań, nie werdykt: jeden krytyczny crash jest ważny także przy wyniku `fair`.

## 6. Język zapytań przeglądarki logów

Kod: `backend/ala/query.py` (kompilacja do SQL `WHERE` z parametrami – wartości nigdy nie są wklejane do SQL).

**Zasady ogólne:**

- Wyrażenie to ciąg **termów oddzielonych spacjami, łączonych przez AND**. Nie ma OR ani nawiasów (alternatywę można zapisać wyrażeniem regularnym).
- `-` przed termem neguje go (`-tag:chatty`). Myślnik, po którym jest spacja, nie neguje.
- Wartości ze spacjami w cudzysłowie: `tag:"Bt Stack"`.
- Pole bez wartości (np. `tag:`) i niezamknięty cudzysłów lub `/` to błąd (komunikat pod polem filtra; w API kod 400).
- Puste zapytanie = wszystkie linie.

**Pola:**

| Pole (aliasy) | Kolumna | Operatory | Znaczenie |
|---|---|---|---|
| `level` (`lvl`) | `level` | `:` `=` `!=` `>` `>=` `<` `<=` | `level:E` = E i wyżej (`:` oznacza `>=`). Wartości: `V`/`verbose`, `D`/`debug`, `I`/`info`, `W`/`warn`/`warning`, `E`/`error`, `F`/`fatal`, `A`/`assert`. `level=D` = dokładnie D. |
| `tag` | `tag` | `:` `=` `!=` | Dokładny tag, bez rozróżniania wielkości liter. Wildcardy: `*` (dowolny ciąg), `?` (jeden znak): `tag:Bt*`, `tag:?udio*`. |
| `proc` (`process`) | `process` | `:` `=` `!=` | Nazwa procesu (z normalizacji PID → proces), jak `tag`, z wildcardami: `proc:com.example.*`. |
| `pid`, `tid` | `pid`, `tid` | `:` `=` `!=` `>` `>=` `<` `<=` | Liczba: `pid:1234`, `pid>1000`. |
| `boot` | `boot_id` | jak `pid` | Numer segmentu bootu (od 0): `boot:1`. |
| `buffer` | `buffer` | `:` `=` `!=` | Dokładnie (z rozróżnianiem wielkości liter): `buffer:crash`, `buffer:events`, `buffer:kernel`; linie sekcji dumpsys mają `dumpsys`. |
| `uid` | `uid` | `:` `=` `!=` | Dokładnie: `uid:u0_a51`, `uid:1000`. |
| `msg` (`message`) | `message` | `:` `=` `!=` | Treść **zawiera** tekst (bez rozróżniania wielkości liter): `msg:timeout`. |

Operatory porównania (`>`, `<` …) działają tylko dla `level`, `pid`, `tid`, `boot`; dla innych pól to błąd (`'>' only works with level, pid, tid and boot`). Nazwy pól nie rozróżniają wielkości liter. Słowo z dwukropkiem, którego część przed dwukropkiem nie jest nazwą pola (np. `http://host`), jest traktowane jak zwykły tekst.

**Tekst i wyrażenia regularne:**

| Term | Znaczenie |
|---|---|
| `timeout` | treść **lub tag** zawiera słowo (bez rozróżniania wielkości liter) |
| `"connection lost"` | treść lub tag zawiera frazę |
| `/fail(ed\|ure)/` | wyrażenie regularne na **treści** (`regexp_matches` w DuckDB) |

Wyrażenia regularne:

- rozróżniają wielkość liter; dla braku rozróżniania użyj `(?i)`: `/(?i)bluetooth/`,
- są wykonywane przez DuckDB (składnia RE2), a sprawdzane wcześniej składnią Pythona – konstrukcje, których RE2 nie zna (lookahead `(?=…)`, lookbehind, odwołania wsteczne `\1`), dają komunikat `cannot run this filter: …` (HTTP 400),
- `/` wewnątrz wyrażenia trzeba poprzedzić `\`.

**Wartości puste (NULL):** term na polu, którego wiersz nie ma (np. `pid:5` dla linii jądra bez PID-u), jest fałszywy, a jego negacja (`-pid:5`) – prawdziwa.

**Przykłady:**

```text
level:E                                   błędy i fatale
level:W tag:Bt* -tag:chatty               ostrzeżenia i wyżej z tagów Bt*, bez chatty
proc:com.example.* "timeout"              linie procesów com.example.* z frazą timeout
pid:1234 level>=I                         jeden proces, Info i wyżej
boot:1 tag:ActivityManager /ANR in/       ANR-y w drugim boocie
buffer:events tag:am_*                    zdarzenia ActivityManagera
-tag:chatty -tag:"Bt Stack" /(?i)disconnect(ed)?/
```

Lista poziomów nad polem jest doklejana do zapytania jako `level:<litera>`.

## 7. Tryb na żywo

### Zasada działania

Narzędzie wykonuje **tylko polecenia odczytu** (lista w kodzie i testach, [SECURITY_PRIVACY.md](SECURITY_PRIVACY.md#1-gwarancja-tylko-odczyt-dla-adb)):

1. `adb -s <serial> shell getprop` na starcie (model, wersja, strefa czasowa → `getprop.txt`),
2. `adb -s <serial> logcat -b all -v threadtime -v year` – strumień wszystkich buforów z rokiem w czasie (bez czyszczenia bufora),
3. co `--interval` sekund `adb -s <serial> shell dumpsys <usługa>` dla każdej usługi z listy.

Strumień jest zapisywany do `logcat.txt`, analizowany tymi samymi analizatorami co pliki, a findingi są przeliczane co ok. 2 s. Na początku sesji logcat odtwarza zawartość bufora urządzenia, więc pierwsze findingi mogą dotyczyć zdarzeń sprzed startu sesji. Gdy połączenie się zerwie (reboot, utrata Wi-Fi), sesja ponawia połączenie co 2 s, zaznacza przerwę (licznik *reconnect(s)* w *Overview*) i pomija linie bufora, które już zapisała. Restart urządzenia jest wykrywany jak w plikach (`boot.reboot`).

Czas w logu to czas urządzenia (zegar IVI i komputera mogą się różnić); strefa urządzenia jest pokazywana w *Overview*. Zrzuty dumpsys mają czas komputera.

W trybie na żywo nie są pobierane tombstone'y, ślady ANR ani dmesg; crashe natywne i ANR-y są widoczne tak, jak opisuje je logcat (z `DEBUG`/`libc` i `ActivityManager`). Pełniejszy obraz daje później `adb bugreport` przeanalizowany jako plik.

### Telefon przez USB

1. Na telefonie: *Opcje programisty* → *Debugowanie USB*.
2. Podłącz kabel, zaakceptuj na telefonie okno „Zezwolić na debugowanie USB?” (odcisk klucza komputera).
3. Sprawdź: `python -m ala devices` → stan `device`.
4. Start: `python -m ala live` (jedno urządzenie) albo `python -m ala live -s <serial>`, ewentualnie w UI *Live device* → *Start live analysis*.

### IVI (head unit) przez Wi-Fi adb

```powershell
python -m ala devices --connect 192.168.1.20              # adb connect 192.168.1.20:5555, potem lista
python -m ala live --connect 192.168.1.20 --dumpsys "meminfo,cpuinfo,car_service" --interval 120
python -m ala live -s 192.168.1.20:5555                    # gdy już połączone
```

- Adres: `HOST` albo `HOST:PORT` (litery, cyfry, `. _ -`, port do 5 cyfr); bez portu dopisywane jest `:5555`.
- Urządzenie musi nasłuchiwać adb po TCP (na IVI zwykle skonfigurowane w obrazie deweloperskim; na telefonie np. `adb tcpip 5555` przez USB albo *Debugowanie bezprzewodowe* z parowaniem w Android 11+ – parowania narzędzie nie wykonuje, zrób je ręcznie `adb pair`).
- `adb connect` zmienia tylko stan adb na komputerze, nie urządzenia.
- Przy stanowisku często podłączony jest też telefon (np. do testów BT): wtedy podaj `--serial`, bo przy kilku urządzeniach narzędzie odmówi wyboru.
- Długie sesje: rozsądny interwał dumpsys to 60–300 s; każdy zrzut to osobne wywołanie dumpsys na urządzeniu. Trendy pamięci (`dumpsys.meminfo.growth`) wymagają co najmniej 3 zrzutów `meminfo`.

### Co zostaje po sesji

Folder `ALA_HOME/sessions/<id>`: `logcat.txt`, `getprop.txt`, `dumpsys/*.txt`, `session.duckdb`, `meta.json` (po zatrzymaniu), `report.html` (tylko z CLI). Sesję można otworzyć w UI po restarcie serwera (stan `stopped`, raport z chwili zatrzymania), a nagrany `logcat.txt` przeanalizować jak plik (`ala analyze …/logcat.txt`). Jeśli serwer zostanie przerwany bez zatrzymania sesji, `meta.json` nie powstanie i sesja nie pojawi się na liście (ale `logcat.txt` zostaje).

## 8. Zmienne środowiskowe

| Zmienna | Domyślnie | Znaczenie |
|---|---|---|
| `ALA_HOME` | `~/.ala` (Windows: `%USERPROFILE%\.ala`) | Katalog danych; sesje w `ALA_HOME/sessions/`. Katalog jest tworzony automatycznie. |
| `ALA_ADB` | `adb` z `PATH` | Pełna ścieżka do adb (np. `C:\Android\platform-tools\adb.exe`). Może też wskazywać skrypt, który udaje adb (testy ręczne bez urządzenia). |
| `ALA_BASELINE` | `ALA_HOME/known.yaml` | Plik znanych problemów dla UI i API (ustawia go `ala serve --baseline`). CLI używa tylko pliku z `--baseline`. |
| `ALA_RULES` | – | Pliki lub foldery z własnymi regułami YAML, oddzielone `;` (Windows) albo `:` (Linux/macOS). Czytane przez `analyze`, `live`, `serve` i UI; `--rules` dopisuje się na końcu. Dobre miejsce na prywatne reguły projektu, trzymane poza repozytorium. |
| `ALA_UI_DIR` | `frontend/dist` w repozytorium | Katalog ze zbudowanym frontendem (musi zawierać `index.html`); bez niego API działa, a pod `/` jest strona z instrukcją. |

## 9. Rozwiązywanie problemów

| Objaw | Przyczyna i rozwiązanie |
|---|---|
| Antywirus (np. Norton) blokuje albo usuwa `.venv\Scripts\ala.exe` | To launcher wygenerowany przez pip, fałszywy alarm. Używaj `python -m ala …` (działa identycznie). |
| `adb not found: install Android platform-tools or add adb to PATH` | Zainstaluj Android SDK Platform-Tools i dodaj do `PATH` albo ustaw `ALA_ADB`. W UI ten sam komunikat pojawia się w panelu *Live device*. |
| Urządzenie ma stan `unauthorized` | Odblokuj ekran i zaakceptuj okno debugowania USB. Jeśli okna nie ma: odłącz kabel, *Opcje programisty* → *Unieważnij autoryzacje debugowania USB*, podłącz ponownie. Na liście w UI takie urządzenie jest wyszarzone. |
| Stan `offline` | Zrestartuj adb (`adb kill-server`, potem `adb devices`) i sprawdź kabel/połączenie Wi-Fi. |
| `several devices connected (…): choose one with --serial` | Podaj `--serial` (z `ala devices`). |
| `no device connected (see 'ala devices')` | Brak urządzenia w stanie `device`. |
| `invalid address '…' (expected host or host:port)` | Adres dla `--connect` zawiera niedozwolone znaki. |
| Sesja na żywo stale w stanie `reconnecting` z komunikatem `logcat ended without output…` | Urządzenie odłączyło się albo straciło autoryzację w trakcie sesji (start sesji z niegotowym urządzeniem jest odrzucany od razu). Sprawdź `ala devices`, kabel / Wi-Fi i okno debugowania USB. |
| `invalid dumpsys service '…'` / `dumpsys interval must be at least 5 s` | Nazwa usługi z niedozwolonymi znakami (`;`, `$`, `|` itd.) albo interwał < 5 s. |
| Zrzut dumpsys oznaczony *failed* | Usługa nie istnieje na urządzeniu albo dumpsys trwał > 120 s; komunikat jest w podpowiedzi przy pozycji. |
| Plik ma notatkę `unrecognized file format`, a `ala analyze` kończy się kodem 2 | Sprawdź `ala detect plik`. Typowe przyczyny: format `-v raw`, plik z ucięciem/obcym nagłówkiem na początku (> 40% linii nie pasuje do formatu), pojedyncza usługa dumpsys bez znanej sygnatury, plik binarny. Zob. [FORMATS.md §4](FORMATS.md#4-jak-działa-detekcja). |
| `…: rule <id>: …` przy starcie `analyze`, `live`, `serve` (kod 2) | Błąd w pliku reguł z `--rules` albo `ALA_RULES`: komunikat podaje plik, regułę i pole. Sprawdź plik poleceniem `ala rules test`. |
| Wbudowana reguła daje w Twoim projekcie fałszywe alarmy | Wyłącz ją albo nadpisz we własnym pliku reguł (`- {id: <rule_id>, enabled: false}` albo reguła z tym samym `id`), [RULES.md](RULES.md#skąd-biorą-się-reguły). |
| Daty w złym roku | Log bez roku: rok jest wnioskowany z daty modyfikacji pliku (dla plików z UI – z dnia przesłania). Użyj `--year` w CLI albo zbieraj logi z `-v year`. |
| Oś czasu ułożona „po kolejności”, a nie po czasie | W logu są skoki zegara > 2 dni (RTC z 1970/2000); zob. finding `clock.jump`. |
| Wykresy *Lines per minute* puste | Log bez znaczników czasu (`brief`, `tag`, `process`, zwykły `dmesg`). |
| `cannot run this filter: …` przy filtrze z `/…/` | Wyrażenie używa konstrukcji nieobsługiwanej przez RE2 (lookahead, odwołania wsteczne) – uprość je. |
| `The backend is not running. Start it with python -m ala serve.` | UI otwarte bez działającego serwera (np. `npm run dev` bez `ala serve`). |
| Strona pod `/` mówi, że UI nie jest zbudowane | Uruchom `npm run build` w `frontend/` albo ustaw `ALA_UI_DIR`. |
| `… already exists; choose a new file so old data is not mixed in` | `--db` wskazuje istniejący plik; usuń go albo podaj nowy. |
| `unknown report format 'txt': use .html or .json (or --format)` | Rozszerzenie `-o` inne niż `.html`/`.htm`/`.json`; dodaj `--format`. |
