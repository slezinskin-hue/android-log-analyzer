# Rozwój projektu

Jak przygotować środowisko, uruchamiać testy i lintery, jak działa CI i jak rozszerzać narzędzie. Zasady współpracy (gałęzie, commity) są w [CONTRIBUTING.md](../CONTRIBUTING.md); architektura w [ARCHITECTURE.md](ARCHITECTURE.md).

Spis treści:

1. [Środowisko](#1-środowisko)
2. [Struktura repozytorium](#2-struktura-repozytorium)
3. [Testy, lint i typy](#3-testy-lint-i-typy)
4. [CI](#4-ci)
5. [Fixtures i pliki golden](#5-fixtures-i-pliki-golden)
6. [Udawane adb](#6-udawane-adb)
7. [Jak dodać analizator](#7-jak-dodać-analizator) (najpierw sprawdź, czy wystarczy [reguła YAML](RULES.md))
8. [Jak dodać parser dumpsys](#8-jak-dodać-parser-dumpsys)
9. [Jak dodać nowy rodzaj wejścia](#9-jak-dodać-nowy-rodzaj-wejścia)
10. [Konwencje](#10-konwencje)

---

## 1. Środowisko

Wymagania: Python 3.12+, Node.js 22+ (CI używa Pythona 3.12 i Node 22).

**Backend** (katalog `backend/`):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1                # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"                   # pytest, pytest-cov, hypothesis, httpx2, ruff, mypy, types-PyYAML, robotframework
python -m ala serve --reload --no-open    # API (+ zbudowany UI) na http://127.0.0.1:8000
```

Zależności runtime (`backend/pyproject.toml`): `typer`, `rich`, `fastapi`, `uvicorn[standard]`, `duckdb`, `pyarrow`, `jinja2`, `python-multipart`, `pyyaml`. Wersja pakietu jest w `backend/ala/__init__.py` (`__version__`, budowanie przez `hatchling`). Skrypt `ala` wskazuje na `ala.cli:app`.

**Frontend** (katalog `frontend/`):

```powershell
npm ci
npm run dev        # Vite na http://localhost:5173, hot reload, proxy /api → http://127.0.0.1:8000
npm run build      # produkcyjny build do frontend/dist (serwowany przez ala serve)
```

Zależności: React 19, `@tanstack/react-virtual`; narzędzia: Vite 7, TypeScript 5.9, Vitest 3 (jsdom), ESLint 9 z `typescript-eslint` i `eslint-plugin-react-hooks`.

Typowa praca nad UI: w jednym terminalu `python -m ala serve --reload --no-open`, w drugim `npm run dev`, przeglądarka na http://localhost:5173.

Zmienne środowiskowe (`ALA_HOME`, `ALA_ADB`, `ALA_UI_DIR`): [USER_GUIDE.md §8](USER_GUIDE.md#8-zmienne-środowiskowe). Podczas eksperymentów ustaw `ALA_HOME` na katalog tymczasowy, żeby nie mieszać sesji testowych z prawdziwymi.

## 2. Struktura repozytorium

```text
android-log-analyzer/
├── .github/workflows/ci.yml        CI (backend: Ubuntu + Windows, frontend: Ubuntu)
├── backend/
│   ├── pyproject.toml              zależności, ruff, mypy (strict), pytest
│   ├── ala/
│   │   ├── __main__.py             python -m ala
│   │   ├── cli.py                  Typer: analyze, detect, devices, live, serve
│   │   ├── engine.py               potok plikowy, routing bugreportu, merge_findings
│   │   ├── ingest/                 source.py (wejścia, archiwa, kodowanie), detect.py
│   │   ├── parsers/                logcat/, dumpsys/, kernel/, tombstone/, anr/, props/, bugreport.py
│   │   ├── normalize/              normalizer.py
│   │   ├── model/                  entries.py, enums.py, findings.py, session.py
│   │   ├── store/                  duck.py (DuckDB)
│   │   ├── analyzers/              base.py, common.py i analizatory
│   │   ├── correlate/              __init__.py
│   │   ├── report/                 data.py, render.py, templates/report.html.j2
│   │   ├── api/                    app.py, sessions.py
│   │   ├── live/                   adb.py, session.py
│   │   ├── rules/                  spec.py, engine.py, builtin/*.yaml (reguły wbudowane)
│   │   ├── query.py, trends.py, timefmt.py, workspace.py
│   └── tests/
│       ├── conftest.py             fixture run_log, FIXTURES
│       ├── fakes.py                FakeAdb, FakeStream
│       ├── fixtures/               pliki wejściowe (zanonimizowane/syntetyczne)
│       ├── golden/                 oczekiwane wyniki dla fixtures/logcat
│       └── test_*.py
├── frontend/
│   ├── package.json, vite.config.ts, eslint.config.js, tsconfig.json, index.html
│   └── src/                        App.tsx, api.ts, route.ts, format.ts, components/*.tsx, *.test.ts(x)
└── docs/                           ta dokumentacja i PLAN.md
```

Katalogu `rules/` w katalogu głównym nie ma: wbudowane reguły są w pakiecie (`backend/ala/rules/builtin/`), a reguły projektowe trzyma się poza repozytorium i wskazuje przez `--rules` / `ALA_RULES` ([RULES.md](RULES.md)).

## 3. Testy, lint i typy

### Backend (z `backend/`)

```powershell
pytest                                   # wszystkie testy (testpaths = tests, addopts -ra --strict-markers)
pytest -q tests/test_bugreport.py        # jeden plik
pytest --cov=ala --cov-report=term       # pokrycie (CI: --cov-report=xml)
ruff check .                             # lint (E, F, W, I, B, UP, SIM, RUF, N, PT; linia 100)
ruff format --check .                    # formatowanie (ruff format . poprawia)
mypy ala                                 # typy, tryb strict
```

Bez aktywacji venv: `.venv\Scripts\python -m pytest -q`. Testy nie wymagają urządzenia ani sieci; pełny zestaw trwa kilka sekund.

| Plik testów | Zakres |
|---|---|
| `test_ingest.py` | detekcja formatów i modyfikatorów, kodowania (UTF-16 + CRLF), `.gz`/`.zip`, katalogi, kolejność rotacji |
| `test_logcat_parser.py` | pola formatów, uid, separatory, grupowanie i kontynuacje, ANSI, `long`, unikalne `group_id`, odporność na śmieci (property-based, `hypothesis`) |
| `test_normalize.py` | rok (wymuszony, z mtime, Nowy Rok), epoch/monotonic, skoki zegara, nieustawiony RTC, segmentacja bootów, PID → proces |
| `test_analyzers.py` | reguły logcata (crash Java/natywny, ANR, LMK, pętle restartów, Watchdog, boot, logd, burza logów) |
| `test_dumpsys.py` | splitter, parsery usług, odporność na błędy parsera, findingi i trendy z dumpsys |
| `test_bugreport.py` | indeks sekcji, dmesg, tombstone, ślady i zakleszczenie, bugreport `.zip` end-to-end, reguły jądra, kontekst restartu, crash reportery, migawki śladów |
| `test_live.py` | sesja na żywo z `FakeAdb`, ponowne połączenie, callback, powtarzalność `finalize`, **lista poleceń tylko do odczytu** |
| `test_api.py`, `test_cli_api.py` | API (sesje plikowe, na żywo, otwarcie z dysku, błędy), CLI podstawowe |
| `test_report_cli.py` | dane raportu, escapowanie HTML, `analyze` z HTML/JSON, `--fail-on`, nierozpoznane wejście, `detect`, `--db` |
| `test_query.py` | język zapytań, błędy, parametryzacja (brak SQL injection) |
| `test_model.py` | model danych |
| `test_golden.py` | wyniki end-to-end dla `fixtures/logcat/*.txt` |
| `test_fixtures.py` | strażnik prywatności biblioteki fixtures |
| `test_rules.py` | silnik reguł YAML: walidacja, pięć typów reguł, globy tagów, oś czasu, powtarzalność `finalize`, nadpisywanie i wyłączanie reguł, `ALA_RULES` |
| `test_anonymize.py` | wzorce danych osobowych, spójne pseudonimy, `--keep`, `--map`, foldery i archiwa, raporty z `--anonymize` |
| `test_compare_reports.py` | `ala compare` (dane, CLI, `--fail-on-new`), raporty Markdown i JUnit XML, tekst do Jiry, endpoint `/export`, anonimizowany raport HTML w API |
| `test_dumpsys_domains.py` | parsery `thermalservice`, `bluetooth_manager` (bez danych osobowych), `car_service`, `audio`, findingi `dumpsys.thermal.status` i `dumpsys.bluetooth.crashed`, odporność na śmieci |
| `test_baseline.py` | znane problemy: format pliku, dopasowanie, wygasanie, `--baseline`/`--write-baseline`, JUnit `skipped`, `compare --fail-on-new`, endpointy `/api/known`, Robot Framework |
| `test_robot.py` | biblioteka Robot Framework: słowa kluczowe na plikach, analiza na żywo z `FakeAdb` i znacznikami `since`, wybór urządzenia, prawdziwy przebieg pliku `.robot` |
| `test_domains.py` | wbudowane reguły domenowe na logu AAOS, SELinux (duplikaty, tryb permissive, propozycje polityki), `ala rules list/test`, `analyze --rules` |

### Frontend (z `frontend/`)

```powershell
npm run lint          # ESLint
npm run typecheck     # tsc --noEmit
npm test              # Vitest (jsdom): App, Findings, TimelineView, DumpsysView, utils
npm run test:watch
npm run build
```

Testy komponentów używają `@testing-library/react` i pomocników z `src/test-utils.ts` (zastępują `fetch`).

## 4. CI

Workflow `.github/workflows/ci.yml` uruchamia się przy pushu do `main` i przy każdym pull requeście (z anulowaniem poprzednich przebiegów tej samej gałęzi, uprawnienia `contents: read`).

| Job | System | Kroki |
|---|---|---|
| `backend` (Backend (Python)) | `ubuntu-latest` i `windows-latest` (macierz, `fail-fast: false`) | Python 3.12 z cache pip → `pip install -e ".[dev]"` → `ruff check .`, `ruff format --check .`, `mypy ala` → `pytest --cov=ala --cov-report=xml` |
| `frontend` (Frontend (TypeScript)) | `ubuntu-latest` | Node 22 z cache npm → `npm ci` → `npm run lint`, `npm run typecheck`, `npm test`, `npm run build` |

Każdy job najpierw sprawdza, czy istnieje odpowiednio `backend/pyproject.toml` / `frontend/package.json`, i pomija pozostałe kroki, jeśli nie (pozostałość z fazy 0). Testy backendu na Windows wychwytują problemy ze ścieżkami i kodowaniem.

Przed pushem uruchom lokalnie te same polecenia, które wykonuje CI.

## 5. Fixtures i pliki golden

**Fixtures** (`backend/tests/fixtures/`, opis zawartości w [README](../backend/tests/fixtures/README.md)):

- tylko dane **syntetyczne albo zanonimizowane** (zob. [SECURITY_PRIVACY.md](SECURITY_PRIVACY.md#4-strażnik-prywatności-fixtures)),
- zapisywane bajt w bajt (`.gitattributes`: `backend/tests/fixtures/** -text -diff`), żeby testować CRLF, ANSI i kodowania; pliki są wyłączone z `.gitignore` mimo nazw typu `logcat*.txt`,
- nazwa mówi, co zawiera: `<źródło>/<format>_<scenariusz>.txt`, np. `logcat/threadtime_java_crash.txt`,
- archiwa `.zip` testy budują w locie z plików (np. `make_zip` w `test_bugreport.py`), zamiast trzymać binaria w repozytorium.

Krótkie scenariusze najlepiej pisać bezpośrednio w teście przez fixture `run_log` (`tests/conftest.py`):

```python
def test_my_rule(run_log: RunLog) -> None:
    result = run_log(
        """
        12-10 10:00:00.000  1000  1000 E MyTag   : something broke
        """,
        year=2026,
    )
    assert [f.rule_id for f in result.session.findings] == ["my.rule"]
```

**Pliki golden** (`backend/tests/golden/<nazwa>.json`): dla każdego `fixtures/logcat/*.txt` test `test_golden.py` porównuje projekcję wyniku: format, liczba wpisów i bootów, a dla każdego findingu `rule_id`, waga, tytuł, sygnatura, licznik, proces i zakresy evidence. Analiza odbywa się z `year=2026`.

- Brakujący plik golden powstaje przy pierwszym uruchomieniu testu (test wtedy przechodzi).
- Po **zamierzonej** zmianie analizy odśwież pliki i przejrzyj różnice w `git diff`:

  ```powershell
  $env:ALA_UPDATE_GOLDEN = "1"; pytest tests/test_golden.py; Remove-Item Env:ALA_UPDATE_GOLDEN
  ```

  ```bash
  ALA_UPDATE_GOLDEN=1 pytest tests/test_golden.py
  ```

- Golden obejmuje tylko `fixtures/logcat`; dumpsys i bugreport są sprawdzane asercjami w `test_dumpsys.py` i `test_bugreport.py`.

## 6. Udawane adb

`backend/tests/fakes.py` zawiera `FakeAdb` (implementuje protokół `AdbLike` z `backend/ala/live/adb.py` oraz `devices()`/`connect()`):

| Element | Zachowanie |
|---|---|
| `FakeAdb(*batches, devices=None)` | każde wywołanie `logcat()` zwraca kolejną paczkę linii; ostatnia paczka „wisi” jak cichy strumień (`FakeStream(hold=True)`), aż do `close()` – tak testuje się ponowne połączenie i odtworzenie bufora |
| `dumpsys(serial, service)` | zapisuje wywołanie w `dumpsys_calls`; usługa `broken` rzuca `AdbError`; inaczej zwraca `DUMP OF SERVICE <usługa>:\n  fake data\n` |
| `getprop()` | stały tekst `GETPROP` (Example / Demo Phone, Android 14, `Europe/Warsaw`) |
| `devices()` | domyślnie `[Device("FAKE01", "device", "Demo")]` |
| `connect(address)` | zapisuje adres, zwraca `connected to <adres>` |

Użycie w testach API: `create_app(SessionManager(root=tmp_path, adb_factory=lambda: adb), ui_dir=None, adb=adb)` (zob. `tests/test_api.py`).

Do ręcznych prób bez urządzenia można wskazać przez `ALA_ADB` własny skrypt, który odpowiada jak adb (`devices -l`, `-s S shell getprop`, `-s S logcat …`, `-s S shell dumpsys …`). Na Windows `ALA_ADB` musi wskazywać plik wykonywalny (np. `.exe` albo `.bat`/`.cmd`), bo jest uruchamiany przez `subprocess` bez powłoki.

## 6a. Wydajność i emulator Android Automotive

**Benchmark** (`backend/scripts/bench.py`): generuje logcat i bugreport z N mln linii (domyślnie 3) i mierzy każdy przypadek w osobnym procesie: czas, linie/s, szczytową pamięć oraz czas zapytań przeglądarki logów na bazie DuckDB.

```powershell
python scripts/bench.py D:\bench-data 3
```

Wyniki dla v0.1.0 (i7-14650HX, Windows 11, 3 mln linii ≈ 270 MB):

| Przypadek | Czas | Linie/s | Szczyt pamięci |
|---|---|---|---|
| logcat, baza w pamięci | 19 s | ~160 tys. | 0,9 GB |
| logcat, baza w pliku (`--db`) | 22 s | ~140 tys. | – |
| bugreport (tekst) | 19 s | ~155 tys. | 1,7 GB |

Zapytania na 3 mln wierszy: pierwsza i ostatnia strona 16–23 ms, `level:E` 60 ms, tekst z tagiem 67 ms, wyrażenie regularne 77 ms, wykres linii na minutę 7 ms. Bugreport trzyma całą treść w pamięci (sekcje logcata są scalane po czasie), stąd większy szczyt; strumieniowe czytanie bugreportu to kandydat do dalszej optymalizacji.

**Emulator Android Automotive** do sprawdzania parserów i reguł bez prawdziwego IVI (Android SDK w `D:\Tools\Android\Sdk`, JDK 17+):

```powershell
sdkmanager --sdk_root=D:\Tools\Android\Sdk --install "emulator" "system-images/android-34-ext9/android-automotive/x86_64"
avdmanager create avd -n ala_aaos -k "system-images;android-34-ext9;android-automotive;x86_64" -d automotive_1024p_landscape
emulator -avd ala_aaos -port 5560 -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect
adb -s emulator-5560 shell dumpsys car_service > car_service.txt
adb -s emulator-5560 logcat -d -b all -v threadtime > logcat.txt
```

Weryfikacja v0.1.0 na AAOS 14 (`sdk_gcar_x86_64`) znalazła i poprawiła: fałszywe restarty przy `logcat -b all` (bufor kernel na końcu), ok. 50 fałszywych `init.service_crash` z normalnych zakończeń usług (`status 0`), stan jazdy jako liczba i nowe brzmienie garage mode w `car_service`, nowe brzmienie zmiany stanu Bluetooth (`action=STATE_CHANGED … newState=`) i błąd `loadHwModule() … a2dp/usb` jako fałszywy błąd HAL audio. Tryb na żywo i biblioteka Robot Framework zostały uruchomione na emulatorze przez prawdziwe adb.

**Wywoływanie usterek na emulatorze.** Obraz emulatora jest `userdebug`, więc `adb root` działa. Emulator uruchomiony z `-read-only` nie zapisuje zmian w AVD. Tego nie robi się na współdzielonym stanowisku IVI, tylko na własnym emulatorze:

```powershell
emulator -avd ala_aaos -port 5560 -no-window -no-audio -no-boot-anim -read-only -no-snapshot-save
adb -s emulator-5560 root
adb -s emulator-5560 shell "am crash $(pidof com.android.car.media)"   # crash Java
adb -s emulator-5560 shell "kill -SEGV $(pidof media.extractor)"       # crash natywny + tombstone
adb -s emulator-5560 shell "kill -STOP $(pidof com.android.car.carlauncher)"; adb -s emulator-5560 shell input keyevent KEYCODE_DPAD_DOWN   # ANR po ~5 s
adb -s emulator-5560 shell "kill -SEGV $(pidof system_server)"         # soft reboot
python -m ala collect -s emulator-5560 --bugreport
```

Aplikacje w tle są zamrażane (cgroup freezer), więc sygnał wysłany do nich dociera dopiero po odmrożeniu. Do testów lepiej wybierać procesy działające na pierwszym planie albo usługi natywne. Wyciąg z logu po takich usterkach to `tests/fixtures/emulator/aaos14_faults.txt`, a `tests/test_emulator_faults.py` sprawdza, że każda usterka daje dokładnie jeden problem. Pierwsze uruchomienie znalazło: podwójny bufor jądra w bugreporcie z Androida 14 (fałszywy restart, podwojone zdarzenia), zrzuty kontekstowe z pliku `anr_*` zgłaszane jako osobne ANR-y (9 fałszywych `critical`) i crash system_server zgłaszany jako restart urządzenia.

## 7. Jak dodać analizator

**Najpierw reguła YAML.** Jeśli problem da się opisać jako „wpis o takim tagu i treści” (ewentualnie N razy w oknie, sekwencja A→B, brak oczekiwanego wpisu, skok częstotliwości), dodaj regułę do `backend/ala/rules/builtin/<domena>.yaml` ([RULES.md](RULES.md)), linię wyzwalającą do fixture'a (np. `logcat/threadtime_aaos.txt`) i oczekiwany `rule_id` do `tests/test_domains.py`; odśwież pliki golden. Własny analizator w Pythonie jest potrzebny, gdy trzeba składać wieloliniowe struktury (stos wywołań), czytać dumpsys / tombstone'y / ślady ANR albo liczyć coś, czego reguły nie wyrażą (jak SELinux: suma uprawnień i propozycja polityki).


1. **Plik** `backend/ala/analyzers/<nazwa>.py` z klasą dziedziczącą po `BaseAnalyzer`:

   ```python
   from __future__ import annotations

   import re

   from ala.analyzers.base import AnalysisContext, BaseAnalyzer
   from ala.analyzers.common import evidence, normalize_numbers, ts_bounds
   from ala.model import Category, Finding, LogEntry, Severity, TimelineEvent

   _PATTERN = re.compile(r"Connection timeout .*device=(?P<dev>\S+)")


   class BtTimeoutAnalyzer(BaseAnalyzer):
       id = "bt.timeout"
       tag_filter = frozenset({"BtGatt"})      # tylko te tagi trafią do feed(); None = wszystkie

       def __init__(self) -> None:
           self._hits: list[LogEntry] = []

       def feed(self, entry: LogEntry) -> None:
           if _PATTERN.search(entry.message):
               self._hits.append(entry)

       def finalize(self, ctx: AnalysisContext) -> list[Finding]:
           # Czyste: bez modyfikacji self (tryb na żywo woła finalize wielokrotnie).
           if not self._hits:
               return []
           first, last = ts_bounds(self._hits)
           finding = Finding(
               rule_id=self.id,
               category=Category.BLUETOOTH,
               severity=Severity.MEDIUM,
               title="Bluetooth connection timeouts",
               signature="timeout",
               description=normalize_numbers(self._hits[0].message),
               count=len(self._hits),
               first_ts_ns=first,
               last_ts_ns=last,
               hint="Check whether the phone rejected the connection.",
               evidence=evidence(self._hits),
           )
           if first is not None:
               ctx.emit_event(TimelineEvent(first, "bt", "bt_timeout", finding.title, finding.id))
           return [finding]
   ```

2. **Rejestracja**: dodaj instancję do listy w `default_analyzers()` (`backend/ala/analyzers/__init__.py`). Analizatory są tworzone na nowo dla każdej sesji (trzymają stan).
3. **Zasady**:
   - `tag_filter` trzymaj jak najwęższy – to główny mechanizm wydajności (słownik tag → analizatory). Analizator bez wpisów (tylko `finalize`) zostawia domyślne `frozenset()`.
   - `feed` musi być szybki (wywoływany dla każdej linii z tagu); ciężką pracę rób w `finalize`. Agregaty po całym logu bierz z `ctx.store` (DuckDB), jak `logging.storm`.
   - `finalize` nie może zmieniać stanu analizatora (test `test_finalize_is_repeatable`).
   - Sygnatura decyduje o scalaniu (`id = rule_id:signature`): normalizuj liczby (`normalize_numbers`), nie wkładaj do niej czasu ani PID-ów, chyba że celowo.
   - Wagę podnoś dla procesów krytycznych przez `is_critical_process`.
   - `rule_id` w stylu `obszar.problem` (małe litery, kropki); teksty po angielsku.
   - Nowy tor osi czasu (np. `bt`) wyświetli się w UI z surową nazwą; etykietę i kolejność dodaj w `LANE_ORDER`/`LANE_LABELS` w `frontend/src/components/TimelineView.tsx`.
   - Korelację z innymi findingami dodaj w `backend/ala/correlate/__init__.py` (tylko `link()` i kontekst w opisie, bez zmiany wag).
4. **Testy**: test jednostkowy z `run_log` (pozytywny i negatywny przypadek), ewentualnie fixture + plik golden; uruchom `ALA_UPDATE_GOLDEN=1 pytest tests/test_golden.py`, jeśli zmieniają się wyniki istniejących fixtures.
5. **Dokumentacja**: dopisz regułę do [ANALYZERS.md](ANALYZERS.md).

Reguły bez kodu (YAML) są *planowane* (faza 5, [PLAN.md §5.5](PLAN.md#55-silnik-reguł-rozszerzalność-bez-kodu)); polecenie `ala rules test` wspomniane w CONTRIBUTING.md jeszcze nie istnieje.

## 8. Jak dodać parser dumpsys

1. W `backend/ala/parsers/dumpsys/parsers.py` napisz funkcję `parse_<usługa>(text: str, first_line: int) -> dict[str, Any]`:
   - zwracaj zwykłe dane JSON (zapisywane jako JSON w DuckDB) z kluczem `"kind": "<usługa>"`,
   - elementom, na które mogą wskazywać findingi, dodaj bezwzględny numer linii: `"line": first_line + offset`,
   - parser może rzucić wyjątek – `parse_section` zamieni wynik na `generic` z polem `error`, ale lepiej tolerować nietypowe linie.
2. Zarejestruj ją w słowniku `PARSERS` pod nazwą usługi (pierwsze słowo nazwy sekcji, np. `"car_service"`).
3. Jeśli usługa ma być rozpoznawana jako **pojedynczy plik** (`adb shell dumpsys <usługa> > plik.txt`), dodaj sygnaturę jej pierwszych linii do `_SIGNATURES` w `splitter.py` (sprawdzane są pierwsze 40 linii; uważaj na kolizje z innymi formatami – detekcja dumpsys idzie przed logcatem).
4. Findingi z nowych danych dodaj w `DumpsysAnalyzer` (`backend/ala/analyzers/dumpsys.py`) przez `_sections(ctx, "<kind>")`; dowody wskazuj przez `_ev(section, line)`.
5. Widok w UI: typ w `frontend/src/api.ts` (unia `DumpsysParsed`) i komponent w `Summary` w `frontend/src/components/DumpsysView.tsx`; bez tego sekcja jest pokazywana jako *Raw*.
6. Testy w `tests/test_dumpsys.py` + zanonimizowany fixture w `tests/fixtures/dumpsys/`.

## 9. Jak dodać nowy rodzaj wejścia

1. **Model**: dodaj wartość do `SourceKind` (`backend/ala/model/enums.py`), jeśli to nowy rodzaj.
2. **Detekcja**: rozszerz `detect_lines` (`backend/ala/ingest/detect.py`). Kolejność warunków ma znaczenie – sygnatury jednoznaczne (markery) stoją przed heurystykami udziału linii. Dodaj przypadki do `tests/test_ingest.py`, w tym takie, które **nie** powinny zostać rozpoznane jako nowy rodzaj.
3. **Parser**: nowy moduł w `backend/ala/parsers/<rodzaj>/`. Logi liniowe zwracają `LogEntry` (wtedy dostają normalizację, zapis do DuckDB i analizatory); dokumenty (raporty, zrzuty) zwracają własne struktury i/lub `DumpsysSection`.
4. **Routing**: gałąź w `_Pipeline.run` i metoda `_<rodzaj>_file` w `backend/ala/engine.py`. Dla logów liniowych wywołaj `self.normalizer.start_file(src.mtime)` (punkt odniesienia dla roku) i `self.consume(...)`; dla tekstów – `self._raw_section(...)`, żeby były widoczne w UI i mogły być dowodem. Uzupełnij `InputFile` (`lines_total`, `lines_parsed`, `note`).
5. Jeśli nowy rodzaj może być sekcją bugreportu, dodaj warunek w `BugreportSection.kind` (`backend/ala/parsers/bugreport.py`) i obsługę w `_Pipeline._bugreport`.
6. Dane potrzebne analizatorom w `finalize` przekaż przez `AnalysisContext` (jak `tombstones` i `anr_traces`).
7. Jeśli rodzaj ma działać także na żywo, pamiętaj, że `LiveSession` buduje własny kontekst (`backend/ala/live/session.py`) i każde nowe polecenie adb musi przejść przez `ensure_read_only` ([SECURITY_PRIVACY.md](SECURITY_PRIVACY.md)).
8. Testy + fixture + dokumentacja w [FORMATS.md](FORMATS.md).

## 10. Konwencje

Widoczne w kodzie i w CONTRIBUTING.md:

- **Język:** teksty aplikacji (tytuły findingów, podpowiedzi, komunikaty błędów, etykiety UI, CLI) są **po angielsku**; dokumentacja repozytorium i komentarze w plikach konfiguracyjnych – po polsku; identyfikatory w kodzie po angielsku.
- **Python:** `from __future__ import annotations`, pełne adnotacje (mypy `strict`), `dataclass(slots=True)` (a dla wartości niezmiennych `frozen=True`), prekompilowane wyrażenia regularne na poziomie modułu (`_NAZWA = re.compile(...)`), stałe progowe jako nazwane stałe na górze modułu (np. `LOOP_WINDOW_NS`), czasy w nanosekundach (`NS_PER_S` z `ala.timefmt`), długość linii 100.
- **Komunikaty dla użytkownika z warstwy niżej:** wyjątki `SessionError`, `QueryError`, `AdbError` niosą treść przeznaczoną do pokazania użytkownikowi; API zamienia je na 400/404.
- **Tylko odczyt urządzenia:** każde polecenie adb na urządzeniu przechodzi przez `ensure_read_only`; nowe polecenia wymagają aktualizacji listy dozwolonych i testów w `test_live.py` (przypadki dozwolone **i** odrzucane). Szczegóły: [SECURITY_PRIVACY.md](SECURITY_PRIVACY.md).
- **Prywatność fixtures:** żadnych prawdziwych logów w repozytorium; syntetyczne MAC-i `00:11:22:…`, e-maile `@example.com`; test `test_fixtures.py` musi przechodzić.
- **Brak sieci:** narzędzie nie wysyła danych poza komputer; nie dodawaj zależności, które to robią (telemetria, CDN w raporcie HTML).
- **Commity:** Conventional Commits (`feat(parser): …`, `fix(bt): …`, `docs: …`), gałęzie `feature/…`, `fix/…`, `rules/…`, pull requesty do `main`.
- **Frontend:** komponenty funkcyjne z hookami, bez bibliotek wykresów (wykresy jako SVG w `Charts.tsx`, `Overview.tsx`, `TimelineView.tsx`), typy odpowiedzi API w `api.ts`; ESLint z regułami hooków.
