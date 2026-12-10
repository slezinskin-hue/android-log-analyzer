# Android Log Analyzer — plan aplikacji

> Status: projekt / propozycja do akceptacji · 2026-12-10

## 1. Cel

Narzędzie, do którego wrzucasz plik z urządzenia z Androidem (logcat, dumpsys, bugreport), a ono:

1. **automatycznie rozpoznaje format** i parsuje go do ustrukturyzowanych danych,
2. **wykonuje kompleksową analizę** — crashe, ANR-y, restarty, problemy z pamięcią, wydajnością, Bluetooth, audio, zasilaniem itd.,
3. **pokazuje wyniki** w interaktywnym UI (dashboard, lista problemów, szybka przeglądarka logów, oś czasu),
4. **generuje raport** (HTML/JSON/Markdown, tekst gotowy do zgłoszenia w Jirze),
5. działa też **z linii poleceń**, żeby dało się go wpiąć w CI (Jenkins / Robot Framework).

Nie chodzi o „lepszy grep”: wartością jest **wiedza o Androidzie zapisana w regułach i analizatorach**, czyli wyniki typu „tu jest problem, oto dowód w logu i prawdopodobna przyczyna”.

---

## 2. Obsługiwane wejścia

| Wejście | Szczegóły |
|---|---|
| **logcat** | formaty `threadtime` (domyślny), `brief`, `time`, `long`, `raw`, `process`, `tag`, modyfikatory `year`, `epoch`, `monotonic`, `uid`, `usec`, `UTC`; wszystkie bufory (`main`, `system`, `crash`, `events`, `radio`, `kernel`); kody kolorów ANSI; pliki rotowane (`logcat.0..N`) łączone w jeden strumień |
| **dumpsys** | pełny `adb shell dumpsys` (dzielony po `DUMP OF SERVICE x:`) lub pojedyncza usługa (`dumpsys meminfo`, `dumpsys activity` …) |
| **bugreport** | `bugreport-*.zip` / `.txt`: logcat, `dumpsys`, `dmesg`, `getprop`, ślady ANR, tombstone'y, procrank, `/proc/*` |
| **dodatkowo** | `dmesg` / kmsg, `traces.txt` (ANR), tombstone'y, `getprop`, archiwa `.zip`/`.gz`/`.7z`/`.tar.gz` z wieloma plikami |
| **na żywo** (faza 2) | podpięte urządzenie przez adb (USB lub Wi-Fi): strumień logcata analizowany na bieżąco i okresowe zrzuty dumpsys (szczegóły w 2.1) |

**Auto-detekcja:** pierwsze ~500 linii jest punktowanych przez detektory poszczególnych formatów; wygrywa najwyższy wynik, a użytkownik może go ręcznie nadpisać.

### 2.1 Tryb na żywo (adb)

Dwa równorzędne tryby pracy: **plik** (wczytujesz logcat/dumpsys/bugreport) albo **urządzenie** (podpinasz telefon lub IVI przez adb i obserwujesz na bieżąco). Docelowym urządzeniem jest IVI; do rozwoju wystarczy dowolny telefon z Androidem.

