# Bezpieczeństwo i prywatność

Narzędzie pracuje na współdzielonych stanowiskach testowych (IVI, telefony do testów BT) i na logach pełnych danych osobowych. Ten dokument opisuje, co kod gwarantuje, czego nie gwarantuje i jak bezpiecznie obchodzić się z prawdziwymi logami.

Spis treści:

1. [Gwarancja „tylko odczyt” dla adb](#1-gwarancja-tylko-odczyt-dla-adb)
2. [Ograniczenia i granice ochrony](#2-ograniczenia-i-granice-ochrony)
3. [Praca lokalna](#3-praca-lokalna)
4. [Strażnik prywatności fixtures](#4-strażnik-prywatności-fixtures)
5. [Dane osobowe w logach](#5-dane-osobowe-w-logach)
6. [Zalecenia dla prawdziwych logów](#6-zalecenia-dla-prawdziwych-logów)

---

## 1. Gwarancja „tylko odczyt” dla adb

Kod: `backend/ala/live/adb.py`. Testy: `backend/tests/test_live.py` (`test_read_only_commands_allowed`, `test_state_changing_commands_refused`, `test_adb_refuses_unsafe_dumpsys_before_running`, `test_live_options_validation`, `test_device_without_output_explains_itself`).

### 1.1 Jakie polecenia wykonuje narzędzie

| Kiedy | Polecenie | Wpływ |
|---|---|---|
| `ala devices`, `GET /api/devices`, wybór urządzenia | `adb devices -l` | stan adb na komputerze (odczyt) |
| `--connect`, *Connect* w UI | `adb connect HOST:PORT` | zmienia tylko stan serwera adb na komputerze (nowe połączenie TCP); adres sprawdzany wzorcem `^[A-Za-z0-9_.-]+(?::\d{1,5})?$` |
| start sesji na żywo | `adb -s <serial> shell getprop` | odczyt właściwości |
| sesja na żywo | `adb -s <serial> logcat -b all -v threadtime -v year` | odczyt strumienia logów (bez `-c`) |
| co `interval` s | `adb -s <serial> shell dumpsys <usługa> [argumenty wyboru zrzutu]` | odczyt stanu usług (argumenty tylko z listy `DUMPSYS_SAFE_ARGS`) |
| `ala collect` | `getprop`, `logcat -b all -v threadtime -v year -d`, `shell dmesg`, `shell dumpsys <usługa>` | jednorazowy odczyt; `logcat -d` kończy się po wypisaniu bufora, nic nie czyści |
| `ala collect --bugreport` | `adb -s <serial> bugreport <plik.zip>` | urządzenie uruchamia `dumpstate` (1–3 min, chwilowe obciążenie) i kopiuje zip na komputer; stan urządzenia się nie zmienia |

Metoda `Adb.version()` (`adb version`) istnieje, ale nie jest wywoływana przez CLI ani API. Narzędzie nie uruchamia `adb shell` z dowolnym poleceniem, nie wysyła plików na urządzenie, nie instaluje aplikacji, nie restartuje urządzenia.

### 1.2 `ensure_read_only`

Każde polecenie wykonywane **na urządzeniu** (`Adb._device` dla `getprop`/`dumpsys` oraz `Adb.logcat`) przechodzi przez `ensure_read_only(args)` (argumenty po `-s SERIAL`) przed uruchomieniem procesu. Polecenia hosta (`devices`, `connect`, `version`) nie przechodzą przez tę funkcję.

| Pierwszy argument | Reguła |
|---|---|
| `logcat` | Zabronione opcje (`_LOGCAT_FORBIDDEN`): `-c`, `--clear`, `-G`, `--buffer-size`, `-P`, `--prune`, `-f`, `--file`, `-r`, `-n` → `logcat <opcja> would change the device log buffer`. `-b`, `-v`, `-T` (`_LOGCAT_WITH_VALUE`) muszą mieć wartość z bezpiecznych znaków (spacje dozwolone, np. czas dla `-T`); `-d`, `-D` (`_LOGCAT_FLAGS`) są flagami bez wartości. Każdy inny argument jest odrzucany (`logcat argument … is not on the read-only list`). |
| `shell` | Pierwsze polecenie w powłoce musi być jednym z `_SHELL_READ_COMMANDS`: `dumpsys`, `getprop`, `dmesg`, `service`, `lshal`. Każdy kolejny argument musi pasować do `_SAFE_ARG` = `^[A-Za-z0-9_.,:/=+-]+$` (bez spacji, `;`, `&`, `\|`, `$`, `` ` ``, cudzysłowów, przekierowań), bo `adb shell` przekazuje argumenty do powłoki urządzenia bez cytowania. Dodatkowo: **`dumpsys`** wymaga nazwy usługi (`_SERVICE_NAME`, nie może zaczynać się od `-`, np. `meminfo`, `android.hardware.power.IPower/default`), a dalsze argumenty muszą należeć do `DUMPSYS_SAFE_ARGS` (`processes`, `activities`, `services`, `broadcasts`, `providers`, `recents`, `lru`, `oom`, `lmk`, `intents`, `permissions`, `packages`, `-a`, `-c`, `--checkin`) – wiele usług *wykonuje akcje* na innych argumentach (`battery unplug`, `battery set level 5`, `deviceidle force-idle`, `gfxinfo <pakiet> reset`); **`dmesg`** dopuszcza tylko `-T` (`-c` czyściłby bufor jądra); **`getprop`** przyjmuje co najwyżej jedną nazwę właściwości; **`service`** tylko jako `service list` (`service call` wysyła surowe transakcje bindera i mogłoby zmienić stan); **`lshal`** tylko bez argumentów albo z `--neat`. |
| `bugreport` | dokładnie jeden argument: ścieżka pliku na komputerze, nie zaczynająca się od `-` |
| cokolwiek innego | odrzucone: `adb <polecenie> is not allowed (read-only tool)` |
| pusta lista | odrzucona |

Naruszenie zgłasza `ReadOnlyViolationError` (podklasa `AdbError`) **zanim** proces adb zostanie uruchomiony.

Przykłady z testów:

| Dozwolone | Odrzucone |
|---|---|
| `logcat -b all -v threadtime -v year`, `logcat -d`, `logcat -T 1`, `logcat -b all -T "12-10 08:00:01.000"` | `logcat -c`, `logcat -b all -c`, `logcat -G 16M`, `logcat -f /sdcard/x`, `logcat --clear`, `logcat foo`, `logcat -d foo`, `logcat -b` (bez wartości) |
| `shell dumpsys meminfo`, `shell dumpsys meminfo -a`, `shell dumpsys activity processes`, `shell dumpsys package packages` | `shell dumpsys battery unplug`, `shell dumpsys battery set level 5`, `shell dumpsys battery --reset`, `shell dumpsys deviceidle force-idle`, `shell dumpsys gfxinfo com.example reset`, `shell dumpsys` (bez usługi), `shell dumpsys meminfo;reboot`, `shell dumpsys $(reboot)`, `shell dumpsys --bugreport` |
| `shell service list`, `shell lshal`, `shell lshal --neat` (HAL-e dla `ala testlab hals`) | `shell service call activity 1` (surowe wywołanie bindera), `shell service`, `shell lshal debug …` |
| `shell getprop`, `shell getprop ro.build.fingerprint`, `shell dmesg`, `shell dmesg -T` | `shell dmesg -c`, `shell getprop a b`, `shell reboot`, `shell am force-stop com.x`, `shell` (bez polecenia), `reboot`, `install x.apk`, `push a /sdcard` |

### 1.3 Walidacja nazw usług dumpsys

Druga warstwa: `LiveOptions` (`backend/ala/live/session.py`) sprawdza każdą usługę z `--dumpsys` / `dumpsys_services` wzorcem `_SERVICE` (nazwa usługi i ewentualne argumenty oddzielone spacjami), a potem **tą samą regułą `ensure_read_only`**, więc `--dumpsys "battery unplug"` jest odrzucane już przy starcie sesji (`… may change the device`). Interwał musi wynosić ≥ 5 s. Błąd daje `ValueError` (w CLI błąd parametru, w API kod 400). Przy wykonaniu `Adb.dumpsys` argumenty przechodzą przez `ensure_read_only` jeszcze raz.

`POST /api/live` przyjmuje tylko serial urządzenia, które `adb devices` pokazuje jako gotowe (`device`); `ala live -s SERIAL` sprawdza to samo i dla stanu `unauthorized` podpowiada zaakceptowanie okna debugowania USB.

### 1.4 Dlaczego to ważne

Na stanowisku z IVI `logcat -c` skasowałby logi potrzebne innym testom, `-G` zmieniłby rozmiar bufora dla wszystkich, a polecenia typu `am`, `pm`, `settings put`, `svc`, `reboot` zmieniają stan urządzenia, na którym równolegle działają testy. Dlatego narzędzie nigdy nie wybiera urządzenia samo, gdy podłączonych jest kilka (`several devices connected … choose one with --serial`).

## 2. Ograniczenia i granice ochrony

1. **Lista dozwolonych argumentów dumpsys jest celowo wąska.** Inne argumenty, także te w praktyce tylko do odczytu (np. `dumpsys gfxinfo <pakiet>`), są odrzucane. Rozszerzanie `DUMPSYS_SAFE_ARGS` wymaga sprawdzenia, że dany argument dla *każdej* usługi tylko wybiera, co wypisać.
2. **Polecenia hosta nie są objęte `ensure_read_only`**: `adb devices` i `adb connect` (zmienia tylko stan serwera adb na komputerze).
3. **Sam `dumpsys` bez argumentów** jest dla usług systemowych operacją odczytu, ale kod nie może tego zagwarantować dla usług producenta (vendor), które mogą implementować `dump()` dowolnie. Na stanowisku używaj usług, które znasz.
4. Ochrona dotyczy poleceń wykonywanych przez to narzędzie. Nie chroni przed tym, co na tym samym urządzeniu robią równolegle inne narzędzia (Robot Framework, Jenkins).

## 3. Praca lokalna

- **Żadnej telemetrii ani wysyłania danych.** Backend nie wykonuje połączeń sieciowych poza lokalnym adb (USB lub TCP do urządzenia wskazanego przez użytkownika). Raport HTML nie ładuje zewnętrznych zasobów (style w pliku, bez skryptów), frontend jest serwowany lokalnie.
- **Nasłuch tylko na localhost.** `ala serve` domyślnie wiąże `127.0.0.1:8000`. API **nie ma uwierzytelniania ani autoryzacji**: kto ma dostęp do portu, może czytać wszystkie sesje z `ALA_HOME`, przesyłać pliki, wywołać `adb connect` i uruchomić sesję na żywo na podłączonym urządzeniu (z ograniczeniami z §1–2). Nie uruchamiaj `--host 0.0.0.0` w sieci współdzielonej; do zdalnego podglądu użyj tunelu SSH do `127.0.0.1`.
- **Gdzie trafiają dane:** sesje z UI i z `ala live` zapisują się w `ALA_HOME/sessions/<id>` (kopie przesłanych plików w `inputs/`, nagrany `logcat.txt`, zrzuty `dumpsys/`, `getprop.txt`, baza `session.duckdb` z pełną treścią logów, `meta.json` z raportem). Nic nie jest usuwane automatycznie. `ala analyze` bez `--db` trzyma dane tylko w pamięci i zapisuje wyłącznie raport z `-o`.
- **Pliki z uploadu:** nazwa jest oczyszczana (`Path(name).name`, ukośniki odwrotne zamieniane), więc upload nie zapisze pliku poza `inputs/`. Archiwa `.zip` nie są rozpakowywane na dysk (czytane w pamięci), więc nazwy członków archiwum nie tworzą plików.
- **Zapytania do logów** są kompilowane do SQL z parametrami (`backend/ala/query.py`); wartości z zapytania nie są wklejane do SQL (test `test_values_are_parameters_not_sql`).
- **Planowane:** opcjonalne podsumowanie AI (faza 7) ma być domyślnie wyłączone i działać tylko na zanonimizowanych danych, za wyraźną zgodą ([PLAN.md §8](PLAN.md#8-prywatność-i-anonimizacja)). Obecny kod nie zawiera żadnej integracji z modelami językowymi.

### Własne reguły YAML

Reguły specyficzne dla firmy albo urządzenia (nazwy pakietów, tagi, znane błędy) nie trafiają do publicznego repozytorium: trzymaj je w osobnym, prywatnym katalogu i wskazuj przez `--rules` albo `ALA_RULES` ([RULES.md](RULES.md)). Reguły są tylko czytane (YAML przez `yaml.safe_load`, bez wykonywania kodu), a ich wyrażenia regularne działają lokalnie na Twoich logach. Uważaj na wyrażenia z zagnieżdżonymi kwantyfikatorami (np. `(a+)+`): na długiej linii mogą bardzo spowolnić analizę.

## 4. Strażnik prywatności fixtures

Test `backend/tests/test_fixtures.py` sprawdza każdy plik w `backend/tests/fixtures/` (rekurencyjnie, oprócz `README.md`), czytany jako UTF-8:

| Wzorzec | Wyrażenie | Dozwolone wyjątki |
|---|---|---|
| e-mail | `[\w.+-]+@<domena zaczynająca się literą>.<TLD z liter>` | domeny `example.com` / `example.org`; identyfikatory HAL typu `provider@2.7` nie pasują (domena musi zaczynać się literą i mieć literowy TLD) |
| telefon | `+NN NNN NNN NNN` (opcjonalne spacje lub myślniki) | – |
| IMEI | `IMEI` + 15 cyfr (bez rozróżniania wielkości liter) | – |
| adres MAC | `XX:XX:XX:XX:XX:XX` | tylko syntetyczne z prefiksem `00:11:22` |

Dodatkowo `test_email_guard` pilnuje samego wzorca (np. `jan.kowalski@firma.pl` musi zostać wykryty, `dev@example.com` nie). `test_fixture_library_not_empty` pilnuje, że biblioteka nie jest pusta.

Ograniczenia: test nie wykryje m.in. nazw kontaktów, numerów VIN, numerów seryjnych urządzeń, lokalizacji GPS, SSID sieci, numerów telefonów w innym zapisie (np. bez `+`, `48123456789`), nazw kont, adresów IP. Te rzeczy trzeba usunąć ręcznie przed dodaniem fixture'a.

`.gitignore` blokuje typowe nazwy surowych logów (`*.log`, `logcat*.txt`, `dumpsys*.txt`, `bugreport*.zip`, `bugreport*.txt`) oraz dane sesji (`.ala/`, `sessions/`, `*.duckdb`), z wyjątkiem `backend/tests/fixtures/**`.

## 5. Dane osobowe w logach

Logi z Androida, szczególnie z Bluetooth, synchronizacji telefonu i systemów samochodowych, zawierają m.in.:

| Rodzaj | Gdzie zwykle |
|---|---|
| adresy MAC (BT, Wi-Fi) | `bt_stack`, `BluetoothAdapter`, `WifiService`, dumpsys `bluetooth_manager` |
| numery telefonów, nazwy i zdjęcia kontaktów, treść SMS | PBAP/MAP (synchronizacja książki i wiadomości), `Telecom`, `Dialer` |
| IMEI, IMSI, ICCID, numery seryjne | `RIL`, bufor `radio`, `getprop` (`ro.serialno`), nagłówek bugreportu |
| VIN, dane pojazdu | `CarService`, VHAL, dumpsys `car_service` |
| e-maile, nazwy kont | `AccountManager`, synchronizacja, dumpsys `account` |
| lokalizacja | `LocationManager`, GNSS, nawigacja |
| SSID, adresy IP | Wi-Fi, `ConnectivityService`, `netd` |
| nazwy i wersje zainstalowanych aplikacji | dumpsys `package` |

**Anonimizacja** (`ala anonymize`, `--anonymize` w `analyze` i `compare`, *Anonymized report* i parametr `anonymize` w API, `Write Log Report  anonymize=True` w Robot Framework) zamienia na spójne pseudonimy adresy MAC i IP, e-maile, numery telefonów, IMEI/IMSI/ICCID/MEID, numery seryjne, VIN, SSID i współrzędne GPS ([USER_GUIDE.md `anonymize`](USER_GUIDE.md#anonymize)). Wykrywanie opiera się na wzorcach: **nie** obejmuje imion i nazwisk z kontaktów, nazw urządzeń Bluetooth, nazw kont ani treści wiadomości, a nietypowo zapisany numer może zostać pominięty. Plik `--map` zawiera prawdziwe dane. Bez anonimizacji raporty HTML i JSON zawierają linie dowodów z logu, opisy findingów z nazwami procesów i odcisk builda, a raport JSON także ścieżki plików wejściowych (z nazwą użytkownika w ścieżce katalogu domowego).

## 6. Zalecenia dla prawdziwych logów

1. **Nie commituj surowych logów** ani raportów z nich (zob. [CONTRIBUTING.md](../CONTRIBUTING.md#logi-i-prywatność)); do repozytorium trafiają tylko zanonimizowane fragmenty w `backend/tests/fixtures/`, a test prywatności musi przechodzić.
2. **Trzymaj `ALA_HOME` poza katalogami synchronizowanymi** z chmurą i poza repozytorium; usuwaj foldery sesji, gdy przestają być potrzebne (zawierają pełne logi i bazę DuckDB).
3. **Raport przed wysłaniem przejrzyj** – dowody w raporcie to dosłowne linie logu. Logi i raporty wychodzące poza zespół generuj z anonimizacją (`ala anonymize`, `--anonymize`), a potem sprawdź wynik pod kątem tego, czego wzorce nie wykrywają (nazwy kontaktów i urządzeń). Do zgłoszeń wklejaj tylko niezbędny fragment.
4. **Nie wystawiaj serwera na sieć** (`--host 0.0.0.0`) na wspólnym stanowisku; API nie ma uwierzytelniania.
5. **Na stanowisku z kilkoma urządzeniami zawsze podawaj `--serial`**; usługi dumpsys podawaj bez argumentów albo z argumentami z §1.2.
6. **Pliki z niezaufanych źródeł** (bugreporty od osób trzecich) analizuj jak każde dane: narzędzie tylko je czyta i nie wykonuje ich zawartości, ale baza i raport będą zawierały ich treść; nie otwieraj takich raportów z założeniem, że są „czyste”.
7. Gdy fixture powstaje z prawdziwego logu: usuń wszystko, co niepotrzebne dla scenariusza, zamień identyfikatory na syntetyczne (`com.example.*`, `00:11:22:…`, `@example.com`, `Demo Phone`, odciski `example/demo/…:test-keys`), sprawdź plik testem `pytest tests/test_fixtures.py` i przejrzyj go ręcznie pod kątem rzeczy, których test nie wykrywa (§4).
