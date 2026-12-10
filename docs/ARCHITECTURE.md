# Architektura

Dokument opisuje, jak dane płyną przez narzędzie: od pliku albo strumienia adb, przez parsery i analizatory, do raportu, API i interfejsu w przeglądarce. Ścieżki plików są podane względem katalogu głównego repozytorium. Kod jest nadal rozwijany, więc szczegóły (nazwy funkcji pomocniczych, kolejność kroków) mogą się nieco przesuwać; opis trzyma się poziomu modułów i funkcji publicznych.

Spis treści:

1. [Przegląd](#1-przegląd)
2. [Potok przetwarzania plików](#2-potok-przetwarzania-plików)
3. [Moduły backendu](#3-moduły-backendu)
4. [Model danych (`ala/model`)](#4-model-danych-alamodel)
5. [Magazyn DuckDB](#5-magazyn-duckdb)
6. [Analizatory i korelacja](#6-analizatory-i-korelacja)
7. [Raporty, API i UI](#7-raporty-api-i-ui)
8. [Tryb na żywo i wątki](#8-tryb-na-żywo-i-wątki)
9. [Sesje i foldery sesji (`ALA_HOME`)](#9-sesje-i-foldery-sesji-ala_home)
10. [Różnice względem planu](#10-różnice-względem-planu)

---

## 1. Przegląd

Narzędzie składa się z:

- **backendu w Pythonie** (pakiet `ala` w `backend/ala`): parsowanie, normalizacja, zapis do DuckDB, analizatory, korelacja, raporty, REST API (FastAPI), tryb na żywo przez adb, CLI (Typer),
- **frontendu** (React + TypeScript + Vite, `frontend/src`): jednostronicowa aplikacja, która rozmawia z API przez `/api/...`. Zbudowany frontend (`frontend/dist`) serwuje ten sam proces co API (`ala serve`).

```mermaid
flowchart LR
    subgraph Wejścia
        F[Pliki: logcat, dumpsys,<br/>bugreport .zip/.txt, dmesg,<br/>tombstone, traces/anr_*]
        D[Urządzenie przez adb<br/>logcat + dumpsys + getprop]
    end
    subgraph Backend [backend/ala]
        E[engine.analyze<br/>potok plikowy]
        L[live.LiveSession<br/>potok na żywo]
        S[(DuckDB<br/>session.duckdb)]
        R[report<br/>HTML / JSON]
        A[api.app<br/>FastAPI]
        C[cli<br/>Typer]
    end
    UI[Frontend React<br/>frontend/dist]

    F --> E --> S
    D --> L --> S
    E --> R
    L --> R
    C --> E
    C --> L
    A --> E
    A --> L
    A --> S
    UI <-->|/api/...| A
```

Trzy sposoby użycia dzielą ten sam kod analizy:

| Sposób | Punkt wejścia | Gdzie zapisuje |
|---|---|---|
| `ala analyze` (CLI) | `ala.cli.analyze` → `ala.engine.analyze` | DuckDB w pamięci (albo plik z `--db`); raport tylko z `-o` |
| UI / API, plik | `POST /api/sessions` → `ala.api.sessions.FileSession` → `ala.engine.analyze` | folder sesji w `ALA_HOME` |
| UI / API / CLI, na żywo | `POST /api/live` albo `ala live` → `ala.live.session.LiveSession` | folder sesji w `ALA_HOME` |

## 2. Potok przetwarzania plików

Funkcja `analyze()` w `backend/ala/engine.py` przyjmuje listę ścieżek i zwraca `AnalysisResult(session, store)`. Wewnątrz działa klasa `_Pipeline`.

```mermaid
flowchart TD
    P[ścieżki] --> X[ingest.expand_inputs<br/>katalogi, .zip, .gz, rotacja]
    X --> DET[ingest.detect<br/>kodowanie + rodzaj + format]
    DET -->|LOGCAT| LC[parsers.logcat.LogcatParser]
    DET -->|BUGREPORT| BR[parsers.bugreport.index_bugreport<br/>→ sekcje do właściwych parserów]
    DET -->|DUMPSYS| DS[parsers.dumpsys.split_dumpsys<br/>+ parse_section]
    DET -->|KERNEL| KE[parsers.kernel.parse_dmesg]
    DET -->|TOMBSTONE| TB[parsers.tombstone.parse_tombstone<br/>+ warianty crash reporterów]
    DET -->|ANR_TRACES| TR[parsers.anr.parse_traces]
    DET -->|nieznany| UN[InputFile.note =<br/>'unrecognized file format']

    LC --> CON
    KE --> CON
    BR --> CON
    TB -->|raport Java| CON
    CON[_Pipeline.consume<br/>dla każdego LogEntry] --> N[normalize.Normalizer.process<br/>ts_ns, boot_id, process]
    N --> W[store.LogWriter.add<br/>wsadowy zapis Arrow → DuckDB]
    N --> FEED[analyzer.feed<br/>wg tag_filter]

    DS --> SEC[(tabela dumpsys)]
    BR --> SEC
    TB -->|tekst raportu| SEC
    TR -->|tekst śladów| SEC
    TB --> TOMBS[lista Tombstone]
    TR --> TRC[lista śladów ANR]

    W --> FIN
    FEED --> FIN
    SEC --> FIN
    TOMBS --> FIN
    TRC --> FIN
    FIN[_Pipeline._finish] --> APN[Store.apply_process_names]
    APN --> FZ[analyzer.finalize ×N<br/>AnalysisContext]
    FZ --> MG[engine.merge_findings]
    MG --> CR[correlate.correlate]
    CR --> SES[Session: findings, timeline,<br/>boots, clock_jumps, device]
```

Kroki szczegółowo:

1. **Rozwinięcie wejść** – `ingest.expand_inputs` (`backend/ala/ingest/source.py`) zamienia katalogi (rekurencyjnie, posortowane), archiwa `.zip` (każdy członek osobno, z pominięciem binariów) i pliki `.gz` na listę `InputSource`, porządkuje pliki rotowane (`logcat.3, logcat.2, logcat.1, logcat`). Szczegóły: [FORMATS.md](FORMATS.md#3-archiwa-katalogi-i-pliki-rotowane).
2. **Detekcja** – `ingest.detect` czyta pierwsze 64 KiB, wybiera kodowanie (`sniff_encoding`) i rodzaj/format (`detect_lines`). Wynik: `Detection(kind, format, encoding, confidence)`. Każde wejście trafia do `Session.inputs` jako `InputFile` (z liczbą linii i notatką).
3. **Parsowanie** według rodzaju (metody `_logcat_file`, `_dumpsys_file`, `_bugreport`, `_kernel_file`, `_tombstone_file`, `_traces_file` w `_Pipeline`). Logi liniowe (logcat, dmesg, sekcje logcata z bugreportu, raporty Java z crash reporterów) stają się strumieniem `LogEntry`. Teksty niebędące logiem (dumpsys, sekcje bugreportu, tombstone'y, ślady ANR) stają się `DumpsysSection` i trafiają do tabeli `dumpsys`, żeby były widoczne w UI i mogły służyć jako dowód (evidence) findingów.
4. **Konsumpcja wpisów** – `_Pipeline.consume` dla każdego wpisu: `Normalizer.process` (czas, boot, nazwa procesu), `LogWriter.add` (zapis), `feed` do analizatorów, których `tag_filter` zawiera tag wpisu, oraz do analizatorów bez filtra (`tag_filter is None`). Co 100 000 wpisów wywoływany jest callback postępu (używa go CLI i `FileSession`).
5. **Zakończenie** (`_Pipeline._finish`): opróżnienie bufora zapisu, `Store.apply_process_names` (uzupełnia `process` w liniach zapisanych zanim nazwa PID-u była znana), przepisanie bootów, skoków zegara i zakresu czasu do `Session`, wywołanie `finalize()` każdego analizatora z `AnalysisContext`, scalenie findingów (`merge_findings`), posortowanie osi czasu i korelacja (`correlate.correlate`).

Analiza jest **jednoprzebiegowa i strumieniowa**: plik logcata nie jest wczytywany do pamięci w całości (czytany linia po linii przez `open_text`). Wyjątki: pliki dumpsys, tombstone'y, ślady ANR i pojedyncze sekcje bugreportu są czytane jako tekst w całości (są małe). Bugreport jest najpierw indeksowany jednym przebiegiem (`index_bugreport` zapamiętuje tylko zakresy linii), a każda sekcja jest potem czytana ponownie.

## 3. Moduły backendu

| Moduł | Plik(i) | Odpowiedzialność |
|---|---|---|
| `ala.cli` | `backend/ala/cli.py` | CLI Typer: `analyze`, `detect`, `devices`, `live`, `serve`; kody wyjścia (`EXIT_FINDINGS = 1`, `EXIT_NO_INPUT = 2`). `python -m ala` (`backend/ala/__main__.py`) uruchamia tę samą aplikację. |
| `ala.engine` | `backend/ala/engine.py` | Potok plikowy (`analyze`, `_Pipeline`), routing sekcji bugreportu, `merge_findings`. |
| `ala.ingest` | `backend/ala/ingest/source.py`, `detect.py` | `InputSource`, rozwijanie katalogów i archiwów, kolejność plików rotowanych, kodowanie, detekcja rodzaju i formatu. |
| `ala.parsers.logcat` | `backend/ala/parsers/logcat/formats.py`, `parser.py` | Wyrażenia regularne dla formatów `-v`, `LogcatParser` (pliki), `LineFeeder` (linia po linii, także na żywo), grupowanie wielolinijkowych wpisów. |
| `ala.parsers.dumpsys` | `backend/ala/parsers/dumpsys/splitter.py`, `parsers.py`, `domains.py`, `__init__.py` | Podział pełnego dumpsys na usługi, rozpoznawanie pojedynczej usługi, rejestr parserów (`PARSERS`), `parse_section` odporne na błędy parsera. |
| `ala.parsers.bugreport` | `backend/ala/parsers/bugreport.py` | Indeks sekcji tekstu `dumpstate` (`index_bugreport`), klasyfikacja sekcji (`BugreportSection.kind`). |
| `ala.parsers.kernel` | `backend/ala/parsers/kernel/__init__.py` | `parse_dmesg`: `dmesg` i `dmesg -T` → `LogEntry` z tagiem `kernel`. |
| `ala.parsers.tombstone` | `backend/ala/parsers/tombstone/__init__.py` | `Tombstone` (wspólny dla plików tombstone i zrzutu `DEBUG` w logcacie), `parse_tombstone`, `java_report_entries` (raporty Java crash reporterów). |
| `ala.parsers.anr` | `backend/ala/parsers/anr/__init__.py` | `parse_traces`: procesy, wątki, stosy, blokady, wykrywanie zakleszczenia z udziałem wątku main. |
| `ala.parsers.props` | `backend/ala/parsers/props/__init__.py` | `parse_getprop`: `[klucz]: [wartość]`. |
| `ala.normalize` | `backend/ala/normalize/normalizer.py` | `Normalizer`: znaczniki czasu → ns, wnioskowanie roku, skoki zegara, segmentacja bootów, PID → proces. |
| `ala.store` | `backend/ala/store/duck.py` | `Store` (DuckDB), `LogWriter` (wsadowy zapis przez Arrow), zapytania do logów, statystyk i sekcji dumpsys. |
| `ala.analyzers` | `backend/ala/analyzers/*.py` | Kontrakt `Analyzer`/`BaseAnalyzer`, `AnalysisContext`, wbudowane analizatory (`default_analyzers()`), wspólne pomocniki (`common.py`). |
| `ala.correlate` | `backend/ala/correlate/__init__.py` | Powiązania między findingami (`related`) i kontekst w opisach. |
| `ala.report` | `backend/ala/report/data.py`, `render.py`, `text.py`, `compare.py`, `templates/*.j2` | Dane raportu (`report_data`), JSON, samodzielny plik HTML (Jinja2, wspólne style w `_style.html.j2`), Markdown, JUnit XML, tekst do Jiry (`text.py`), porównanie dwóch analiz (`compare.py` + `compare.html.j2`; `compare_reports` działa na danych raportu i magazynie, więc porównuje też sesje na żywo i otwarte z dysku), health score (`health.py`). |
| `ala.anonymize` | `backend/ala/anonymize.py` | `Anonymizer`: wzorce danych osobowych i spójne pseudonimy (`text`, `data` dla zagnieżdżonych danych raportu); używany przez `ala anonymize`, `--anonymize` raportów i API. |
| `ala.baseline` | `backend/ala/baseline.py` | Znane problemy: wczytanie i walidacja pliku YAML, dopasowanie po `id` / `rule` / `title` / `process`, wygasanie (`until`), oznaczanie `known` w danych raportu, edycja z UI (`add`, `remove`). |
| `ala.robot` | `backend/ala/robot.py` | Biblioteka Robot Framework `AndroidLogAnalyzer` (analiza plików i na żywo, znaczniki `since`, asercje); [ROBOT_FRAMEWORK.md](ROBOT_FRAMEWORK.md). |
| `ala.api` | `backend/ala/api/app.py`, `sessions.py` | FastAPI (`create_app`), menedżer sesji (`SessionManager`, `FileSession`, `LiveHandle`, `StoredSession`). |
| `ala.live` | `backend/ala/live/adb.py`, `session.py` | Klient adb tylko do odczytu (`Adb`, `ensure_read_only`), sesja na żywo (`LiveSession`, `LiveOptions`). |
| `ala.query` | `backend/ala/query.py` | Język zapytań przeglądarki logów → klauzula SQL `WHERE` z parametrami. |
| `ala.trends` | `backend/ala/trends.py` | Serie czasowe pamięci i CPU z kolejnych zrzutów meminfo/cpuinfo (wykresy w *Overview*). |
| `ala.timefmt` | `backend/ala/timefmt.py` | Arytmetyka dat bez stref czasowych (`wall_to_ns`), formatowanie czasu i czasu trwania. |
| `ala.workspace` | `backend/ala/workspace.py` | Katalog danych (`ALA_HOME` lub `~/.ala`) i tworzenie folderów sesji. |
| `ala.rules` | `backend/ala/rules/spec.py`, `engine.py`, `builtin/*.yaml` | Silnik reguł YAML: wczytywanie i walidacja (`load_rules`: wbudowane, `ALA_RULES`, `--rules`), `RuleAnalyzer` wykonujący wszystkie reguły w jednym przebiegu, wbudowane reguły domenowe. Format: [RULES.md](RULES.md). |

## 4. Model danych (`ala/model`)

Wszystkie typy to `dataclass` (`slots=True`), współdzielone przez parsery, analizatory, magazyn i raporty.

### 4.1 Wyliczenia (`backend/ala/model/enums.py`)

| Typ | Wartości | Uwagi |
|---|---|---|
| `Level` (`IntEnum`) | `VERBOSE=2`, `DEBUG=3`, `INFO=4`, `WARN=5`, `ERROR=6`, `FATAL=7`, `SILENT=8` | Wartości jak `android_LogPriority`, więc sortują się naturalnie. Litera `A` (assert) to `FATAL`. W DuckDB zapisywana jest liczba. |
| `Severity` (`IntEnum`) | `INFO=0`, `LOW=1`, `MEDIUM=2`, `HIGH=3`, `CRITICAL=4` | Porównywalne (`severity >= Severity.HIGH`); `Severity.parse("high")`. |
| `SourceKind` (`StrEnum`) | `logcat`, `dumpsys`, `bugreport`, `kernel`, `tombstone`, `anr_traces`, `props` | `props` istnieje w modelu, ale detekcja nie zwraca go dla osobnych plików (getprop jest czytany tylko z bugreportu i w trybie na żywo). |
| `LogBuffer` (`StrEnum`) | `main`, `system`, `crash`, `events`, `radio`, `kernel`, `security`, `stats`, `unknown` | Ustawiany z linii `--------- beginning of <buffer>`; wpisy z `dmesg` mają `kernel`. |
| `Category` (`StrEnum`) | `crash`, `native_crash`, `anr`, `system`, `boot`, `process`, `memory`, `performance`, `binder`, `strict_mode`, `logging`, `bluetooth`, `audio`, `car`, `power`, `thermal`, `network`, `selinux`, `package`, `input_display`, `other` | Wbudowane analizatory i reguły YAML używają wszystkich kategorii; `other` jest przeznaczona dla własnych reguł bez lepiej pasującej kategorii. |

### 4.2 Wpisy (`backend/ala/model/entries.py`)

`LogEntry` – jedna linia logu (jeden wiersz tabeli `log`):

| Pole | Typ | Skąd |
|---|---|---|
| `ts_raw` | `str` | Znacznik czasu dokładnie jak w pliku (parser); pusty dla formatów bez czasu (`brief`, `tag`, `process`) i dla zwykłego `dmesg`. |
| `level`, `tag`, `message` | | Parser. |
| `source_file`, `line_no` | | Nazwa wejścia (np. `logs.zip!logcat.txt`) i numer linii (od 1) – podstawa dowodów (evidence). |
| `pid`, `tid`, `uid` | `int \| None`, `str \| None` | Parser, jeśli format je zawiera. |
| `buffer` | `LogBuffer` | Separator `--------- beginning of …`. |
| `ts_ns` | `int \| None` | Normalizer: nanosekundy od epoki (zegar ścienny traktowany jak UTC, bez konwersji strefy) albo od startu (`monotonic`). |
| `boot_id` | `int \| None` | Normalizer: numer segmentu bootu (od 0). |
| `process` | `str \| None` | Normalizer (PID → nazwa), uzupełniane później przez `Store.apply_process_names`. |
| `group_id` | `int \| None` | Parser: linie jednego wywołania `Log.x()` (np. stack trace) mają ten sam numer. |

`DumpsysSection` – tekst jednej usługi dumpsys albo innej sekcji tekstowej (sekcji bugreportu, tombstone'a, śladów ANR): `service`, `raw_text`, `source_file`, `start_line`, `end_line`, `time` (czas zrzutu, jeśli znany), `parsed` (słownik z kluczem `kind` albo `None`).

### 4.3 Wyniki (`backend/ala/model/findings.py`)

`Finding` – jeden problem, możliwie zagregowany z wielu wystąpień:

| Pole | Opis |
|---|---|
| `rule_id` | Identyfikator reguły, np. `crash.java` (pełna lista: [ANALYZERS.md](ANALYZERS.md)). |
| `category`, `severity`, `title`, `description`, `hint` | Opis dla człowieka (teksty po angielsku). |
| `signature` | Klucz grupowania duplikatów. |
| `id` (właściwość) | `f"{rule_id}:{signature}"` – stabilny identyfikator; ten sam problem w tym samym logu zawsze ma ten sam `id`. |
| `count` | Liczba wystąpień (≥ 1). |
| `first_ts_ns`, `last_ts_ns` | Zakres czasu (opcjonalny). |
| `process` | Proces/pakiet, jeśli dotyczy. |
| `evidence` | Lista `Evidence(source_file, start_line, end_line)` – zakresy linii (włącznie, od 1). |
| `related` | Identyfikatory powiązanych findingów (wypełnia korelacja). |
| `tags` | Lista tagów; obecnie nieużywana przez analizatory. |

`Finding.merge(other)` dodaje `count`, bierze wyższą wagę, poszerza zakres czasu i dokleja nowe zakresy evidence. `TimelineEvent(ts_ns, lane, kind, label, finding_id)` – punkt na osi czasu.

### 4.4 Sesja (`backend/ala/model/session.py`)

| Typ | Zawartość |
|---|---|
| `Session` | `id`, `inputs: list[InputFile]`, `device: DeviceInfo`, `findings`, `timeline`, `boots: list[BootSegment]`, `clock_jumps: list[ClockJump]`, `dumpsys: list[DumpsysSection]`, `clock: ClockKind`, `start_ts_ns`, `end_ts_ns`, `entry_count`; metoda `findings_at_least(severity)`. |
| `InputFile` | `path`, `kind`, `format`, `encoding`, `size_bytes`, `lines_total`, `lines_parsed`, `lines_continuation`, `lines_skipped`, `note`. |
| `DeviceInfo` | `build_fingerprint`, `android_version`, `sdk_int`, `manufacturer`, `model`, `kernel_version`, `timezone` (z nagłówka bugreportu, `getprop` albo tombstone'a). |
| `BootSegment` | `boot_id`, `source_file`, `first_line`, `last_source_file`, `last_line`, `started_in_log`, `start_ts_ns`, `end_ts_ns`, `entry_count`, `max_stage`, `enable_screen_ms`, `boot_completed`. |
| `ClockJump` | `source_file`, `line_no`, `from_ts_ns`, `to_ts_ns`, `delta_ns`. |
| `ClockKind` | `wall` (data i godzina z urządzenia, bez konwersji strefy), `epoch`, `monotonic`. |

## 5. Magazyn DuckDB

`Store` (`backend/ala/store/duck.py`) to jedna baza DuckDB na sesję: plik `session.duckdb` w folderze sesji, plik z `--db` albo baza w pamięci (`:memory:`) dla `ala analyze` bez `--db`. Schemat tworzony przy otwarciu (`CREATE TABLE IF NOT EXISTS`):

```sql
CREATE TABLE log (
    id BIGINT, ts_ns BIGINT, ts_raw VARCHAR, boot_id INTEGER, buffer VARCHAR,
    level TINYINT, pid INTEGER, tid INTEGER, uid VARCHAR, process VARCHAR,
    tag VARCHAR, message VARCHAR, source_file VARCHAR, line_no INTEGER, group_id BIGINT
);
CREATE TABLE procs (boot_id INTEGER, pid INTEGER, process VARCHAR);
CREATE TABLE dumpsys (
    idx INTEGER, source_file VARCHAR, service VARCHAR, start_line INTEGER, end_line INTEGER,
    time VARCHAR, raw_text VARCHAR, parsed VARCHAR
);
```

| Tabela | Zawartość | Kto pisze | Kto czyta |
|---|---|---|---|
| `log` | Każdy `LogEntry`. `id` rośnie w kolejności konsumpcji (dla bugreportu: po scaleniu buforów po czasie). `level` to liczba z `Level`. | `LogWriter` (wsady po 100 000 wierszy, w trybie na żywo 20 000; tabela Arrow rejestrowana jako `_batch` i `INSERT … SELECT`). | Przeglądarka logów (`query_logs`, `count_logs`, `locate`), evidence (`lines`), statystyki (`level_counts`, `top_tags`, `top_processes`, `per_minute`, `top_tags_between`). |
| `procs` | Mapowanie `(boot_id, pid) → process` z normalizera. | `apply_process_names`, które potem robi `UPDATE log SET process = … WHERE process IS NULL`. | Tylko ten `UPDATE`. |
| `dumpsys` | Sekcje: `idx` (kolejny numer, `count(*)` przed wstawieniem), tekst i `parsed` jako JSON w kolumnie `VARCHAR`. | `add_dumpsys` (z wątku piszącego). | `dumpsys_list` (z `json_extract_string(parsed, '$.kind')`), `dumpsys_text`, `dumpsys_parsed`, `dumpsys_by_kind` (trendy), `dumpsys_rows` (linie sekcji jako „wiersze logu” dla evidence). |

Uwagi:

- Brak indeksów; zapytania korzystają z kolumnowości DuckDB. Kolejność stronicowania to `ORDER BY id`.
- Odczyty idą przez **nowy kursor** (`Store._rows`), więc wątki API mogą czytać, gdy sesja na żywo pisze przez główne połączenie.
- `Store.lines(source_file, start, end)` najpierw szuka wierszy w `log`; gdy ich nie ma, zwraca linie z tabeli `dumpsys` (tak działają dowody wskazujące na zrzut dumpsys, tombstone albo ślady ANR).
- `LogWriter` zaczyna numerację `id` od `count(*)` istniejącej tabeli, więc ponowne użycie tego samego pliku dopisywałoby dane do starych. Dlatego `ala analyze` odrzuca `--db` wskazujące istniejący plik (zob. [USER_GUIDE.md](USER_GUIDE.md#analyze)).

## 6. Analizatory i korelacja

Kontrakt (`backend/ala/analyzers/base.py`):

```python
class Analyzer(Protocol):
    id: str
    sources: frozenset[SourceKind]
    tag_filter: frozenset[str] | None   # None = każdy wpis; pusty zbiór = żaden
    def feed(self, entry: LogEntry) -> None: ...
    def finalize(self, ctx: AnalysisContext) -> list[Finding]: ...
```

- **Routing wpisów** odbywa się wyłącznie po `tag_filter` (słownik tag → analizatory budowany raz w `_Pipeline.__post_init__` i w `LiveSession.__init__`). Pole `sources` jest deklarowane, ale potok go nie używa.
- `BaseAnalyzer` ma `tag_filter = frozenset()`, czyli domyślnie analizator nie dostaje wpisów i działa tylko w `finalize` (tak działają `BootAnalyzer` i `DumpsysAnalyzer`).
- `AnalysisContext` daje dostęp do `session` (boots, clock jumps, dumpsys, device), `store` (zapytania agregujące, np. burze logów), `tombstones`, `anr_traces` oraz metody `emit_event` (oś czasu). Pole `ctx.dumpsys` istnieje, ale potok go nie wypełnia; analizator dumpsys czyta `ctx.session.dumpsys`.
- `finalize` musi być **czyste i powtarzalne**: w trybie na żywo jest wywoływane wielokrotnie na tym samym stanie (test `test_finalize_is_repeatable`).

Po `finalize` wszystkich analizatorów:

1. `engine.merge_findings` scala findingi o tym samym `id` (`Finding.merge`) i sortuje: najpierw waga malejąco, potem findingi z czasem przed tymi bez czasu, czas rosnąco, tytuł.
2. `correlate.correlate(session)` dodaje powiązania (`related`, symetrycznie) i linie kontekstu w opisach. Nie zmienia wag i nie usuwa findingów. Reguły korelacji: [ANALYZERS.md §Korelacja](ANALYZERS.md#korelacja-alacorrelate).

Wbudowane analizatory (`default_analyzers()` w `backend/ala/analyzers/__init__.py`), w tej kolejności:

| Klasa | Plik | `tag_filter` | Reguły |
|---|---|---|---|
| `JavaCrashAnalyzer` | `java_crash.py` | `AndroidRuntime` | `crash.java` |
| `NativeCrashAnalyzer` | `native_crash.py` | `DEBUG`, `libc`, `crash_dump32`, `crash_dump64` | `crash.native` |
| `AnrAnalyzer` | `anr.py` | `ActivityManager`, `am_anr` | `anr`, `anr.deadlock` |
| `SystemServerAnalyzer` | `system.py` | `Watchdog`, `Zygote`, `zygote`, `zygote64` | `system.watchdog`, `system.framework_restart` |
| `LmkAnalyzer` | `memory.py` | `lowmemorykiller`, `lmkd` | `memory.lmk` |
| `ProcessAnalyzer` | `process.py` | `ActivityManager`, `lowmemorykiller`, `lmkd` | `process.restart_loop`, `process.service_restart` |
| `BootAnalyzer` | `boot.py` | brak wpisów | `boot.reboot`, `boot.incomplete`, `clock.jump` |
| `LoggingAnalyzer` | `logd.py` | `chatty` | `logging.dropped`, `logging.chatty`, `logging.storm` |
| `DumpsysAnalyzer` | `dumpsys.py` | brak wpisów | `dumpsys.meminfo.low_free_ram`, `dumpsys.meminfo.growth`, `dumpsys.cpuinfo.high_cpu`, `dumpsys.cpuinfo.iowait`, `dumpsys.gfxinfo.jank` |
| `KernelAnalyzer` | `kernel.py` | `kernel`, `init` | `kernel.*`, `init.service_crash` |
| `SelinuxAnalyzer` | `selinux.py` | `None` (każdy wpis; szybki test `"avc:" in message`) | `selinux.denial`, `selinux.policy_proposal` |
| `RuleAnalyzer` | `ala/rules/engine.py` | suma dokładnych tagów reguł, albo `None`, gdy któraś reguła ma wzorzec tagu lub nie ma tagu | reguły YAML (wbudowane + `ALA_RULES` + `--rules`) |

## 7. Raporty, API i UI

```mermaid
flowchart LR
    SES[Session + Store] --> RD[report.data.report_data<br/>słownik]
    RD --> JS[render.to_json<br/>+ linie evidence]
    RD --> HT[render.render_html<br/>Jinja2 + linie evidence + wykres]
    RD --> META[meta.json<br/>w folderze sesji]
    RD --> API[GET /api/sessions/id]
    API --> UI[Frontend]
    HT --> APIH[GET /api/sessions/id/report.html]
```

- `report_data(session, store, with_lines=False)` (`backend/ala/report/data.py`) buduje słownik z kluczami `tool`, `session`, `inputs`, `boots`, `summary`, `findings`, `stats`, `timeline`. `with_lines=True` (JSON z CLI) dokłada do findingów pole `lines` (do 40 linii dowodu, `EVIDENCE_LINES`). Ten sam słownik zwraca API i zapisuje `meta.json`.
- `render_html` (`backend/ala/report/render.py`) dodaje linie dowodów, czas wygenerowania i wykres linii na minutę (SVG, `rate_chart`), renderuje `templates/report.html.j2`. Wynik to jeden plik HTML bez zewnętrznych zasobów i bez skryptów.
- API (`backend/ala/api/app.py`) jest opisane w [API.md](API.md). Fabryka `create_app(manager, ui_dir, adb)` pozwala w testach podać własny `SessionManager` i udawane adb.
- Frontend (`frontend/src`):

| Plik | Rola |
|---|---|
| `main.tsx`, `App.tsx` | Start aplikacji, sprawdzenie `/api/health`, plakietka stanu backendu, wybór strony. |
| `route.ts` | Routing po hashu: `#/` (Home) i `#/session/<id>/<tab>`, zakładki `overview`, `findings`, `timeline`, `log`, `dumpsys`. |
| `api.ts` | Typy odpowiedzi i klient `fetch` dla wszystkich endpointów; błąd HTTP z polem `detail` staje się `ApiError`. |
| `components/Home.tsx` | Otwieranie plików (przeciągnij i upuść), urządzenie na żywo, ostatnie sesje. |
| `components/SessionView.tsx` | Nagłówek sesji, odpytywanie statusu co 1 s (`POLL_MS`) dla aktywnych sesji, ponowne pobranie raportu przy zmianie `version`, zakładki. |
| `components/Overview.tsx`, `Charts.tsx` | Karty, wagi, urządzenie, wykres linii na minutę, trendy pamięci/CPU, statystyki, boots, inputs. |
| `components/Findings.tsx` | Lista findingów z filtrami, dowody, powiązania, *Show in log*. |
| `components/TimelineView.tsx` | Oś czasu na torach. |
| `components/LogView.tsx` | Wirtualizowana przeglądarka logów (`@tanstack/react-virtual`), strony po 200 wierszy. |
| `components/DumpsysView.tsx` | Lista sekcji, widok *Summary* (tabele dla meminfo/cpuinfo/gfxinfo/package/activity) i *Raw*. |
| `format.ts` | Formatowanie liczb, rozmiarów, poziomów; `buildQuery` łączy listę poziomów z zapytaniem. |

Opis ekranów z perspektywy użytkownika: [USER_GUIDE.md §Interfejs w przeglądarce](USER_GUIDE.md#5-interfejs-w-przeglądarce).

## 8. Tryb na żywo i wątki

`LiveSession` (`backend/ala/live/session.py`) używa tych samych klas co potok plikowy (`LogcatParser.feeder`, `Normalizer`, analizatory, `Store`), ale przetwarza strumień linia po linii i przelicza findingi okresowo.

```mermaid
sequenceDiagram
    participant API as Wątek API / CLI
    participant LC as ala-logcat-<id>
    participant TK as ala-tick-<id>
    participant DS as ala-dumpsys-<id>
    participant ADB as adb (proces)
    participant DB as Store (DuckDB)

    API->>LC: start()
    API->>TK: start()
    API->>DS: start()
    LC->>ADB: adb -s S shell getprop
    LC->>LC: getprop.txt, DeviceInfo
    LC->>ADB: adb -s S logcat -b all -v threadtime -v year
    loop każda linia
        ADB-->>LC: linia
        LC->>LC: zapis do logcat.txt
        LC->>LC: [RLock] feeder → Normalizer → LogWriter.add → analyzer.feed
    end
    loop co tick_s = 1 s
        TK->>DB: [RLock] LogWriter.flush, flush logcat.txt
        TK->>TK: [RLock] co ≥ 2 s, jeśli są nowe dane: _recompute()<br/>finalize ×N → merge → correlate
        TK-->>API: on_finding(nowe lub urosłe findingi) – poza blokadą
    end
    loop co dumpsys_interval_s
        DS->>ADB: adb -s S shell dumpsys <usługa>
        DS->>DS: dumpsys/<czas>_<usługa>.txt, parse_section
        DS->>DB: [RLock] add_dumpsys
    end
    API->>LC: stop(): zamknięcie strumienia, join wątków
    API->>DB: [RLock] flush, _recompute, meta.json
```

Szczegóły:

- **Wątki** są demonami: `ala-logcat-<id>` (odczyt strumienia), `ala-tick-<id>` (zapis wsadowy i przeliczanie), `ala-dumpsys-<id>` (zrzuty). Wspólny stan parsera, normalizera, writera i analizatorów chroni `threading.RLock`. Wątki API czytają DuckDB przez osobne kursory, bez tej blokady.
- **Przeliczanie findingów** (`_recompute`): co `tick_s` (1 s) wątek tick sprawdza, czy od ostatniego przeliczenia minęło `findings_every_s` (2 s) i czy przyszły nowe dane (`_dirty`). Każde przeliczenie zwiększa `version`, jeśli zmienił się zestaw findingów lub ich liczniki; UI odświeża raport, gdy `version` się zmieni. CLI `ala live` wypisuje nowe i „urosłe” findingi przez callback `on_finding`.
- **Ponowne połączenie**: gdy strumień się skończy (reboot, utrata Wi-Fi), w `gaps` zapisywana jest przerwa (`Gap(time, after_line, reason)`), stan zmienia się na `reconnecting`, a po `reconnect_delay_s` (2 s) logcat jest uruchamiany ponownie. `adb logcat` bez `-T` odtwarza cały bufor, więc po ponownym połączeniu linie, których hash jest wśród ostatnich `DEDUP_WINDOW` (300 000) linii, są pomijane.
- **Stany** (`LiveSession.state`): `created` → `connecting` → `streaming` ⇄ `reconnecting` → `stopped`. Błędy adb trafiają do pola `error`.
- Kontekst analizy na żywo nie ma tombstone'ów ani śladów ANR (tylko logcat i dumpsys), więc reguły korzystające z nich działają wyłącznie na tym, co jest w logcacie.
- `stop()` zatrzymuje wątki (join z limitem 10 s), robi ostatnie przeliczenie i zapisuje `meta.json`. `close()` dodatkowo zamyka bazę.

Analiza pliku w API (`FileSession`) działa w jednym wątku demonie `ala-analyze-<id>`; status (`state`, `lines`) jest odpytywany przez UI.

## 9. Sesje i foldery sesji (`ALA_HOME`)

`ala.workspace.data_dir()` zwraca `$ALA_HOME` albo `~/.ala` (na Windows `%USERPROFILE%\.ala`); sesje leżą w `<data_dir>/sessions/<id>`. Identyfikator ma postać `RRRRMMDD-GGMMSS-<rodzaj>-<4 znaki hex>`, np. `20261210-101500-live-3fa2`, więc sortuje się po czasie utworzenia. (Gdy `SessionManager` dostanie własny `root`, jak w testach, sufiks to licznik `0000`, `0001`…)

| Plik w folderze sesji | Sesja plikowa (UI/API) | Sesja na żywo |
|---|---|---|
| `inputs/` | kopie przesłanych plików (nazwy oczyszczone z katalogów, duplikaty dostają `_1`, `_2`…) | – |
| `logcat.txt` | – | surowy strumień logcata (UTF-8, LF), numery linii w findingach odnoszą się do niego |
| `getprop.txt` | – | wynik `getprop` z początku sesji |
| `dumpsys/<RRRRMMDD-GGMMSS>_<usługa>.txt` | – | każdy zrzut dumpsys (spacje w nazwie usługi zamienione na `_`) |
| `session.duckdb` | baza sesji | baza sesji |
| `meta.json` | `status`, `report`, `snapshots: []` – zapisywany, gdy analiza się skończy | `status`, `report`, `snapshots` – zapisywany przy `stop()` |
| `report.html` | – | tylko gdy sesję uruchomiono z CLI (`ala live`) |

Trzy rodzaje uchwytów sesji w API (`backend/ala/api/sessions.py`) mają wspólny interfejs `SessionHandle` (`store`, `status()`, `report()`, `snapshot_list()`, `stop()`, `close()`):

| | `FileSession` | `LiveHandle` (`LiveSession`) | `StoredSession` |
|---|---|---|---|
| Powstaje | `POST /api/sessions` | `POST /api/live` | przy pierwszym odwołaniu do id, którego nie ma w pamięci, a folder ma `meta.json` |
| Dane | analiza w tle, potem `Store` z `AnalysisResult` | strumień i zrzuty na bieżąco | `meta.json` + `session.duckdb` z dysku |
| Stany | `analyzing` → `ready` albo `error` | `created`, `connecting`, `streaming`, `reconnecting`, `stopped` | `ready` (plik) albo `stopped` (na żywo) |
| Raport | obliczony raz po analizie | przeliczany co ok. 2 s | zapisany w `meta.json`, bez ponownej analizy |
| `stop` | nic nie robi | zatrzymuje strumień | nic nie robi |

Konsekwencje:

- Sesja ponownie otwarta z dysku **nie jest analizowana od nowa**: pokazuje raport z chwili zapisu `meta.json`. Przeglądarka logów i sekcje działają, bo baza jest na dysku. Nowsza wersja analizatorów nie zmieni starego raportu.
- Sesja plikowa zakończona błędem albo sesja na żywo, której serwer został zabity bez `stop()`, nie ma `meta.json`, więc po restarcie serwera nie pojawi się na liście (pliki `inputs/` albo `logcat.txt` zostają w folderze i można je przeanalizować ponownie).
- `GET /api/sessions` łączy sesje z pamięci procesu z folderami na dysku (po `meta.json`) i sortuje malejąco po id.
- Sesje nie są usuwane automatycznie; API nie ma endpointu do usuwania. Folder można skasować ręcznie, gdy serwer go nie używa.

CLI `ala analyze` nie tworzy folderu sesji (baza w pamięci, chyba że podano `--db`). CLI `ala live` tworzy folder tak samo jak API.

## 10. Różnice względem planu

Poniższe elementy z [PLAN.md](PLAN.md) **nie są jeszcze zaimplementowane** (stan kodu w wersji 0.1.0):

- analiza zrzutów dumpsys usług domenowych (`bluetooth_manager`, `audio`, `car_service`, `thermalservice` …) – reguły YAML widzą tylko logcat i dmesg (faza 5 zrealizowana częściowo),
- wysyłanie zgłoszeń prosto do Jiry przez jej API (jest kopiowanie tekstu zgłoszenia), anonimizacja nazw kontaktów i urządzeń (faza 6),
- WebSocket z postępem (postęp jest odpytywany przez REST), archiwa `.7z` i `.tar.gz`, format logcata `raw`,
- pakowanie do `.exe` (na razie `start.bat` / `ala.bat`), podsumowanie AI – otwarta decyzja ze względu na politykę danych (faza 7).