- **Wybór urządzenia**: lista z `adb devices -l` (serial, model, USB/Wi-Fi), połączenie po Wi-Fi (`adb connect <ip>:5555`). Nigdy nie wybieramy urządzenia „po cichu”, bo przy stanowisku może być podpięty jeszcze telefon do testów BT.
- **Tylko odczyt**: narzędzie wykonuje wyłącznie polecenia czytające (`logcat` bez `-c`, `dumpsys`, `getprop`, `dmesg`, `dumpsys dropbox --print`). Nie zmienia stanu urządzenia: bez `logcat -c`, `am`, `pm`, `settings put`, restartów. Lista dozwolonych poleceń jest w kodzie i testach.
- **Strumień logcata**: `adb -s <serial> logcat -b all -v threadtime -v year` (rok w logu, bez zgadywania), opcjonalnie od wybranego momentu (`-T`). Te same parsery i analizatory co dla plików, ale z wynikami przyrostowymi: problem pojawia się w UI chwilę po wystąpieniu.
- **Okresowe zrzuty dumpsys**: konfigurowalna lista usług i interwał (np. `meminfo`, `cpuinfo`, `activity processes`, `car_service`, `bluetooth_manager`, `media.audio_flinger`, `thermalservice`), plus `getprop` na starcie. Zrzuty są zapisywane z czasem, a od fazy 3 parsowane (trendy pamięci, CPU, temperatury).
- **Nagrywanie sesji**: surowy logcat i zrzuty zapisują się do katalogu sesji, więc nagranie można potem otworzyć w trybie plikowym, porównać albo dołączyć do zgłoszenia.
- **Odporność**: zerwane połączenie (reboot IVI, utrata Wi-Fi) → automatyczne ponowne połączenie, a w logu znacznik przerwy. Restart urządzenia jest wykrywany jak w trybie plikowym.
- **Czas urządzenia**: pokazujemy czas z logu urządzenia i jego strefę (`persist.sys.timezone`), bo zegar IVI i komputera przy stanowisku mogą się różnić.
- **CLI**: `ala live --serial <s>` wypisuje problemy w konsoli na bieżąco, `ala devices` pokazuje urządzenia; w UI widok „Urządzenie na żywo” z przewijanym logiem, listą problemów i wykresami.

### 2.2 Reguły i wiedza specyficzna dla projektu

Repozytorium jest publiczne, więc nie trafia do niego nic specyficznego dla firmy ani konkretnego urządzenia (nazwy pakietów, tagi, adresy, numery seryjne, znane błędy). Takie reguły i konfiguracja (lista usług dumpsys, adres IVI) leżą w osobnym, prywatnym katalogu wskazywanym opcją `--rules` / zmienną środowiskową.

---

## 3. Architektura

```
┌──────────────────────────────────────────────────────────────────┐
│  Frontend (React + TS)          CLI (ala ...)        Robot FW lib │
└──────────────┬──────────────────────┬───────────────────┬────────┘
               │ REST/WebSocket       │                   │
┌──────────────▼──────────────────────▼───────────────────▼────────┐
│                     Silnik analizy (Python, pakiet `ala`)         │
│                                                                   │
│  Ingest ──► Parsery ──► Normalizacja ──► Store (DuckDB)           │
│   (zip,      (logcat,     (czas, PID→     │                       │
│   detekcja)  dumpsys,     proces, boot    ▼                       │
│              dmesg…)      segmenty)   Analizatory (pluginy)       │
│                                       + Silnik reguł (YAML)       │
│                                           │                       │
│                                           ▼                       │
│                             Korelacja / Oś czasu / Health score   │
│                                           │                       │
│                                           ▼                       │
│                             Raporty (HTML, JSON, MD, JUnit, Jira) │
└───────────────────────────────────────────────────────────────────┘
```

### Proponowany stos technologiczny (rekomendacja)

| Warstwa | Wybór | Dlaczego |
|---|---|---|
| Silnik | **Python 3.12+** | szybkie pisanie parserów i reguł, ten sam język co Robot Framework, łatwo rozszerzać |
| Magazyn danych | **DuckDB** (plik per sesja) | kolumnowy, bardzo szybkie agregacje i filtrowanie na milionach linii, zero konfiguracji |
| API | **FastAPI** + WebSocket (postęp analizy) | |
| CLI | **Typer** | |
| UI | **React + TypeScript + Vite**, TanStack Virtual (wirtualizowana lista), ECharts (wykresy), Tailwind | płynne przewijanie 10M+ linii, bogate wykresy |
| Raport HTML | Jinja2, **jeden samodzielny plik** | do załączenia w Jirze lub mailu |
| Dystrybucja | `pip install` + **jeden plik `.exe`** (PyInstaller, frontend w środku) | uruchomienie lokalne → otwiera przeglądarkę |

Aplikacja działa **lokalnie** (localhost), więc logi nigdy nie opuszczają komputera.

