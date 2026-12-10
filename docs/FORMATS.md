# Obsługiwane formaty wejścia

Dokument opisuje każdy rodzaj pliku, który narzędzie rozumie, jak go rozpoznaje i co z niego wyciąga, oraz normalizację czasu, bootów i procesów. Kod: `backend/ala/ingest/`, `backend/ala/parsers/`, `backend/ala/normalize/normalizer.py`, routing w `backend/ala/engine.py`.

Spis treści:

1. [Podsumowanie](#1-podsumowanie)
2. [Kodowanie znaków](#2-kodowanie-znaków)
3. [Archiwa, katalogi i pliki rotowane](#3-archiwa-katalogi-i-pliki-rotowane)
4. [Jak działa detekcja](#4-jak-działa-detekcja)
5. [Logcat](#5-logcat)
6. [Dumpsys](#6-dumpsys)
7. [Bugreport](#7-bugreport)
8. [dmesg / kmsg](#8-dmesg--kmsg)
9. [Tombstone'y i raporty crash reporterów](#9-tombstoney-i-raporty-crash-reporterów)
10. [Ślady ANR (`traces.txt`, `anr_*`)](#10-ślady-anr-tracestxt-anr_)
11. [Normalizacja](#11-normalizacja)
12. [Czego jeszcze nie ma](#12-czego-jeszcze-nie-ma)

---

## 1. Podsumowanie

| Rodzaj (`SourceKind`) | Typowe pliki | Wynik w sesji |
|---|---|---|
| `logcat` | `adb logcat > logcat.txt`, `logcat.0..N`, `-v` dowolny z obsługiwanych | wpisy w tabeli `log`, analizatory logcata |
| `dumpsys` | `adb shell dumpsys`, `adb shell dumpsys meminfo` … | sekcje w tabeli `dumpsys`, sparsowane dla meminfo/cpuinfo/gfxinfo/package/activity/thermalservice/bluetooth_manager/car_service/audio |
| `bugreport` | `bugreport-*.zip`, tekst `bugreport-*.txt` | sekcje rozdzielone do parserów logcata, dmesg, getprop, dumpsys, ANR, tombstone; reszta jako tekst |
| `kernel` | `dmesg`, `dmesg -T`, kmsg | wpisy z tagiem `kernel` |
| `tombstone` | `/data/tombstones/tombstone_NN`, raporty crash reporterów | crash natywny (albo ślady ANR / crash Java dla wariantów reporterów) |
| `anr_traces` | `/data/anr/traces.txt`, `/data/anr/anr_*` | ślady wątków łączone z ANR-ami |

Rodzaj rozpoznawany jest **po treści**, nie po nazwie pliku. Wejście, którego nie da się rozpoznać, pojawia się w tabeli *Inputs* z notatką `unrecognized file format`. Jeśli żadne wejście nie zostało rozpoznane, `ala analyze` kończy się kodem 2 (zob. [USER_GUIDE.md](USER_GUIDE.md#kody-wyjścia)).

Polecenie `ala detect <pliki>` pokazuje wynik detekcji bez analizy, np. dla plików testowych:

```text
 File                                                 │ Kind       │ Format     │ Encoding │ Confidence
──────────────────────────────────────────────────────┼────────────┼────────────┼──────────┼────────────
 tests\fixtures\logcat\long_basic.txt                 │ logcat     │ long       │ utf-8    │ 30%
 tests\fixtures\logcat\threadtime_mixed.txt           │ logcat     │ threadtime │ utf-8    │ 100%
 tests\fixtures\dumpsys\full_dumpsys.txt              │ dumpsys    │ full       │ utf-8    │ 100%
 tests\fixtures\dumpsys\meminfo.txt                   │ dumpsys    │ meminfo    │ utf-8    │ 100%
 tests\fixtures\bugreport\anr_2026-12-10-10-00-30-700 │ anr_traces │ traces     │ utf-8    │ 100%
 tests\fixtures\bugreport\bugreport-demo.txt          │ bugreport  │ bugreport  │ utf-8    │ 100%
 tests\fixtures\bugreport\tombstone_00                │ tombstone  │ tombstone  │ utf-8    │ 100%
```

## 2. Kodowanie znaków

`sniff_encoding` (`backend/ala/ingest/source.py`) patrzy na pierwsze bajty pliku (po ewentualnym rozpakowaniu `.gz`):

| Warunek | Kodowanie |
|---|---|
| BOM `EF BB BF` | `utf-8-sig` |
| BOM `FF FE` albo `FE FF` | `utf-16` (kolejność bajtów z BOM-u) |
| W pierwszych 4096 bajtach: zera na pozycjach nieparzystych > 30% połowy próbki i zera na parzystych < 5% | `utf-16-le` (UTF-16 bez BOM-u) |
| Odwrotnie (zera na parzystych) | `utf-16-be` |
| W pozostałych przypadkach | `utf-8` |

- Bajty, których nie da się zdekodować, zamieniane są na `U+FFFD` (`errors="replace"`); analiza się nie przerywa.
- Końce linii LF, CRLF i CR są obsługiwane (tryb uniwersalnych nowych linii).
- Typowy przypadek UTF-16: `adb logcat > plik.txt` w Windows PowerShell 5.1 zapisuje UTF-16 LE z BOM-em. Taki plik jest czytany poprawnie (test `test_utf16_file_with_crlf_is_read_as_lines`).
- Kody kolorów ANSI (`-v color`, `\x1b[…m`) są usuwane przed dopasowaniem linii.

## 3. Archiwa, katalogi i pliki rotowane

`expand_inputs` zamienia ścieżki podane przez użytkownika na listę `InputSource`:

| Wejście | Zachowanie |
|---|---|
| Katalog | Wszystkie pliki rekurencyjnie (`rglob`), posortowane po ścieżce. |
| Plik `.zip` | Rozpoznawany po zawartości (`zipfile.is_zipfile`), nie po rozszerzeniu. Każdy członek archiwum to osobne wejście o nazwie `archiwum.zip!ścieżka/w/zip`. Pliki nie są rozpakowywane na dysk. |
| Plik `.gz` | Rozpakowywany w locie (po rozszerzeniu `.gz`, także dla członków `.zip`). |
| Pozostałe | Jedno wejście. |

**Pomijani członkowie `.zip`** (nigdy nie są logami tekstowymi; bugreporty zawierają protobufy, zrzuty ekranu itd.):

- rozszerzenia: `.proto`, `.pb`, `.png`, `.jpg`, `.jpeg`, `.zip` (zagnieżdżone archiwa), `.bin`, `.apk`, `.so`, `.db`,
- ścieżki zaczynające się od `proto/` albo zawierające `/proto/`,
- nazwy plików: `version.txt`, `main_entry.txt`, `dumpstate_log.txt`,
- katalogi.

Pozostali członkowie są wykrywani pojedynczo, więc w bugreporcie `.zip` analizowany jest główny tekst bugreportu, a także `FS/data/tombstones/tombstone_NN` i `FS/data/anr/anr_*`. Członkowie nierozpoznani (np. inne pliki z `FS/`) pojawią się w *Inputs* jako `unrecognized file format`.

**Pliki rotowane** (`order_rotated`): nazwa pasująca do `^<baza>\.<1–3 cyfry>$` (np. `logcat.1`, `logcat.txt.2`) jest traktowana jako część rotacji pliku `<baza>`. Grupa jest układana od najstarszego: `logcat.3, logcat.2, logcat.1, logcat` (plik bez numeru jest najnowszy), w miejscu pierwszego wystąpienia grupy. Pliki spoza rotacji zachowują swoją kolejność. Dzięki temu kilka plików jednej rotacji tworzy jeden ciągły strumień (ważne dla wnioskowania roku i skoków zegara). Uwaga: każda nazwa kończąca się kropką i 1–3 cyframi jest traktowana jak rotacja.

## 4. Jak działa detekcja

`ingest.detect` czyta pierwsze 64 KiB (`SNIFF_BYTES`), dekoduje je wybranym kodowaniem i bierze do 500 pierwszych linii (ostatnia, potencjalnie ucięta linia jest odrzucana). Z próbki usuwane są kody ANSI, puste linie i separatory `--------- beginning of …` / `--------- switch to …`. Następnie `detect_lines` sprawdza kolejno (wygrywa pierwszy pasujący warunek):

| # | Warunek (na oczyszczonej próbce) | Wynik (`kind`, `format`) |
|---|---|---|
| 1 | Jedna z pierwszych 50 linii zaczyna się od `== dumpstate: ` | `bugreport`, `bugreport` |
| 2 | Jedna z pierwszych 20 linii pasuje do `----- pid <N> at <RRRR>-` | `anr_traces`, `traces` |
| 3 | Pierwsza linia zawiera `*** *** ***`, **albo** w pierwszych 15 liniach jest `Build fingerprint:` oraz linia `pid: N, tid: N, name: … >>> ` | `tombstone`, `tombstone` |
| 4 | Jedna z pierwszych 200 linii zaczyna się od `DUMP OF SERVICE ` albo `Currently running services:` | `dumpsys`, `full` |
| 5 | Jedna z pierwszych 40 linii pasuje do sygnatury pojedynczej usługi (tabela w [§6.2](#62-pojedyncza-usługa)) | `dumpsys`, nazwa usługi |
| 6 | Najlepszy format liniowy logcata pasuje do ≥ 60% linii próbki (`MIN_LINE_FORMAT_SHARE = 0.6`) | `logcat`, nazwa formatu |
| 7 | Nagłówki formatu `long` stanowią ≥ 15% linii (`MIN_LONG_HEADER_SHARE = 0.15`) | `logcat`, `long` |
| 8 | Linie `dmesg` stanowią ≥ 60% próbki | `kernel`, `dmesg` |
| – | nic z powyższych (także pusty plik) | nierozpoznany (`kind = None`) |

`confidence` to udział pasujących linii (dla warunków 1–5 zawsze 1.0). Przy remisie formatów liniowych wygrywa format wcześniejszy na liście w `LINE_FORMATS` (od najbardziej szczegółowego). Ręczne wymuszenie formatu nie jest dostępne (*planowane* w PLAN.md §2).

## 5. Logcat

### 5.1 Formaty `-v`

Wyrażenia regularne: `backend/ala/parsers/logcat/formats.py`. Parser: `backend/ala/parsers/logcat/parser.py`.

| Format (`InputFile.format`) | `adb logcat -v …` | Przykładowa linia | Pola |
|---|---|---|---|
| `threadtime` | `threadtime` (domyślny) | `12-10 10:00:00.123  1234  1250 I ActivityManager: Start proc …` | czas, pid, tid, poziom, tag, treść |
| `threadtime-uid` | `threadtime` + `uid` (także sekcje logcata w bugreporcie) | `12-10 10:00:00.123  1000  1234  1250 I ActivityManager: …` (uid może być liczbą albo nazwą: `root`, `u0_a51`) | + uid |
| `time` | `time` | `12-10 10:00:00.123 I/ActivityManager( 1234): …` | czas, poziom, tag, pid (opcjonalnie `uid:` w nawiasie) |
| `brief` | `brief` | `I/ActivityManager( 1234): …` | poziom, tag, pid – **bez czasu** |
| `process` | `process` | `I( 1234) Start proc …  (ActivityManager)` | poziom, pid, treść, tag na końcu – **bez czasu** |
| `tag` | `tag` | `I/ActivityManager: …` | poziom, tag – **bez czasu i PID-u** |
| `long` | `long` | `[ 12-10 10:00:00.123  1234: 1250 I/ActivityManager ]`, potem linie treści, pusta linia | czas, (uid), pid, tid (dziesiętnie albo `0x…`), poziom, tag |

Poziomy: `V D I W E F A S` (`A` = assert = `FATAL`). Tag może zawierać spacje (wyrównanie `Tag     :` jest przycinane). Pusta treść jest dozwolona.

### 5.2 Modyfikatory

| Modyfikator | Wpływ | Obsługa |
|---|---|---|
| `year` | `2026-12-10 10:00:00.123` | rok brany z logu (bez zgadywania) |
| `usec`, `nsec` | 6 lub 9 cyfr ułamka | obsługiwane (3–9 cyfr) |
| `zone` | sufiks ` +0100` po czasie | **ignorowany**; czas zostaje taki, jak wydrukowało urządzenie |
| `UTC` | czas w UTC, ten sam zapis | obsługiwany jak zwykły czas |
| `epoch` | `1796896800.123` (sekundy od epoki) | zegar `epoch` |
| `monotonic` | `   123.456` (sekundy od startu) | zegar `monotonic` |
| `uid` | dodatkowa kolumna uid | `threadtime-uid` albo uid w nawiasie dla `time`/`brief`/`process`, opcjonalnie w `long` |
| `color` | kody ANSI | usuwane |
| `printable`, `descriptive` itp. | zmieniają treść, nie nagłówek | treść trafia do analizy bez zmian |

Rozróżnienie `epoch`/`monotonic` (normalizer): pierwsza wartość sekund większa niż 946 684 800 (2000-01-01) oznacza epokę, mniejsza – sekundy od startu.

### 5.3 Separatory, bufory i linie wielolinijkowe

- `--------- beginning of <bufor>` i `--------- switch to <bufor>` ustawiają pole `buffer` kolejnych wpisów (`main`, `system`, `crash`, `events`, `radio`, `kernel`, `security`, `stats`; inne nazwy → `unknown`). Same separatory nie są wpisami (liczone w `lines_skipped`).
- **Grupowanie**: kolejne linie z identycznym nagłówkiem (czas, pid, tid, poziom, tag, bufor) dostają ten sam `group_id`. Tak logcat drukuje jeden `Log.e()` z wielolinijkową treścią, np. stack trace.
- **Kontynuacje**: linia bez rozpoznawalnego nagłówka (np. ucięta, wklejona) jest dołączana do poprzedniego wpisu jako osobny wpis z jego nagłówkiem i własnym numerem linii (`lines_continuation`). Linie przed pierwszym nagłówkiem i puste linie są pomijane (`lines_skipped`).
- W formacie `long` każdy rekord dostaje nowy `group_id`; linia nagłówka sama nie jest wpisem (liczona jako pominięta), każda linia treści jest wpisem.
- `group_id` są unikalne w całej sesji, także przez wiele plików.

## 6. Dumpsys

Kod: `backend/ala/parsers/dumpsys/splitter.py` (podział, detekcja), `parsers.py` (parsery), `__init__.py` (`parse_section`).

### 6.1 Pełny `dumpsys`

Plik z nagłówkami `DUMP OF SERVICE [CRITICAL|HIGH|NORMAL ]<usługa>:` jest dzielony na sekcje:

- sekcja zaczyna się po nagłówku i kończy przed następnym nagłówkiem albo na linii `--------- 0.012s was the duration of dumpsys <usługa>[, ending at: RRRR-MM-DD GG:MM:SS]`,
- początkowe i końcowe linie z samych myślników (≥ 20) oraz puste linie końcowe są obcinane, puste sekcje odrzucane,
- czas sekcji: `ending at:` z linii czasu trwania, albo linia producenta `---- TIME DD.MM.RRRR GG:MM:SS ----` w pierwszych 5 liniach pliku, a w bugreporcie czas `dumpstate`,
- numery linii (`start_line`, `end_line`) odnoszą się do pliku źródłowego (także gdy dumpsys jest sekcją bugreportu).

### 6.2 Pojedyncza usługa

Plik bez nagłówków `DUMP OF SERVICE` to jedna sekcja. Usługa jest rozpoznawana po pierwszych 40 liniach (pierwsza pasująca sygnatura):

| Usługa | Sygnatura (początek linii) | Parser strukturalny |
|---|---|---|
| `meminfo` | `Applications Memory Usage` albo `Total PSS by process:` / `Total RSS by process:` | tak |
| `cpuinfo` | `CPU usage from <N>ms to` | tak |
| `gfxinfo` | `Applications Graphics Acceleration Info:` albo `** Graphics info for pid` | tak |
| `activity` | `ACTIVITY MANAGER ` | tak (`dumpsys activity processes` itp.) |
| `package` | linia `Packages:`, `Database versions:` albo `Activity Resolver Table:` | tak |
| `batterystats` | `Battery History ` albo `Statistics since last charge:` | nie (tekst) |
| `SurfaceFlinger` | `Build configuration:` z `HWC`/`SF` albo `SurfaceFlinger ` | nie (tekst) |
| `thermalservice` | linia `IsStatusOverride: true` (albo `false`) lub `Thermal Status: <cyfra>` | tak |
| `bluetooth_manager` | linia `Bluetooth Status` | tak |
| `car_service` | linia `*Dump car service*` albo `*CarPowerManagementService*` | tak (częściowo) |
| `audio` | `MediaFocusControl dump time:` albo `Audio Focus stack entries` | tak (częściowo) |

Nierozpoznana pojedyncza usługa (np. `window`) w pliku nie zostanie wykryta jako dumpsys (detekcja jej nie zna). W trybie na żywo i w bugreporcie nazwa usługi jest znana z kontekstu, więc każda usługa jest zapisywana jako sekcja.

### 6.3 Parsery strukturalne

Parser wybiera pierwsze słowo nazwy usługi (`activity processes` → `activity`). Nieznane usługi dostają `{"kind": "generic", "lines": N}` i są dostępne jako tekst. Wyjątek w parserze nie przerywa analizy: sekcja dostaje `{"kind": "generic", "error": "<Typ>: <komunikat>"}`.

| `kind` | Wyciągane dane |
|---|---|
| `meminfo` | `totals`: `total_ram_kb`, `status`, `free_ram_kb`, `used_ram_kb`, `lost_ram_kb`, `zram_physical_kb`, `swap_used_kb`, `swap_total_kb`, `line`; `processes` (lista PSS, a gdy jej brak – RSS: `name`, `pid`, `kb`, `activities`, `user`, `line`), `metric` (`pss`/`rss`), `rss`, `by_oom`, `by_category` (z sekcji PSS). |
| `cpuinfo` | `load` (1/5/15 min), `window` (`from_ms`, `to_ms`, `span`), `processes` (`pid`, `name`, `pct`, `user`, `kernel`, `state`: `running`/`new` (`+`)/`gone` (`-`), `line`), `total` (`pct`, `user`, `kernel`, `iowait`, … , `line`). Parsowanie kończy się na linii `TOTAL` (dalej bywają tabele producenta). |
| `gfxinfo` | `apps`: `pid`, `name`, `frames`, `janky`, `janky_pct`, `p50`, `p90`, `p95`, `p99`, `missed_vsync`, `slow_ui_thread`, `deadline_missed`, `line` (tylko aplikacje z liczbą klatek). |
| `package` | `packages` z sekcji `Packages:`: `name`, `version_code`, `version_name`, `target_sdk`, `first_install`, `last_update`, `installer` (`null` → brak), `code_path`, `system` (flaga `SYSTEM` w `pkgFlags`), `line`. |
| `activity` | `resumed` (`topResumedActivity` / `mResumedActivity` / `ResumedActivity`), `focused` (`mFocusedApp`), `lru` z „Process LRU list”: `index`, `adj`, `state`, `pid`, `name`, `uid`, `reason`, `line`. |
| `thermalservice` | `status` (0–6) i `status_name` (`NONE`, `LIGHT`, `MODERATE`, `SEVERE`, `CRITICAL`, `EMERGENCY`, `SHUTDOWN`), `override` (`IsStatusOverride` – stan wymuszony z powłoki), `hal_ready`, `temperatures` (`name`, `type` – CPU, GPU, BATTERY, SKIN …, `value` w °C albo `null` dla `NaN`, `status`, `status_name`, `line`; z listy „Current temperatures from HAL”, a gdy jej brak – „Cached temperatures”), `cooling` (`name`, `value`, `line`). |
| `bluetooth_manager` | `enabled`, `state` (`ON`, `OFF`, `BLE_ON` …), `crash_count` i `crash_line` (`Bluetooth crashed N times`), `ble_apps`, `bonded_devices` (tylko liczba), `enable_log` (do 20 ostatnich wpisów `time`, `event`; adresy MAC zamaskowane). Nazwa i adres adaptera oraz nazwy sparowanych urządzeń **nie** są zapisywane. |
| `car_service` | Częściowo (format zależy od wersji AAOS): `services` (nagłówki `*NazwaUsługi*`), `power_state` (np. `ON`, `SHUTDOWN_PREPARE` z `mCurrentState` w sekcji usługi zasilania), `garage_mode` (czy działa), `driving_state` (`PARKED`, `IDLING`, `MOVING`), `current_user`. |
| `audio` | Częściowo: `focus` (stos audio focus: `package`, `gain`, `loss`, `usage`, `line`; ostatni = na górze), `ringer_mode`, `streams` (`name`, `muted`, `index`, `max`, `device` – pierwsze urządzenie z linii `Current:`). |

## 7. Bugreport

### 7.1 Wejście

- **`bugreport-*.zip`** (`adb bugreport`, „Zgłoś błąd” w opcjach programisty): członkowie archiwum są wykrywani osobno ([§3](#3-archiwa-katalogi-i-pliki-rotowane)); główny tekst jest rozpoznawany jako `bugreport`, pliki z `FS/data/tombstones/` jako tombstone'y, z `FS/data/anr/` jako ślady ANR.
- **`bugreport-*.txt`**: sam tekst `dumpstate`.

Rozpoznanie: linia `== dumpstate: <czas>` w pierwszych 50 niepustych liniach.

### 7.2 Indeks sekcji

`index_bugreport` (`backend/ala/parsers/bugreport.py`) przechodzi plik raz i zapamiętuje tylko zakresy linii. Sekcja zaczyna się linią:

```text
------ TYTUŁ (polecenie) ------
```

a kończy linią `------ 0.120s was the duration of 'TYTUŁ' ------` albo nagłówkiem następnej sekcji. Puste sekcje są pomijane. Z nagłówka pliku (przed pierwszą sekcją) zbierane są: `dumpstate_time` (`== dumpstate: …`), `build` (`Build:`), `build_fingerprint`, `kernel` (`Kernel:`), `uptime`, `format` (`Bugreport format version:`).

Czas `dumpstate` jest **punktem odniesienia dla roku** logów bez roku ([§11.1](#111-czas-i-rok)); odcisk builda i wersja jądra trafiają do `DeviceInfo`.

### 7.3 Routing sekcji

Klasyfikacja `BugreportSection.kind` (pierwszy pasujący warunek, tytuł porównywany wielkimi literami):

| `kind` | Warunek | Co się dzieje (`engine._Pipeline._bugreport`) |
|---|---|---|
| `logcat` | polecenie zaczyna się od `logcat` (np. `SYSTEM LOG`, `EVENT LOG`, `RADIO LOG`) | Wszystkie sekcje logcata są **scalane po czasie** (`heapq.merge` po surowym znaczniku czasu) w jeden strumień wpisów. Sekcja wypisuje bufory po kolei (`--------- beginning of main`, `… of kernel` …), każdy posortowany osobno, więc do scalania każdy bufor jest osobnym strumieniem. Bufor przeczytany już z wcześniejszej sekcji jest pomijany: od Androida 14 bufor `kernel` jest i w `SYSTEM LOG`, i w `KERNEL LOG` (`logcat -b kernel`). `LAST LOGCAT` (`-L`, poprzednie uruchomienie) jest czytany osobno od bieżących buforów, a jego zakres trafia do `Session.previous_boot_logs` (finding `boot.previous`). `LOG STATISTICS` (`-S`) to tabela, nie log, i jest pomijany. Format każdej sekcji wykrywany z jej pierwszych 200 linii; gdy się nie uda albo wyjdzie `long`, używany jest `threadtime-uid` (domyślny format sekcji w bugreporcie). |
| `kernel` | tytuł zaczyna się od `KERNEL LOG` albo `LAST KMSG`, albo polecenie od `dmesg` | `parse_dmesg` → wpisy z tagiem `kernel`. Sekcja nie jest zapisywana jako tekst. Pomijana, gdy sekcje logcata zawierają już bufor `kernel` (te same linie drugi raz podwajały zdarzenia jądra); `LAST KMSG` jest czytany zawsze. Od Androida 14 `KERNEL LOG` to `logcat -b kernel`, więc trafia do wiersza `logcat`. |
| `props` | tytuł zaczyna się od `SYSTEM PROPERTIES` | `parse_getprop` → `DeviceInfo` (producent, model, wersja Androida, SDK, strefa czasowa `persist.sys.timezone`, odcisk builda), plus sekcja tekstowa. |
| `dumpsys` | tytuł zaczyna się od `DUMPSYS` (np. `DUMPSYS CRITICAL`, `DUMPSYS`) | `split_dumpsys` dzieli na usługi; każda usługa jest parsowana i zapisana osobno (czas: `ending at:` albo czas `dumpstate`). |
| `anr` | tytuł zaczyna się od `VM TRACES`, albo polecenie zawiera `/data/anr/anr_`, albo tytuł zawiera `/DATA/ANR/ANR_` | `parse_traces`. Ślady są oznaczane jako zrobione z powodu ANR (`from_anr`), gdy tytuł zawiera `AT LAST ANR` albo polecenie zawiera `/data/anr/`. Migawka `VM TRACES JUST NOW` nie tworzy findingu ANR. Plus sekcja tekstowa. |
| `tombstone` | tytuł zaczyna się od `TOMBSTONE` albo polecenie zawiera `/data/tombstones/` | `parse_tombstone`, plus sekcja tekstowa. |
| `other` | wszystko inne (`UPTIME`, `MEMORY INFO`, `PROCRANK` …) | tylko sekcja tekstowa (zakładka *Sections* w UI). |

Notatka wejścia w tabeli *Inputs* podsumowuje sekcje, np. `bugreport: 1 anr, 2 dumpsys, 1 kernel, 2 logcat, 1 other, 1 props`.

Ten sam crash lub ślad ANR bywa w bugreporcie kilka razy (sekcja tekstu i plik w `FS/`). Ślady ANR są deduplikowane po `(pid, czas)`, a crashe natywne są łączone przez analizator ([ANALYZERS.md](ANALYZERS.md#crashnative)).

## 8. dmesg / kmsg

Parser: `parse_dmesg` (`backend/ala/parsers/kernel/__init__.py`).

| Wariant | Przykład | Czas |
|---|---|---|
| zwykły `dmesg` | `[  120.500000] INFO: task …` albo `<3>[  120.500000] …` | **brak czasu ściennego**: `ts_raw` jest puste, a czas od startu zostaje na początku treści (`[  120.500000] …`) |
| `dmesg -T` | `[Thu Dec 10 10:00:00 2026] …` | czas ścienny z linii (z dokładnością do sekundy) |

- Priorytet `<N>` jest mapowany na poziom: 0–2 → `F`, 3 → `E`, 4 → `W`, 5–6 → `I`, 7 → `D`; bez priorytetu → `I`.
- Wpisy mają tag `kernel`, bufor `kernel`, brak PID-u.
- Linie, które nie pasują do żadnego wariantu (np. kontynuacje bez znacznika), są pomijane. Dla osobnego pliku dmesg `lines_total` w *Inputs* równa się liczbie sparsowanych linii.
- Detekcja: ≥ 60% linii próbki zaczyna się od `[sekundy.ułamek]` albo `[Dzień Mies DD GG:MM:SS RRRR]` (z opcjonalnym `<N>`).

Konsekwencja braku czasu w zwykłym `dmesg`: findingi z jądra (np. `kernel.panic`) nie mają czasu, więc nie pojawiają się na osi czasu i nie biorą udziału w korelacjach opartych na czasie.

## 9. Tombstone'y i raporty crash reporterów

Parser: `backend/ala/parsers/tombstone/__init__.py`. Klasa `Tombstone` jest wspólna dla plików tombstone i dla zrzutu `DEBUG` drukowanego przez `crash_dump` w logcacie (te same linie).

### 9.1 Tombstone `debuggerd`

```text
*** *** *** *** *** *** *** *** *** *** *** *** *** *** *** ***
Build fingerprint: 'example/demo/demo:14/AP1A/1:userdebug/test-keys'
Timestamp: 2026-12-10 10:02:10.123+0100
pid: 2500, tid: 2510, name: AudioTrack  >>> com.example.audio <<<
signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x8
Abort message: '…'
backtrace:
      #00 pc 0000000000012345  /data/app/…/libdemoaudio.so (Mixer::mix(float*, int)+52) (BuildId: …)
```

Wyciągane: `pid`, `tid`, nazwa procesu (`>>> … <<<`), nazwa wątku, sygnał, kod, adres błędu, `Abort message`, odcisk builda, czas (`Timestamp:`; strefa w sufiksie jest ignorowana), ramki `(biblioteka, funkcja)` – funkcja bez przesunięcia `+N`, maksymalnie 64 ramki (`MAX_FRAMES`) i **tylko pierwszy backtrace** (kolejna ramka `#00` kończy zbieranie; dalsze stosy należą do innych wątków). Parsowanie zaczyna się od linii z `*** *** ***`, `Build fingerprint:` albo `pid: `. Plik, w którym nie ma ani PID-u, ani sygnału, nie jest tombstone'em.

Tekst tombstone'a jest zapisywany jako sekcja `crash report <nazwa pliku>` (widoczny w UI i jako dowód).

### 9.2 Warianty crash reporterów

Niektóre aplikacyjne crash reportery (styl xCrash) zapisują w tym samym opakowaniu raporty natywne, Java i ANR:

```text
*** *** *** *** *** *** *** *** *** *** *** *** *** *** *** ***
Tombstone maker: 'crash-reporter 1.0'
Crash type: 'native' | 'java' | 'anr'
Crash time: '2026-12-10T10:20:30.250+0100'
App ID: 'com.example.app'
Build fingerprint: '…'
pid: 3000, tid: 3001, name: Worker  >>> com.example.app <<<
```

Obsługa w `_Pipeline._tombstone_file`:

| `Crash type` | Rozpoznanie | Wynik |
|---|---|---|
| brak albo `native` | jak tombstone | crash natywny (`InputFile.format = tombstone`); czas z `Crash time:` |
| `anr` | `parse_traces`: linia `pid: N … >>> ` + `Crash time:` przed linią `Cmd line:` | ślady ANR (`format = traces`), finding `anr` z rodzajem `thread dump (no ANR line in the log)`, jeśli w logu nie ma linii ANR |
| `java` | blok `java stacktrace:` (do pierwszej pustej linii) | syntetyczne wpisy `AndroidRuntime` (`FATAL EXCEPTION: <wątek>`, `Process: <nazwa>, PID: <pid>`, linie stosu) z numerami linii w pliku raportu; analizuje je `crash.java` (`format = java crash`) |
| żaden nie pasuje | | notatka `no crash report found` |

## 10. Ślady ANR (`traces.txt`, `anr_*`)

Parser: `parse_traces` (`backend/ala/parsers/anr/__init__.py`). Format ART:

```text
----- pid 1600 at 2026-12-10 10:00:30.700+0100 -----
Cmd line: com.example.nav

"main" prio=5 tid=1 Blocked
  | group="main" sCount=1 ucsCount=0 flags=1 obj=0x… self=0x…
  | sysTid=1600 nice=-10 cgrp=top-app sched=0/0 handle=0x…
  at com.example.nav.MapRenderer.draw(MapRenderer.java:88)
  - waiting to lock <0x0e1f2a3b> (a java.lang.Object) held by thread 12
  native: #00 pc 000000000004f0c8  /apex/…/libc.so (syscall+24)

----- end 1600 -----
```

Dla każdego procesu: `pid`, `process` (`Cmd line:`), `time`, `ts_ns`, `source_file`, `line`, `threads` (każdy: `name`, `tid`, `state`, `sys_tid`, `frames` – ramki Java `at …` i natywne `native: #N pc …`, maksymalnie 20 (`MAX_FRAMES`), `waiting_lock`, `held_by`, `line`), `main` (wątek `tid=1`) i `deadlock`.

**Zakleszczenie**: zaczynając od wątku main, parser idzie po łańcuchu „czeka na blokadę trzymaną przez wątek X”. Jeśli łańcuch wraca do main, `deadlock` to lista nazw wątków w cyklu (np. `["main", "TileLoader"]`); cykle bez udziału main nie są zgłaszane.

**Który proces miał ANR.** Plik `anr_*` zawiera proces, który przestał odpowiadać, i dla kontekstu zrzuty innych procesów (system_server, surfaceflinger, usługi natywne …). Od Androida 11 pierwsza linia to `Subject: Input dispatching timed out (… com.example/… is not responding …)`. Gdy jest `Subject:`, za ANR (`from_anr`) uznawany jest tylko zrzut procesu wymienionego w tej linii. Zamrożona aplikacja może nie mieć zrzutu wcale, a wtedy żaden zrzut z pliku nie jest ANR-em, a ANR zgłasza linia `ANR in` z logcata. Bez `Subject:` liczy się pierwszy zrzut w pliku. Sprawdzone na emulatorze Android Automotive 14.

Plik śladów jest zapisywany jako sekcja `ANR traces <nazwa pliku>`. Rozpoznanie: linia `----- pid N at RRRR-…` w pierwszych 20 niepustych liniach (nazwa pliku nie ma znaczenia).

## 11. Normalizacja

`Normalizer` (`backend/ala/normalize/normalizer.py`) przetwarza każdy wpis w kolejności konsumpcji (wszystkie pliki jednej sesji jako jeden strumień).

### 11.1 Czas i rok

- Czas ścienny (`MM-DD GG:MM:SS.ułamek`, opcjonalnie z rokiem) jest zamieniany na nanosekundy przez `timefmt.wall_to_ns`, **traktując zegar urządzenia jak UTC**. Nie ma konwersji stref: wyświetlany czas to czas urządzenia. Strefa urządzenia (`persist.sys.timezone`) jest pokazywana osobno, gdy jest znana.
- Data niepoprawna (np. 02-30) daje wpis bez czasu (`ts_ns = None`).
- Format bez czasu (`brief`, `tag`, `process`, zwykły `dmesg`) daje wpisy bez `ts_ns`: działają analizatory oparte na treści, ale nie ma osi czasu, zakresu sesji ani wykresów.

**Wnioskowanie roku** (gdy log nie ma roku):

| Krok | Reguła |
|---|---|
| Rok podany | `--year` w CLI ustawia rok początkowy (UI nie ma takiej opcji). |
| Punkt odniesienia | Ustalany raz na sesję, przy pierwszym pliku logcata lub bugreporcie: czas `dumpstate` z bugreportu, a w pozostałych przypadkach data modyfikacji pliku (UTC); bez nich – dzisiejsza data. W trybie na żywo: bieżący czas (ale strumień i tak ma `-v year`). |
| Pierwsza data | Jeśli pierwsza data z logu (miesiąc, dzień) jest **późniejsza** niż data odniesienia, log jest z poprzedniego roku; w przeciwnym razie z roku odniesienia. |
| Nowy Rok | Gdy w ciągłym logu po dacie `12-31` przychodzi `01-01`, rok jest zwiększany o 1 (także gdy rok podano przez `--year`). |

Uwaga dla plików przesłanych przez UI: zapisana kopia ma datę modyfikacji z chwili przesłania, więc rok jest liczony względem dnia przesłania.

### 11.2 Skoki zegara

Między dwoma kolejnymi wpisami z czasem:

- cofnięcie o więcej niż 5 s (`BACKWARD_TOLERANCE_NS`) albo
- przeskok do przodu o więcej niż 1 h (`FORWARD_JUMP_NS`)

jest zapisywany jako `ClockJump` (plik, linia, czas przed i po). Typowe przyczyny: ustawienie czasu z RTC/sieci/GPS po starcie, restart z RTC od 1970/2000, sklejenie plików z różnych dni. Skoki dają finding `clock.jump` i zdarzenia na torze *Boot & clock*. Cofnięcie zegara jest też jedną z przesłanek nowego bootu (niżej).

**Nieustawiony RTC**: czas ścienny wcześniejszy niż 2010-01-01 (`RTC_UNSET_BEFORE_NS`) zostaje we wpisie, ale nie jest brany pod uwagę przy wyznaczaniu początku i końca sesji (żeby wpisy z „1970” nie rozciągały zakresu na dziesięciolecia).

### 11.3 Segmentacja bootów

Znaczniki etapów startu (tag → etap):

| Tag | Treść zaczyna się od | Etap |
|---|---|---|
| (bufor `kernel`) | `Linux version ` | -1 |
| `init` | `init first stage started` | 0 |
| `init` | `init second stage started` | 1 |
| `boot_progress_start` | (dowolna) | 2 |
| `boot_progress_preload_start` | | 3 |
| `boot_progress_system_run` | | 4 |
| `boot_progress_ams_ready` | | 5 |
| `boot_progress_enable_screen` | | 6 |

Reguły:

- Pierwszy wpis tworzy segment `#0`.
- Znacznik etapu **nie większego** niż najwyższy etap już widziany w bieżącym segmencie oznacza nowy boot (urządzenie zaczęło start od nowa).
- Jeśli w bieżącym segmencie nie było jeszcze żadnego znacznika, a segment ma już co najmniej 50 wpisów (`MID_RUN_ENTRIES`) albo zegar właśnie się cofnął, znacznik oznacza nowy boot (log zaczął się w trakcie pracy urządzenia, a potem nastąpił restart). Przy mniejszej liczbie wpisów znacznik należy do bieżącego segmentu.
- Wyjątek dla `adb logcat -b all -d`: bufor `kernel` jest wypisywany **po** `main`/`system`/`events`, więc linia `init first stage started!` bieżącego startu pojawia się dalej w pliku, ale z czasem sprzed pierwszej linii segmentu. Znacznik **z bufora `kernel`** (po separatorze `--------- beginning of kernel`), którego czas jest najwyżej 5 min (`BOOT_PREFIX_NS`) przed pierwszą linią segmentu, otwiera ten sam boot, a początek bootu przesuwa się na wcześniejszy czas. Znacznik z innego bufora zawsze otwiera nowy boot (restart z zegarem, który wstał trochę „za wcześnie”, nadal jest widoczny). Sprawdzone na emulatorze Android Automotive 14.
- `Linux version …` to pierwsza linia jądra przy każdym starcie, więc otwiera nowy boot, gdy w segmencie są już jakiekolwiek wpisy (bez progu 50), z tym samym wyjątkiem dla bufora `kernel`. Dzięki temu wczesne linie jądra należą do bootu, który rozpoczynają, a nie do poprzedniego.
- `soft_restart` = nowy segment zaczął się od `boot_progress_start` z wartością (ms od startu jądra) powyżej 180 s (`SOFT_RESTART_MS`): wystartował tylko Android, bez jądra ([ANALYZERS.md](ANALYZERS.md#bootreboot-bootsoft_restart-bootprevious-bootincomplete-clockjump), `boot.soft_restart`).
- `started_in_log` = w segmencie widać sam start (etap ≤ 2); w UI kolumna *Boot in log*.
- `enable_screen_ms` = liczba z `boot_progress_enable_screen` (ms od startu jądra), w UI *Screen on after*.
- `boot_completed` = linia `init` zawierająca `sys.boot_completed=1`.

Bugreport i tryb na żywo czytają wszystkie bufory (`-b all`), więc znaczniki z bufora `events` są dostępne. Zwykły `adb logcat` (bez `-b events`) ich nie zawiera; wtedy restart widać tylko po linii `init` albo wcale.

### 11.4 PID → nazwa procesu

Nazwy procesów są uczone z treści i przypisywane per `(boot_id, pid)`:

| Tag | Wzorzec | Przykład |
|---|---|---|
| `ActivityManager` | `Start proc <pid>:<nazwa>` | `Start proc 1234:com.example.app/u0a51 for …` |
| `ActivityManager` | `Process <nazwa> (pid <pid>) has died` | |
| `am_proc_start` | `[user,pid,uid,nazwa,…` | zdarzenie z bufora `events` |
| `AndroidRuntime` | `Process: <nazwa>, PID: <pid>` | |
| `lowmemorykiller`, `lmkd` | `Kill(ing) '<nazwa>' (<pid>)` | |
| `DEBUG` | `pid: <pid>, tid: …, name: … >>> <nazwa> <<<` | |

Wpis dostaje `process` od razu, jeśli nazwa jest już znana. Po zakończeniu analizy `Store.apply_process_names` uzupełnia pole `process` także w liniach zapisanych wcześniej (w trybie na żywo przy każdym przeliczeniu). Format `uid` nie jest używany do mapowania (uid to nie nazwa procesu), a sekcja `ps` bugreportu i `dumpsys activity processes` nie są jeszcze źródłem nazw (*planowane*, PLAN.md §4).

## 12. Czego jeszcze nie ma

*Planowane* według [PLAN.md](PLAN.md), obecnie nieobsługiwane:

- archiwa `.7z` i `.tar.gz` (plik `.tar.gz` zostanie rozpakowany z gzip, ale tar nie jest rozumiany),
- format logcata `-v raw` (sama treść, bez nagłówka) i ręczne wymuszanie formatu,
- osobny plik `getprop` jako wejście (getprop jest czytany tylko z bugreportu i w trybie na żywo),
- parsery dumpsys dla `batterystats`, `SurfaceFlinger`, `window`, `alarm`, `jobscheduler` i innych (dostępne jako tekst); parsery `car_service` i `audio` wyciągają tylko część danych i nie były jeszcze sprawdzone na zrzutach z prawdziwego IVI,
- protobufy z bugreportu (`.pb`, `proto/`) – pomijane.
