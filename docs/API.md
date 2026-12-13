# REST API

API serwuje `ala serve` (domyślnie http://127.0.0.1:8000). Definicje: `backend/ala/api/app.py` (`create_app`), logika sesji: `backend/ala/api/sessions.py`. FastAPI generuje też dokumentację interaktywną pod `/docs` i schemat pod `/openapi.json`.

Spis treści:

- [Zasady ogólne](#zasady-ogólne)
- [Tabela endpointów](#tabela-endpointów)
- [Status sesji (`SessionStatus`)](#status-sesji-sessionstatus)
- [Endpointy](#endpointy): [health](#get-apihealth) · [devices](#get-apidevices) · [connect](#post-apidevicesconnect) · [lista sesji](#get-apisessions) · [upload](#post-apisessions) · [live](#post-apilive) · [sesja](#get-apisessionssession_id) · [status](#get-apisessionssession_idstatus) · [stop](#post-apisessionssession_idstop) · [logs](#get-apisessionssession_idlogs) · [locate](#get-apisessionssession_idlogslocate) · [lines](#get-apisessionssession_idlines) · [rate](#get-apisessionssession_idrate) · [dumpsys](#get-apisessionssession_iddumpsys) · [tekst sekcji](#get-apisessionssession_iddumpsysindex) · [sparsowana sekcja](#get-apisessionssession_iddumpsysindexparsed) · [trends](#get-apisessionssession_idtrends) · [report.html](#get-apisessionssession_idreporthtml) · [UI](#get-)

---

## Zasady ogólne

- **Bez uwierzytelniania.** API jest przeznaczone do pracy lokalnej (domyślnie nasłuch tylko na `127.0.0.1`). Nie ma CORS; frontend w trybie deweloperskim korzysta z proxy Vite (`/api` → `http://127.0.0.1:8000`).
- **Format:** JSON (`application/json`), z wyjątkiem tekstu sekcji (`text/plain`) i raportu HTML (`text/html`).
- **Błędy** mają postać FastAPI:

  ```json
  {"detail": "unknown session nope"}
  ```

  Błędy walidacji parametrów (kod 422) mają `detail` jako listę obiektów (`type`, `loc`, `msg`, `input`, `ctx`).

| Kod | Kiedy |
|---|---|
| 400 | Niepoprawne zapytanie (`q`) w języku zapytań, niepoprawne opcje sesji na żywo, nieudany lub niepoprawny `adb connect`. |
| 404 | Nieznana sesja (ani w pamięci, ani na dysku z `meta.json`), nieistniejąca sekcja dumpsys. |
| 409 | Sesja plikowa jest jeszcze analizowana (`the session is still being analyzed`). |
| 422 | Walidacja FastAPI: brak wymaganego parametru, zły typ, `limit` poza zakresem, brak pola `files` w uploadzie. |
| 500 | Nieobsłużony błąd serwera. |

- **Identyfikator sesji** (`{session_id}`) ma postać `RRRRMMDD-GGMMSS-<file|live>-<hex>`. Sesja, której nie ma w pamięci, jest automatycznie otwierana z dysku (`ALA_HOME/sessions/<id>/meta.json`).
- Endpointy są synchroniczne (FastAPI wykonuje je w puli wątków); analiza plików i sesje na żywo działają w osobnych wątkach.

## Tabela endpointów

| Metoda | Ścieżka | Opis |
|---|---|---|
| GET | `/api/health` | stan i wersja backendu |
| GET | `/api/devices` | urządzenia z `adb devices -l` |
| POST | `/api/devices/connect` | `adb connect HOST[:PORT]` |
| GET | `/api/sessions` | lista sesji (pamięć + dysk) |
| POST | `/api/sessions` | upload plików i analiza w tle |
| POST | `/api/live` | start sesji na żywo |
| GET | `/api/sessions/{session_id}` | status + raport |
| GET | `/api/sessions/{session_id}/status` | sam status |
| POST | `/api/sessions/{session_id}/stop` | zatrzymanie sesji na żywo |
| GET | `/api/sessions/{session_id}/logs` | strona przefiltrowanych linii logu |
| GET | `/api/sessions/{session_id}/logs/locate` | pozycja linii pliku w przefiltrowanej liście |
| GET | `/api/sessions/{session_id}/lines` | linie z zakresu pliku (dowody findingów) |
| GET | `/api/sessions/{session_id}/rate` | liczba linii i błędów na minutę |
| GET | `/api/sessions/{session_id}/dumpsys` | lista sekcji dumpsys i nieudanych zrzutów |
| GET | `/api/sessions/{session_id}/dumpsys/{index}` | surowy tekst sekcji |
| GET | `/api/sessions/{session_id}/dumpsys/{index}/parsed` | sparsowana sekcja |
| GET | `/api/sessions/{session_id}/trends` | trendy pamięci i CPU ze zrzutów |
| GET | `/api/sessions/{session_id}/report.html` | raport HTML (`?anonymize=true` – z zamaskowanymi danymi osobowymi) |
| GET | `/api/sessions/{session_id}/export` | jeden finding jako tekst do zgłoszenia (Jira albo Markdown) |
| GET | `/api/compare` | porównanie dwóch sesji (JSON albo HTML) |
| GET / POST / DELETE | `/api/known` | lista znanych problemów: odczyt, dodanie, usunięcie wpisu |
| GET / POST | `/api/testlab/runs` | Test Lab: lista zaimportowanych przebiegów CTS/VTS/CATBox; import (upload) |
| GET | `/api/testlab/runs/{run_id}` | jeden przebieg: moduły, błędy, findingi z logów błędów |
| GET | `/api/testlab/compare` | porównanie dwóch przebiegów test po teście |
| GET | `/api/testlab/learn` | materiał do nauki o zestawach testów Google |
| GET | `/api/testlab/host` | stan hosta Linux (WSL), urządzenia, dozwolone cele, zestawy |
| GET | `/api/testlab/command` | podgląd polecenia Tradefeda |
| POST | `/api/testlab/suites/{suite_id}/download` | pobranie zestawu na host Linux |
| GET / POST | `/api/testlab/jobs` | zadania (pobieranie, przebieg testów); start przebiegu |
| GET | `/api/testlab/jobs/{job_id}` | stan zadania i ostatnie linie wyjścia |
| POST | `/api/testlab/jobs/{job_id}/stop` | zatrzymanie zadania |
| POST | `/api/testlab/runs/{run_id}/retry` | ponowienie tylko nieudanych testów przebiegu |
| GET / POST | `/api/testlab/lessons`, `/api/testlab/lessons/{lesson_id}` | lekcje z postępem; ręczne oznaczenie |
| GET | `/api/testlab/hals` | HAL-e urządzenia (tylko odczyt) z nazwami modułów VTS |
| GET | `/` (i pliki statyczne) | zbudowany frontend albo strona z instrukcją |

## Status sesji (`SessionStatus`)

Wiele endpointów zwraca status sesji. Pola zależą od rodzaju.

Sesja plikowa (`FileSession.status()`):

```json
{
  "id": "20261210-193447-file-1a2b",
  "kind": "file",
  "state": "ready",
  "error": null,
  "created_at": "2026-12-10T19:34:47",
  "files": ["bugreport-demo.txt"],
  "lines": 20,
  "findings": 9,
  "version": 1,
  "snapshots": 5,
  "directory": "C:\\Users\\<użytkownik>\\.ala\\sessions\\20261210-193447-file-1a2b"
}
```

| Pole | Znaczenie |
|---|---|
| `state` | `analyzing` → `ready` albo `error` (`error` zawiera `"<Typ>: <komunikat>"`) |
| `lines` | w trakcie analizy: liczba przetworzonych wpisów (aktualizowana co 100 000), potem liczba wpisów sesji |
| `version` | 0 przed końcem analizy, 1 po |
| `snapshots` | liczba sekcji w tabeli `dumpsys` (dumpsys, sekcje bugreportu, tombstone'y, ślady) |

Sesja na żywo (`LiveSession.status()` + `created_at`):

```json
{
  "id": "20261210-193447-live-3fa2",
  "kind": "live",
  "serial": "192.168.1.20:5555",
  "state": "streaming",
  "error": null,
  "started_at": "2026-12-10T19:34:47",
  "stopped_at": null,
  "lines": 48512,
  "rate": 312.4,
  "findings": 3,
  "version": 7,
  "gaps": [{"time": "2026-12-10T19:40:02", "after_line": 30211, "reason": "logcat stream ended (device disconnected?)"}],
  "snapshots": 4,
  "sections": 4,
  "dumpsys_services": ["meminfo", "cpuinfo"],
  "dumpsys_interval_s": 60.0,
  "directory": "…\\sessions\\20261210-193447-live-3fa2",
  "device": {"model": "Demo Phone", "manufacturer": "Example", "android_version": "14",
             "build_fingerprint": "example/demo/demo:14/…", "timezone": "Europe/Warsaw"},
  "created_at": "2026-12-10T19:34:47"
}
```

| Pole | Znaczenie |
|---|---|
| `state` | `created`, `connecting`, `streaming`, `reconnecting`, `stopped` |
| `rate` | linie/s z ostatnich ~10 s (0 po zatrzymaniu) |
| `version` | rośnie przy każdej zmianie zestawu findingów lub ich liczników; UI pobiera raport ponownie, gdy się zmieni |
| `gaps` | przerwy w strumieniu (ponowne połączenia) |
| `snapshots` | liczba prób zrzutu dumpsys (także nieudanych) |
| `sections` | liczba zapisanych sekcji dumpsys |

Sesja otwarta z dysku (`StoredSession`) zwraca status zapisany w `meta.json` ze stanem nadpisanym na `ready` (pliki) albo `stopped` (na żywo).

## Endpointy

### `GET /api/health`

```json
{"status": "ok", "version": "0.1.0"}
```

### `GET /api/devices`

Lista urządzeń z `adb devices -l`. Błąd adb **nie** daje kodu błędu: odpowiedź ma `200` i wypełnione `error`.

```json
{
  "error": null,
  "devices": [
    {"serial": "R58M12ABCDE", "state": "device", "model": "Pixel 7", "product": "panther",
     "transport": "usb", "ready": true},
    {"serial": "192.168.1.20:5555", "state": "unauthorized", "model": null, "product": null,
     "transport": "network", "ready": false}
  ]
}
```

```json
{"error": "adb not found: install Android platform-tools or add adb to PATH", "devices": []}
```

`model` ma podkreślenia zamienione na spacje; `ready` = `state == "device"`; `transport` = `network`, gdy serial ma postać `host:port`.

### `POST /api/devices/connect`

Żądanie:

```json
{"address": "192.168.1.20"}
```

Adres: `host` albo `host:port` (litery, cyfry, `. _ -`; port do 5 cyfr; bez portu dopisywane `:5555`). Odpowiedź `200`:

```json
{"message": "connected to 192.168.1.20:5555"}
```

`400` z `detail`, gdy adres jest niepoprawny (`invalid address '…' (expected host or host:port)`), adb nie istnieje albo wynik `adb connect` nie zawiera `connected` lub zawiera `cannot`/`failed`.

### `GET /api/sessions`

Lista statusów: sesje z pamięci procesu oraz foldery w `ALA_HOME/sessions` z plikiem `meta.json`, posortowane malejąco po `id` (najnowsze pierwsze). Dla sesji z dysku `state` to `ready` (plik) albo `stopped` (na żywo). Odpowiedź: tablica obiektów [`SessionStatus`](#status-sesji-sessionstatus).

### `POST /api/sessions`

Upload plików (`multipart/form-data`, pole `files`, jedno lub wiele) i start analizy w tle.

```bash
curl -F "files=@logcat.0" -F "files=@logcat.1" http://127.0.0.1:8000/api/sessions
```

Pliki są zapisywane do `ALA_HOME/sessions/<id>/inputs/` (z nazwy usuwane są katalogi; duplikaty dostają `_1`, `_2`…). Odpowiedź `200`: status sesji ze `state: "analyzing"`. Postęp: [`GET …/status`](#get-apisessionssession_idstatus). Brak pola `files` → `422`.

### `POST /api/live`

Żądanie:

```json
{"serial": "R58M12ABCDE", "dumpsys_services": ["meminfo", "cpuinfo"], "dumpsys_interval_s": 60.0}
```

| Pole | Domyślnie | Walidacja |
|---|---|---|
| `serial` | wymagane | musi być na liście `adb devices` w stanie `device` (gotowe); inaczej `400` |
| `dumpsys_services` | `["meminfo", "cpuinfo"]` | każda pozycja: nazwa usługi i ewentualnie argumenty z listy dozwolonych ([SECURITY_PRIVACY.md §1.2](SECURITY_PRIVACY.md#12-ensure_read_only)); `[]` = bez zrzutów |
| `dumpsys_interval_s` | `60.0` | ≥ 5 |

Odpowiedź `200`: status sesji na żywo (zwykle `state: "connecting"`). `400` z `detail`: `invalid dumpsys service '…'`, `dumpsys <usługa> <argumenty>: arguments other than … may change the device`, `dumpsys interval must be at least 5 s` albo `device '…' is not connected and authorized (see the device list)`.

### `GET /api/sessions/{session_id}`

```json
{"status": { … SessionStatus … }, "report": { … } }
```

`report` ma strukturę raportu JSON ([USER_GUIDE.md §4](USER_GUIDE.md#raport-json)) **bez** pola `lines` w findingach (linie dowodu pobiera się przez [`/lines`](#get-apisessionssession_idlines)). Dla sesji plikowej w trakcie analizy `report` to `null`. Dla sesji na żywo raport jest liczony przy każdym wywołaniu z aktualnego stanu. `404` dla nieznanej sesji.

### `GET /api/sessions/{session_id}/status`

Sam [`SessionStatus`](#status-sesji-sessionstatus); lekki endpoint do odpytywania (UI robi to co 1 s dla aktywnych sesji).

### `POST /api/sessions/{session_id}/stop`

Zatrzymuje sesję na żywo (zamyka strumień, czeka na wątki, przelicza findingi, zapisuje `meta.json`) i zwraca jej status ze `state: "stopped"`. Dla sesji plikowych i otwartych z dysku nic nie robi i zwraca status. Wywołanie wielokrotne jest bezpieczne.

### `GET /api/sessions/{session_id}/logs`

Strona przefiltrowanych linii logu (tabela `log`, kolejność `id`).

| Parametr | Domyślnie | Opis |
|---|---|---|
| `q` | `""` | zapytanie w [języku zapytań](USER_GUIDE.md#6-język-zapytań-przeglądarki-logów) |
| `offset` | 0 | ≥ 0 |
| `limit` | 200 | 1 … 2000 (`MAX_PAGE`) |

```json
{
  "total": 6,
  "offset": 0,
  "rows": [
    {"id": 10, "line_no": 30, "ts_raw": "12-10 10:00:30.600", "ts_ns": 1796896830600000000,
     "boot_id": 0, "buffer": "main", "level": 6, "pid": 800, "tid": 833, "uid": "1000",
     "process": null, "tag": "ActivityManager",
     "message": "ANR in com.example.nav (com.example.nav/.Map)",
     "source_file": "…\\inputs\\bugreport-demo.txt"}
  ]
}
```

`level` to liczba (`2`=V, `3`=D, `4`=I, `5`=W, `6`=E, `7`=F). `total` = liczba wszystkich pasujących linii. Błędy: `400` (błąd zapytania, np. `{"detail": "'>' only works with level, pid, tid and boot"}`), `409` (analiza trwa), `422` (`limit > 2000`); wyrażenie regularne nieobsługiwane przez RE2 (np. `/(?=a)b/`) daje `400` z `cannot run this filter: …`.

### `GET /api/sessions/{session_id}/logs/locate`

Pozycja (indeks w przefiltrowanej liście, liczony od 0) pierwszego wiersza z pliku `source_file` o numerze linii ≥ `line`. Używane przez *Show in log*.

| Parametr | Opis |
|---|---|
| `source_file` | wymagany; dokładnie jak w `evidence[].source_file` |
| `line` | wymagany; numer linii |
| `q` | aktualne zapytanie (domyślnie `""`) |

```json
{"index": 2}
```

`index` to `null`, gdy w pliku nie ma takiej linii. Uwaga: jeśli szukana linia nie spełnia filtra `q`, wynik wskazuje miejsce, w którym byłaby (liczbę pasujących wierszy przed nią).

### `GET /api/sessions/{session_id}/lines`

Linie z zakresu pliku – do pokazania dowodu findingu.

| Parametr | Opis |
|---|---|
| `source_file` | wymagany |
| `start`, `end` | wymagane; zakres włącznie |

Zwraca do 2000 wierszy z tabeli `log`. Gdy w tabeli `log` nie ma takich linii (dowód wskazuje na zrzut dumpsys, sekcję bugreportu, tombstone albo ślady ANR), wiersze są budowane z tekstu sekcji: `id` ujemne (`-line_no`), `buffer: "dumpsys"`, `level: 4`, `tag` = nazwa sekcji.

```json
{"rows": [
  {"id": -62, "line_no": 62, "ts_raw": "", "ts_ns": null, "boot_id": null, "buffer": "dumpsys",
   "level": 4, "pid": null, "tid": null, "uid": null, "process": null, "tag": "cpuinfo",
   "message": "  92% 1600/com.example.nav: 70% user + 22% kernel", "source_file": "…"}
]}
```

### `GET /api/sessions/{session_id}/rate`

Liczba linii na minutę (tylko wpisy z czasem). `minute` = `ts_ns // 60·10⁹`.

```json
[{"minute": 29948279, "total": 2, "errors": 0}, {"minute": 29948280, "total": 11, "errors": 3}]
```

`errors` = linie o poziomie ≥ E.

### `GET /api/sessions/{session_id}/dumpsys`

```json
{
  "sections": [
    {"index": 0, "service": "UPTIME (uptime)", "source_file": "…", "start_line": 17, "end_line": 17,
     "time": "2026-12-10 10:05:00", "size": 61, "kind": "generic"},
    {"index": 2, "service": "cpuinfo", "source_file": "…", "start_line": 60, "end_line": 63,
     "time": "2026-12-10 10:05:00", "size": 207, "kind": "cpuinfo"}
  ],
  "errors": [
    {"time": "2026-12-10T19:40:00", "service": "car_service", "file": "", "size": 0,
     "error": "adb -s … shell dumpsys car_service: …"}
  ]
}
```

`size` = długość tekstu w znakach; `kind` = rodzaj sparsowanych danych (`meminfo`, `cpuinfo`, `gfxinfo`, `package`, `activity`, `generic`). `errors` zawiera tylko nieudane zrzuty sesji na żywo (dla sesji plikowych pusta lista). Endpoint działa także w trakcie analizy pliku (zwraca wtedy pustą listę sekcji).

### `GET /api/sessions/{session_id}/dumpsys/{index}`

Surowy tekst sekcji (`text/plain`). `404` (`no such dumpsys section`), gdy indeksu nie ma; `409` w trakcie analizy.

### `GET /api/sessions/{session_id}/dumpsys/{index}/parsed`

Sparsowana sekcja (struktury opisane w [FORMATS.md §6.3](FORMATS.md#63-parsery-strukturalne)), np.:

```json
{"kind": "cpuinfo", "load": [3.1, 2.2, 1.5],
 "window": {"from_ms": 60000, "to_ms": 0, "span": "2026-12-10 10:04:00.000 to 2026-12-10 10:05:00.000"},
 "processes": [{"pid": 1600, "name": "com.example.nav", "pct": 92.0, "user": 70.0, "kernel": 22.0,
                "state": "running", "line": 62}],
 "total": {"pct": 40.0, "line": 63, "user": 30.0, "kernel": 10.0, "iowait": 0.0}}
```

Sekcja bez parsera: `{"kind": "generic", "lines": 1}`; parser, który rzucił wyjątek: `{"kind": "generic", "error": "…"}`. `404`, gdy indeksu nie ma.

### `GET /api/sessions/{session_id}/trends`

Serie czasowe z kolejnych zrzutów `meminfo` i `cpuinfo` (`backend/ala/trends.py`), w kolejności zapisu. Do 6 procesów o najwyższej wartości szczytowej (`TOP_SERIES`); procesy o tej samej nazwie są sumowane; brak procesu w zrzucie = `null`.

```json
{
  "memory": {"times": ["2026-12-10 10:05:01"], "metric": "pss", "total_ram_kb": 4000000,
             "free_ram_kb": [1500000],
             "processes": [{"name": "system", "values": [300000]}, {"name": "com.example.nav", "values": [150000]}]},
  "cpu": {"times": ["2026-12-10 10:05:00"], "total_pct": [40.0],
          "processes": [{"name": "com.example.nav", "values": [92.0]}]}
}
```

`times` to czas zrzutu, a gdy nieznany – `#<index>`.

### `GET /api/sessions/{session_id}/report.html`

Raport HTML (`text/html`), taki sam jak z `ala analyze -o raport.html` ([USER_GUIDE.md §4](USER_GUIDE.md#raport-html)). Dla sesji na żywo – stan z chwili wywołania. `409`, gdy raportu jeszcze nie ma.

Parametr `anonymize` (`bool`, domyślnie `false`): dane osobowe w całym raporcie, także w liniach dowodu, są zamieniane na spójne pseudonimy ([USER_GUIDE.md `anonymize`](USER_GUIDE.md#anonymize)).

### `/api/known` – znane problemy

Plik: `ala serve --baseline PLIK`, zmienna `ALA_BASELINE` albo `ALA_HOME/known.yaml` ([USER_GUIDE.md](USER_GUIDE.md#znane-problemy)). Findingi w `GET /api/sessions/{id}`, `report.html`, `/export` i `/api/compare` mają pole `known` (powód albo `null`), liczone przy każdym zapytaniu, więc zmiana pliku działa od razu.

- `GET /api/known` → `{"path": "…/known.yaml", "entries": [{"id": "…", "reason": "BUG-1", "until": "2027-01-31", "expired": false}, …]}`
- `POST /api/known` z `{"finding_id": "…", "reason": "BUG-1", "until": "2027-01-31"}` (`until` opcjonalne) dodaje albo zastępuje wpis z tym `id`; `422` przy pustym powodzie albo złej dacie.
- `DELETE /api/known?finding=<id>` usuwa wpis z tym `id`. Opcjonalne `rule_id`, `title`, `process` pozwalają w błędzie `404` powiedzieć, że finding pasuje do wpisu z `rule` (taki zmienia się tylko w pliku).

Edycje są wykonywane po kolei (blokada na plik), więc równoczesne kliknięcia nie gubią wpisów.

### `GET /api/compare`

Porównanie dwóch sesji, takie samo jak `ala compare` ([USER_GUIDE.md](USER_GUIDE.md#compare)).

| Parametr | Domyślnie | Opis |
|---|---|---|
| `base` | wymagany | id sesji bazowej |
| `new` | wymagany | id sesji porównywanej |
| `format` | `json` | `json` albo `html` (samodzielny plik jak z `ala compare -o x.html`) |

Odpowiedź JSON: `base` i `new` (`session_id`, `inputs`, `build`, `start_ts`, `end_ts`, `duration`, `entries`, `boots`, `boots_completed`, `enable_screen_ms_median`, `errors_per_1000`, `findings`, `health`), `summary` (liczby `new`/`changed`/`gone`/`same`), `findings` (`id`, `status`, `rule_id`, `category`, `title`, `severity`, `base_severity`, `new_severity`, `base_count`, `new_count`), `tags` (`tag`, `errors`, `change`: `new`/`more`/`gone`/`less`, `factor`, liczby i udziały w %), `levels` (poziom → `[bazowa, nowa]`). Błędy: `404` (nie ma sesji), `409` (któraś sesja jest jeszcze analizowana), `422` (zły `format`).

Raport sesji (`GET /api/sessions/{id}`, pole `report`) zawiera też `health`: `{"score": 65, "grade": "poor", "by_category": {"crash": 10.0, "anr": 10.0, "selinux": 4.0}}` (kategorie od najdroższej). W raportach zapisanych przez starsze wersje tego pola nie ma.

### `GET /api/sessions/{session_id}/export`

Jeden finding jako tekst do zgłoszenia (`text/plain`), z liniami dowodu (do 20).

| Parametr | Domyślnie | Opis |
|---|---|---|
| `finding` | wymagany | `id` findingu (`rule_id:signature`, jak w raporcie). |
| `format` | `jira` | `jira` – wiki markup Jira Server / Data Center (`h3.`, `{noformat}`), `markdown` – Markdown. |
| `anonymize` | `false` | Zamaskuj dane osobowe. |

Błędy: `404` (nie ma sesji albo findingu o tym `id`), `409` (analiza trwa), `422` (inny `format`).

```text
h3. [MEDIUM] Bluetooth profile connection failed (A2dpSinkStateMachine)

*Rule:* bt.profile_connect_failed | *Category:* bluetooth | *Count:* 1 | *Seen:* 2026-12-10 10:00:00.000

*Hint:* The profile went from CONNECTING straight back to DISCONNECTED. …

*Log:*
{noformat}
      1  12-10 10:00:00.000  1500  1560 I A2dpSinkStateMachine: Connection state 02:00:00:00:00:01: CONNECTING->DISCONNECTED
{noformat}

_Found by Android Log Analyzer._
```

### `/api/testlab/*` – wyniki testów Google (Test Lab)

Moduł `ala.testlab`. Przebiegi są zapisywane w `ALA_HOME/testruns/<id>/`: `run.json`, kopia `test_result.xml` i `logs/` z logami nieudanych testów. Format wyniku i działanie: [CTS_VTS.md](CTS_VTS.md).

- **`POST /api/testlab/runs`** (multipart, pole `files`, można kilka): zip z wynikami (`results/<czas>.zip`), sam `test_result.xml` albo zip z folderem `logs/<czas>`. `test_result.xml` jest szukany w każdym pliku. Logi przypisane w wyniku do nieudanych testów (`<Logcat>`, `<BugReport>`) są dopasowywane po nazwie pliku i kopiowane. Gdy jakieś się znajdą, powstaje sesja analizy (`kind = testlab`) analizowana w tle, a jej id trafia do `session_id`. Brak `test_result.xml` → 400. Odpowiedź: skrót przebiegu (jak w liście).
- **`GET /api/testlab/runs`**: skróty przebiegów od najnowszego: `id`, `suite` (`name`, `version`, `plan`, `build_number` …), `device`, `fingerprint`, `command_line`, `start`, `summary` (`pass`, `failed`, `ignored`, `assumption_failure`, `incomplete`, `tests`, `modules_done`, `modules_total`), `modules`, `failures`, `session_id`.
- **`GET /api/testlab/runs/{run_id}`**: skrót oraz `logs_state` (stan sesji analizy logów: `analyzing`, `ready` … albo `null`) i `run`: `suite`, `attributes` (atrybuty `<Result>`), `build` (atrybuty `<Build>`), `summary`, `modules` (bez list wyników pojedynczych testów, które w pełnym CTS są ogromne) i `failures`. Każdy błąd ma `key`, `module`, `abi`, `test_case`, `test`, `status`, `message`, `stack`, `logs` (`kind`, `name`, `url`, `stored`) i `findings`: findingi z sesji analizy, których dowody pochodzą z logów tego testu (`id`, `rule_id`, `severity`, `title`). Nieznany przebieg → 404.
- **`GET /api/testlab/compare?base=<id>&new=<id>`**: `summary` z liczbą testów na zmianę (`new_failure`, `fixed`, `still_failing`, `new_test`, `removed`) i `rows` (`change`, `module`, `abi`, `test`, `base_status`, `new_status`, `message`); `pass`, `ignored` i `assumption_failure` liczą się jako zaliczone. Testy zaliczone w obu przebiegach są pomijane.
- **`GET /api/testlab/learn`**: treść zakładki *Learn*: `suites`, `run_steps`, `statuses`, `reading`, `exercises`, `commands`, `host`.

Uruchamianie zestawów na hoście Linux (WSL), moduł `ala.testlab.lab`. Zmienia urządzenie, więc działa tylko na emulatorach, patrz [CTS_VTS.md §4.4](CTS_VTS.md#44-bezpieczeństwo):

- **`GET /api/testlab/host[?refresh=true]`**: `ok`, `problems` (co trzeba naprawić), `platform`, `distro`, `java`, `adb`, `adb_server_socket`, `devices` (widziane przez adb w Linuksie), `targets` (z nich dozwolone jako cel), `catalog` (zestawy z `installed`, `size_mb`, `url`, `description`). Wynik jest trzymany 10 s.
- **`GET /api/testlab/command?suite=&serial=&module=[&test=][&bugreport=]`**: `command` (linia Tradefeda pokazywana przed startem) i `allowed` (czy cel jest dozwolony). Zła nazwa modułu lub testu → 400.
- **`POST /api/testlab/suites/{suite_id}/download`**: zaczyna pobieranie i rozpakowanie, zwraca zadanie.
- **`POST /api/testlab/jobs`** z `{"suite": "cts-14", "serial": "emulator-5554", "module": "...", "test": null, "bugreport": false}`: zaczyna przebieg. 400, gdy cel nie jest emulatorem, zestaw nie jest zainstalowany, urządzenia nie widać albo już trwa inne zadanie.
- **`GET /api/testlab/jobs`**, **`GET /api/testlab/jobs/{id}[?tail=300]`**, **`POST /api/testlab/jobs/{id}/stop`**: zadanie zawiera `kind` (`download`/`run`), `title`, `command`, `state` (`running`, `done`, `failed`, `stopped`), `stage`, `progress` (0–1 dla pobierania), `error`, `result` (`run_id`, `session_id`, `summary` po imporcie), `elapsed_s`, `line_count`, `lines` (ostatnie linie wyjścia).
- **`POST /api/testlab/runs/{run_id}/retry`** z `{"serial": "emulator-5554", "bugreport": false}`: zadanie `kind = retry`, które uruchamia tylko nieudane testy przebiegu (`--include-filter` na test, do 200). Po imporcie `result` zawiera `retry_of` i `retry` (`flaky`, `failed_again`, `not_run`: listy `"<abi> <moduł> <Klasa>#<metoda>"`), a nowy przebieg ma `retry_of`. 400: brak nieudanych testów, cel nie jest emulatorem, przebieg z zestawu, którego Test Lab nie uruchamia (np. VTS). 404: nieznany przebieg.
- **`GET /api/testlab/lessons`**: lekcje: `id`, `title`, `goal`, `steps`, `look_for`, `preset` (`module`, `test`), `auto` (sprawdzana automatycznie), `done`, `proof_run` (przebieg, który ją potwierdza). **`POST /api/testlab/lessons/{id}`** z `{"done": true}` zapisuje ręczne oznaczenie w `ALA_HOME/testlab/lessons.json` (404 dla nieznanej lekcji).
- **`GET /api/testlab/hals?serial=`**: `hals` (`kind` `aidl`/`hidl`, `name`, `package`, `interface`, `instance`, `version`, `vts_module`, `car`) i `counts`. Tylko odczyt przez adb z Windows (`service list`, `lshal --neat`); 400, gdy adb się nie uda.

### `GET /`

Jeśli istnieje zbudowany frontend (`ALA_UI_DIR` albo `frontend/dist` z `index.html`), pod `/` montowane są pliki statyczne (`StaticFiles(html=True)`). W przeciwnym razie `/` zwraca krótką stronę HTML z instrukcją zbudowania UI.

## Brak w API

Nie ma endpointów do usuwania sesji, zmiany opcji działającej sesji na żywo ani WebSocketu z postępem (postęp i zmiany są odpytywane). Porównanie dwóch sesji: `GET /api/compare` (UI) i `ala compare` (CLI).