*Alternatywy:* desktop w PySide6 (prostsza dystrybucja, ale słabsze UI do dużych widoków) albo Tauri + Rust (najszybsze, ale dużo droższe w budowie). Zalecam Python + web UI.

### Struktura repozytorium

```
android-log-analyzer/
├── backend/
│   ├── ala/
│   │   ├── ingest/        # rozpakowywanie, detekcja formatu, kodowanie, podział bugreportu
│   │   ├── parsers/
│   │   │   ├── logcat/    # threadtime, brief, long, … + łączenie linii wielolinijkowych
│   │   │   ├── dumpsys/   # splitter + rejestr parserów per usługa
│   │   │   ├── kernel/    # dmesg / kmsg
│   │   │   ├── tombstone/ # natywne crashe
│   │   │   ├── anr/       # traces.txt
│   │   │   └── props/     # getprop
│   │   ├── model/         # LogEntry, Section, Finding, TimelineEvent, Session
│   │   ├── normalize/     # czas, skoki zegara, segmenty boot, mapowanie PID→proces
│   │   ├── store/         # DuckDB: schemat, zapytania, indeksy
│   │   ├── analyzers/     # pluginy analizy (rozdz. 5)
│   │   ├── rules/         # silnik reguł + reguły wbudowane (*.yaml)
│   │   ├── correlate/     # oś czasu, korelacja zdarzeń, health score
│   │   ├── report/        # HTML / JSON / MD / JUnit XML / Jira
│   │   ├── api/           # FastAPI
│   │   └── cli.py
│   └── tests/
│       ├── fixtures/      # prawdziwe, zanonimizowane logi
│       └── golden/        # oczekiwane wyniki analizy
├── frontend/
├── rules/                 # reguły użytkownika / projektu (poza kodem)
└── docs/
```

---

## 4. Model danych

**LogEntry** (tabela `log`): `id`, `ts` (ns, znormalizowany), `ts_raw`, `boot_id`, `buffer`, `level` (V/D/I/W/E/F), `pid`, `tid`, `uid`, `process` (rozwiązany), `tag`, `message`, `source_file`, `line_no`, `group_id` (łączy linie jednego stack trace'a).

**DumpsysSection**: `service`, `raw_text`, `parsed` (JSON), `ts_dump`.

**Finding** (wynik analizy):
```
id, rule_id, category, severity (critical/high/medium/low/info),
title, description, signature (do grupowania duplikatów),
count, first_ts, last_ts, process/package,
evidence: [zakresy linii], hint (prawdopodobna przyczyna / co sprawdzić),
related: [id innych findingów], tags
```

**TimelineEvent**: `ts`, `lane` (boot, crash, power, bt, audio, …), `kind`, `label`, `finding_id?`.

**Session**: metadane urządzenia (build fingerprint, wersja Androida, model, kernel), lista plików, zakres czasu, statystyki, wersja analizatora.

### Normalizacja (kluczowa dla jakości)

- **Brak roku w logcacie** → wywnioskowany z nagłówka bugreportu, daty pliku albo podany ręcznie; obsługa przejścia przez Nowy Rok.
- **Skoki zegara** (RTC startuje od 1970/2000 i przeskakuje po synchronizacji GPS/NTP — w samochodach to norma) → wykrywanie, oznaczanie na osi czasu, opcjonalna oś „czas od bootu”.
- **Segmentacja po bootach**: `--------- beginning of`, `boot_progress_start`, reset PID-ów, `init` startujący od nowa.
- **PID → nazwa procesu**: z `Start proc`, formatu `uid`, sekcji `ps` w bugreporcie oraz `dumpsys activity processes`.
- **Wielolinijkowe wpisy**: łączenie stack trace'ów (ten sam pid/tid/tag, kolejne linie, wzorce `at ...`, `Caused by:`).
- **Utrata logów**: `chatty: identical N lines`, `expire N lines`, komunikaty logd o przycinaniu → ostrzeżenie „log jest niekompletny”.

---

## 5. Analizy

Analiza robi **jeden przebieg** strumieniowy: każdy wpis jest rozsyłany do analizatorów (z prefiltrem po tagu, żeby było szybko), po czym `finalize()` liczy wyniki. Analizatory działające na danych wymagających agregacji odpytują DuckDB.

```python
class Analyzer(Protocol):
    id: str
    sources: set[SourceKind]           # logcat, dumpsys:meminfo, tombstone…
    tag_filter: set[str] | None        # prefiltr dla wydajności
    def feed(self, e: LogEntry) -> None: ...
    def finalize(self, ctx: AnalysisContext) -> list[Finding]: ...
```

### 5.1 Logcat — analizy ogólne

| Moduł | Co wykrywa |
|---|---|
| **Crashe Java/Kotlin** | `FATAL EXCEPTION`, `AndroidRuntime`; grupowanie po sygnaturze (typ wyjątku + znormalizowane górne ramki), liczba wystąpień, ostatni `Caused by` jako przyczyna źródłowa |
| **Crashe natywne** | `*** *** ***`, `signal 11 (SIGSEGV)`, `Abort message`, backtrace, tombstone'y; mapowanie na bibliotekę `.so` |
| **ANR** | `ANR in`, `Input dispatching timed out`, `Broadcast of Intent`, `executing service`; połączenie ze śladami z `traces.txt` (wątek main, blokady, kto trzyma monitor) |
| **system_server / Watchdog** | `WATCHDOG KILLING SYSTEM PROCESS`, restart frameworku, `Blocked in handler on …` |
| **Restarty / reboot** | nowe segmenty boot, powód (`sys.boot.reason`, `bootreason`, kernel panic, watchdog sprzętowy) |
| **Cykl życia procesów** | `Start proc`, `Process X has died`, **pętle restartów** (proces umiera > N razy w T s) |
| **Pamięć** | kille LMK/lmkd (kto, `oom_adj`, ile było wolnej pamięci), `OutOfMemoryError`, presja GC (częstotliwość, czas pauz) |
| **Wydajność / UI** | `Choreographer: Skipped N frames`, `Davey! duration=`, `Slow dispatch/delivery`, `Long monitor contention`, wolne operacje binder, `Slow operation` |
| **Binder** | `FAILED BINDER TRANSACTION`, `TransactionTooLargeException`, `DeadObjectException` |
| **StrictMode** | naruszenia z grupowaniem |
| **Statystyki** | liczba wpisów per poziom / tag / proces w czasie, top „gadatliwe” tagi, **burze logów** (nagły skok częstotliwości), nowe tagi błędów |
| **Boot** | oś `boot_progress_*`, czas do `sys.boot_completed`, KPI startu, niekompletny boot (brak `boot_completed`) |

### 5.2 Moduły domenowe (szczególnie pod Android Automotive)

| Moduł | Przykładowe detekcje |
|---|---|
| **Bluetooth** | stan adaptera (ON/OFF/crash stosu), parowanie i błędy bondingu, połączenia/rozłączenia profili (HFP, A2DP, AVRCP, PBAP, MAP), timeouty, restart `com.android.bluetooth`, długie synchronizacje książki telefonicznej |
| **Audio** | `AudioFlinger` underruny, zmiany audio focus, routing, błędy HAL, zablokowane strumienie |
| **Car / AAOS** | `CarService` crash/restart, błędy właściwości VHAL (property id, area, status), stany `CarPowerManagementService` (ON → SHUTDOWN_PREPARE → SUSPEND), przełączanie użytkowników, stan jazdy / UX restrictions, EVS / kamera cofania |
| **Zasilanie** | suspend/resume, wake locki, czas resume, nieudane usypianie |
| **Termika** | throttling, przekroczenia progów |
| **Sieć / Wi-Fi** | rozłączenia, błędy DHCP, utrata sieci |
| **SELinux** | `avc: denied` zgrupowane po (scontext, tcontext, tclass, perm) + **automatycznie wygenerowane propozycje reguł** w stylu `audit2allow` |
| **Pakiety** | instalacje / aktualizacje / błędy instalacji, niezgodność wersji |
| **Wejście / ekran** | błędy dotyku, zmiany wyświetlaczy, timeouty input dispatchera |

### 5.3 Dumpsys — analizy

Najpierw **splitter** dzieli plik na sekcje usług, potem **rejestr parserów** zamienia znane usługi na struktury. Nieznane sekcje trafiają do parsera ogólnego (wykrywa pary klucz–wartość i tabele) i są dostępne jako surowy tekst z wyszukiwaniem.

| Usługa | Wynik analizy |
|---|---|
| `meminfo` | ranking procesów po PSS/RSS, podsumowanie RAM, podejrzenie wycieku (gdy jest kilka zrzutów w czasie) |
| `cpuinfo` | najwięksi konsumenci CPU, load average, iowait |
| `activity` | stos aktywności, historia ANR / crashy, procesy z `oom_adj`, usługi, zaległości kolejki broadcastów |
| `package` | inwentarz aplikacji i wersji, uprawnienia |
| `gfxinfo` / `SurfaceFlinger` | % zacinających się klatek, percentyle czasu klatki per aplikacja |
| `batterystats` / `power` | wake locki, stan zasilania |
| `audio` / `media.audio_flinger` / `media.audio_policy` | stos focusu, aktywne strumienie, routing, głośności |
| `bluetooth_manager` | stan adaptera, sparowane urządzenia, stan profili |
| `car_service` | stan zasilania, właściwości VHAL, użytkownicy, driving state |
| `thermalservice` | temperatury, status throttlingu |
| `connectivity` / `wifi` | stan sieci |
| `window` / `display` / `input` | okna, wyświetlacze, fokus wejścia |
| `alarm` / `jobscheduler` | nadmiarowe alarmy i joby |

Gdy jest i logcat, i dumpsys (np. w bugreporcie), wyniki są **łączone**: np. proces z crash-loopem w logcacie + jego zużycie pamięci z `meminfo`.

### 5.4 Korelacja i oś czasu

- Jedna oś czasu z torami: boot, crash/ANR, procesy, zasilanie, BT, audio, sieć, kernel.
- **Reguły korelacji**: „X w ciągu T sekund przed Y” — np. LMK kill → crash aplikacji, rozłączenie BT → ANR w aplikacji telefonu, `SHUTDOWN_PREPARE` → crash podczas usypiania.
- **Health score** (0–100) całości i per obszar, ważony liczbą i wagą findingów.

### 5.5 Silnik reguł (rozszerzalność bez kodu)

Reguły w YAML, wbudowane + własne (np. tagi specyficzne dla projektu):

```yaml
- id: bt.hfp.connect_timeout
  category: bluetooth
  severity: high
  title: "Timeout połączenia HFP"
  match:
    tag: ["HeadsetClientStateMachine", "HfpClient*"]
    level: ">=W"
    message: 'Connection timeout.*device=(?P<mac>[0-9A-F:]{17})'
  group_by: [mac]
  threshold: { count: ">=1" }
  hint: "Sprawdź, czy telefon nie odrzucił SLC; zobacz poprzedzające wpisy BtGatt/AdapterService."

- id: car.power.no_resume
  type: sequence           # typy: match | threshold | sequence | absence | rate
  steps:
    - { tag: CarPowerManagementService, message: 'SUSPEND_ENTER' }
    - { tag: CarPowerManagementService, message: 'SUSPEND_EXIT', within: 30s, expect: absent }
  severity: critical
```

Typy reguł: **match** (pojedynczy wpis), **threshold** (N wystąpień w oknie czasu), **sequence** (A, potem B w czasie T), **absence** (oczekiwane zdarzenie nie wystąpiło), **rate** (skok częstotliwości). Do reguł jest CLI `ala rules test reguła.yaml log.txt`, żeby testować je przed dodaniem.

---

## 6. Interfejs użytkownika

1. **Start**: przeciągnij i upuść plik(i) / archiwum → pasek postępu (parsowanie, analiza) przez WebSocket. Lista ostatnich sesji.
2. **Dashboard**: info o urządzeniu i buildzie, zakres czasu, liczba bootów, health score, liczniki findingów per waga i kategoria, top 10 problemów, wykres częstotliwości logów per poziom w czasie.
3. **Problemy (Findings)**: tabela z filtrami (waga, kategoria, proces), szczegóły z dowodem w logu, wskazówką i powiązanymi problemami; przyciski „pokaż w logu”, „kopiuj jako zgłoszenie Jira”, „oznacz jako znany / ignoruj”.
4. **Przeglądarka logów** (serce narzędzia):
   - wirtualizowana lista, płynna przy 10M+ linii (stronicowanie po stronie serwera),
   - filtry: poziom, tag, PID/proces, zakres czasu, boot, regex, plus prosty język zapytań: `level>=E tag:Bt* proc:com.android.phone "timeout" -tag:chatty`,
   - kolorowe podświetlenia definiowane przez użytkownika, zakładki, „pokaż kontekst ±N linii”, zwijane stack trace'y,
   - zapisywane presety filtrów, eksport przefiltrowanego widoku.
5. **Oś czasu**: tory zdarzeń z zoomem; klik → skok do logu.
6. **Crashe i ANR**: zgrupowane sygnatury, stack trace z podświetleniem ramek aplikacji, histogram wystąpień w czasie.
7. **Eksplorator dumpsys**: drzewo usług, dedykowane widoki dla znanych usług (tabele, wykresy), surowy tekst z wyszukiwaniem.
8. **Porównanie**: dwa logi (np. przebieg OK vs. przebieg z błędem, stary vs. nowy build) → nowe / zniknięte sygnatury problemów, zmiany statystyk tagów i KPI bootu.
9. **Statystyki**: top tagi / procesy, rozkłady, burze logów.

Ciemny i jasny motyw, skróty klawiszowe (Ctrl+F, `n`/`p` następny/poprzedni problem, `g` skok do czasu).

---

## 7. CLI i integracja z CI

```bash
ala analyze bugreport.zip -o raport.html              # pełny raport HTML
ala analyze logcat.txt --format json -o wynik.json
ala analyze logcat.txt --fail-on high                 # kod wyjścia != 0 przy problemach ≥ high
ala analyze logcat.txt --junit wynik.xml               # findingi jako testy JUnit (Jenkins)
ala compare ok.txt fail.txt -o diff.html
ala serve                                              # UI w przeglądarce
ala rules list | ala rules test moja_regula.yaml log.txt
ala anonymize log.txt -o log_anon.txt                  # usunięcie danych osobowych
```

**Biblioteka Robot Framework** (późniejsza faza) — słowa kluczowe typu `Analyze Logcat`, `Logcat Should Not Contain Crashes`, `Finding Count Should Be  category=bluetooth  severity=high  expected=0`, żeby testy na stanowisku same sprawdzały logi po każdym teście.

---

## 8. Prywatność i anonimizacja

Logi (szczególnie z Bluetooth i synchronizacji telefonu) zawierają dane osobowe: adresy MAC, numery telefonów, kontakty, IMEI, VIN, e-maile, lokalizacje.

- Wszystko działa **lokalnie**, bez wysyłania danych.
- Funkcja **anonimizacji** (UI i CLI): spójne maskowanie (ten sam MAC → ten sam pseudonim, więc korelacja dalej działa) przed eksportem raportu lub udostępnieniem.
- Opcjonalne podsumowanie AI (faza 7) **domyślnie wyłączone**, uruchamiane tylko na zanonimizowanych danych i za wyraźną zgodą.

---

## 9. Wydajność — cele

| Metryka | Cel |
|---|---|
| Parsowanie + analiza logcatu 1 GB (~8 mln linii) | < 60 s |
| Logcat 50 MB | < 5 s |
| Pamięć RAM przy 1 GB logu | < 2 GB |
| Przewijanie / filtrowanie w UI | < 200 ms odpowiedzi |

Środki: strumieniowe parsowanie, prekompilowane regexy z szybkim prefiltrem po tagu, wsadowy zapis do DuckDB (Arrow), analizatory równolegle po fazie parsowania, cache wyników sesji (ponowne otwarcie bez ponownej analizy). Jeśli Python okaże się wąskim gardłem, parser logcatu można przepisać w Rust (PyO3) bez zmiany reszty.

---

## 10. Testy i jakość

- **Fixtures**: biblioteka prawdziwych, zanonimizowanych logów (z różnych wersji Androida i urządzeń) + **testy golden** (oczekiwana lista findingów).
- Testy jednostkowe każdego parsera i reguły; testy property-based dla parsera logcatu (losowe, uszkodzone linie).
- **Generator syntetycznych logów** do testów wydajności (1 GB+).
- Testy E2E UI (Playwright).
- CI: lint (ruff, mypy, eslint), testy, budowa `.exe`.

---

## 11. Etapy realizacji

| Faza | Zakres | Efekt |
|---|---|---|
| **0. Fundament** | repo, struktura, CI, model danych, zbiór przykładowych logów | szkielet gotowy do pracy |
| **1. MVP silnika** | ingest + auto-detekcja, parser logcatu (wszystkie formaty), normalizacja czasu/bootów/PID, DuckDB, analizatory: crash, native crash, ANR, LMK, restarty, statystyki; CLI `analyze` → HTML/JSON | pierwsza użyteczna analiza z linii poleceń |
| **2. UI + tryb na żywo** | FastAPI, dashboard, lista problemów, przeglądarka logów z filtrami i językiem zapytań; adb: lista urządzeń, strumień logcata z analizą przyrostową, okresowe zrzuty dumpsys, nagrywanie sesji, `ala live` / `ala devices` | praca z plikiem albo z podpiętym urządzeniem |
| **3. Dumpsys** | splitter, parsery: meminfo, cpuinfo, activity, package, gfxinfo + parser ogólny; eksplorator dumpsys | analiza dumpsys |
| **4. Bugreport i kernel** | bugreport.zip, getprop, dmesg, tombstone'y, traces.txt; łączona oś czasu i korelacja | pełny obraz z jednego pliku |
| **5. Domeny + reguły** | silnik reguł YAML (5 typów), moduły: Bluetooth, Audio, Car/VHAL, Power, Thermal, SELinux, Wi-Fi; dumpsys dla tych usług | „wiedza ekspercka” w narzędziu |
| **6. Porównanie i CI** | `compare`, `--fail-on`, JUnit XML, eksport do Jiry, anonimizacja, biblioteka Robot Framework | wpięcie w proces testowy |
| **7. Rozszerzenia** | opcjonalne podsumowanie AI, pakowanie `.exe`, ewentualny parser w Rust | wygoda i skala |

Fazy 1–2 dają już realnie przydatne narzędzie; każda kolejna dokłada niezależny moduł.

---

## 12. Otwarte decyzje

1. **Stos technologiczny** — rekomendacja: Python + DuckDB + React (lokalny web UI). Alternatywy: PySide6 (desktop) lub Tauri/Rust.
2. **Główny cel**: Android Automotive (head unity IVI) czy ogólnie telefony / dowolny Android? To wpływa na kolejność modułów domenowych w fazie 5.
3. **Typowe rozmiary plików** — kilka MB czy setki MB/GB? To wpływa na nacisk na wydajność już w MVP.
4. **Użytkownicy**: tylko Ty czy cały zespół? Czy integracja z Jenkinsem / Robot Framework jest priorytetem?
5. **Przykładowe logi**: potrzebujemy kilku prawdziwych logcatów / dumpsysów / bugreportów (z typowymi problemami) jako fixtures.
6. **AI**: czy w ogóle rozważać podsumowania przez model językowy, biorąc pod uwagę politykę firmy dotyczącą danych?
