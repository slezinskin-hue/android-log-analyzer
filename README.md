# Android Log Analyzer

Narzędzie do kompleksowej analizy logów z urządzeń z Androidem. Wczytujesz **logcat**, **dumpsys** albo **bugreport**, a program sam rozpoznaje format, parsuje dane i pokazuje, co poszło nie tak: crashe, ANR-y, restarty, problemy z pamięcią, wydajnością, Bluetooth, audio, zasilaniem i inne.

> **Status:** wersja 0.1.0 ([CHANGELOG](CHANGELOG.md)), fazy 0–6. Analiza logcata, dumpsys, bugreportu (`.zip`/`.txt`), dmesg, tombstone'ów i śladów ANR z pliku albo na żywo z urządzenia (adb), w przeglądarce i z linii poleceń, ze wspólną osią czasu i powiązaniami między problemami. Moduły domenowe (Bluetooth, audio, Android Automotive, zasilanie, termika, Wi-Fi, SELinux) i własne reguły w YAML. Porównanie dwóch logów (CLI i UI), health score, anonimizacja, raporty do CI (JUnit, Markdown), zgłoszenia do Jiry i biblioteka Robot Framework. Pełny plan: [docs/PLAN.md](docs/PLAN.md).
>
> Uruchomienie środowiska deweloperskiego: [CONTRIBUTING.md](CONTRIBUTING.md#środowisko).

## Szybki start (Windows)

Dwuklik na **`start.bat`**: przy pierwszym uruchomieniu tworzy środowisko Pythona i buduje interfejs (potrzebne Python 3.12+ i Node.js 22+), potem otwiera http://127.0.0.1:8000. Polecenia z konsoli: **`ala.bat`**, np. `ala analyze logcat.txt -o raport.html`. Zebranie logów z podłączonego urządzenia: **`collect.bat`**. Szczegóły: [docs/USER_GUIDE.md](docs/USER_GUIDE.md#najprościej-windows-startbat).

## Interfejs w przeglądarce

```powershell
start.bat                                         # albo ręcznie:
cd frontend; npm ci; npm run build; cd ..        # raz, po każdej zmianie frontendu
python -m ala serve                               # http://127.0.0.1:8000
```

- **Otwórz plik:** przeciągnij logcat (także `.zip`, `.gz`, kilka plików naraz) i dostajesz przegląd, listę problemów z liniami logu oraz przeglądarkę logów.
- **Urządzenie na żywo:** wybierz urządzenie z listy `adb devices` (albo połącz się po Wi-Fi podając IP), ustaw zrzuty dumpsys i interwał, kliknij *Start live analysis*. Problemy pojawiają się chwilę po wystąpieniu, log przewija się na bieżąco, zrzuty dumpsys są w osobnej zakładce.
- **Przeglądarka logów:** płynna przy milionach linii, filtr po poziomie i język zapytań, np. `level:E tag:Bt* -tag:chatty "timeout" proc:com.example.* /fail(ed|ure)/`. *Show in log* przy problemie przenosi do jego linii.
- **Znane problemy:** *Mark as known* przy problemie albo plik YAML (`--baseline known.yaml`): znane problemy zostają w raporcie, ale nie psują CI (`--fail-on`, JUnit, `compare --fail-on-new`).
- **Porównanie sesji i health score:** formularz *Compare two sessions* na stronie startowej porównuje dowolne dwie sesje (nowe, zniknięte i zmienione problemy, tagi, czas startu); każda sesja ma ocenę 0–100 na pierwszy rzut oka.
- **Tylko odczyt:** narzędzie wykonuje wyłącznie `logcat` (bez `-c`), `dumpsys`, `getprop`. Lista dozwolonych poleceń jest w kodzie i w testach, więc bezpiecznie działa na współdzielonym stanowisku.
- Sesje (nagrany `logcat.txt`, zrzuty `dumpsys/`, `getprop.txt`, baza DuckDB) zapisują się w `%USERPROFILE%\.ala\sessions` (zmienna `ALA_HOME` zmienia katalog) i można je otworzyć ponownie po restarcie.

## Bugreport, kernel, tombstone'y, ślady ANR

- **bugreport.zip / .txt** (`adb bugreport` albo „Zgłoś błąd” w opcjach programisty): narzędzie rozbiera tekst `dumpstate` na sekcje i kieruje je do właściwych parserów: logcat (bufory main, system, events… łączone po czasie), dmesg, `getprop` (model, wersja, strefa czasowa), dumpsys, ślady ANR, tombstone'y; pozostałe sekcje są do przejrzenia w zakładce *Sections*. Z archiwum biorą też udział pliki `FS/data/tombstones/*` i `FS/data/anr/*`; binaria (proto, obrazy) są pomijane.
- **Osobne pliki:** `dmesg` (także `dmesg -T`), tombstone, `traces.txt` / `anr_*`.
- **Nowe analizy:** kernel panic, oops, soft/hard lockup, zawieszone zadania, OOM killer, błędy pamięci masowej, alarmy temperatury, ostrzeżenia `WARNING:`, crashe usług natywnych uruchamianych przez init. Crashe natywne z logcata i z tombstone'ów są łączone w jeden problem z pełnym backtrace'em.
- **ANR + ślady wątków:** problem ANR pokazuje, co robił wątek main (stan, stos, na jaką blokadę czeka i kto ją trzyma), a podpowiedź zależy od stanu wątku. Zakleszczenia (cykl blokad z udziałem main) są osobnym problemem.
- **Korelacja:** powiązane problemy (ANR ↔ zakleszczenie, pętla restartów ↔ crash, Watchdog ↔ restart frameworku, crash/ANR ↔ kille LMK tuż przed nim), kontekst „co było tuż przed restartem urządzenia”. Zakładka *Timeline* pokazuje wszystkie zdarzenia na torach (start, system, crashe/ANR, procesy, pamięć, a od fazy 5 także zasilanie, samochód, Bluetooth, audio, sieć i termika).

## Moduły domenowe i własne reguły (faza 5)

- **Reguły YAML:** analiza bez zmiany kodu. Pięć typów: pojedynczy wpis, N wystąpień w oknie czasu, sekwencja „A, a potem (nie) B w czasie T”, brak oczekiwanego wpisu, skok częstotliwości. Grupowanie po fragmentach komunikatu, szablony tytułów, zdarzenia na osi czasu. Format: [docs/RULES.md](docs/RULES.md).
- **Wbudowane reguły (33):** Bluetooth (restart stosu, błędy HCI, parowanie, nieudane i zrywane połączenia profili, stan adaptera na osi czasu), audio (śmierć audioserver, blokady zapisu, underruny, błędy HAL), Android Automotive (stany zasilania na osi czasu, zawieszony `SHUTDOWN_PREPARE`, restart zamiast wybudzenia z uśpienia, błędy właściwości VHAL, restart CarService, przełączanie użytkownika, kamera EVS), zasilanie i termika, Wi-Fi i DHCP, binder, zacinanie UI, StrictMode, instalacje pakietów, gubione zdarzenia wejścia.
- **SELinux:** odmowy `avc: denied` zgrupowane po domenie, typie i klasie (bez duplikatów z dmesg/logcata), z gotowymi propozycjami reguł w stylu `audit2allow`.
- **Prywatne reguły projektu** trzymasz poza repozytorium i wskazujesz przez `--rules` albo `ALA_RULES`; mogą też wyłączać lub nadpisywać wbudowane.

```powershell
python -m ala analyze logcat.txt --rules D:\ivi-rules        # wbudowane + własne reguły
python -m ala rules test D:\ivi-rules\radio.yaml sample.txt  # czy reguła łapie swój przypadek
python -m ala rules list                                     # aktywne reguły
```

## Porównanie, CI, anonimizacja i Robot Framework (faza 6)

- **Porównanie dwóch logów** (`ala compare ok.txt fail.txt`): nowe, zniknięte i zmienione problemy, tagi, które nagle przybyły lub ubyły, czas startu; raport HTML/JSON/Markdown i `--fail-on-new high` do wykrywania regresji w CI.
- **Raporty do CI:** JUnit XML (`--junit wynik.xml`: każdy problem ≥ progu to nieudany test w Jenkinsie/GitLabie) i Markdown.
- **Jira:** w UI przyciski *Copy for Jira* (wiki markup z liniami logu) i *Copy as Markdown* przy każdym problemie.
- **Anonimizacja** (`ala anonymize`, `--anonymize`, *Anonymized report* w UI): adresy MAC i IP, telefony, e-maile, IMEI/IMSI, numery seryjne, VIN, SSID i GPS zamieniane na spójne pseudonimy (ten sam MAC → ten sam pseudonim, więc korelacja dalej działa).
- **Robot Framework** (`Library  ala.robot.AndroidLogAnalyzer`): testy same sprawdzają logi, także na żywo w trakcie każdego testu (`Mark Findings` + `since=`). Opis: [docs/ROBOT_FRAMEWORK.md](docs/ROBOT_FRAMEWORK.md).

```powershell
python -m ala compare przebieg_ok.txt przebieg_fail.txt -o diff.html --fail-on-new high
python -m ala analyze logcat.txt --junit ala.xml --fail-on high
python -m ala anonymize bugreport.zip -o bugreport_anon
```

## Test Lab: wyniki testów Google (CTS, VTS, CATBox)

Import wyników Trade Federation (`results/<czas>.zip` albo `test_result.xml`, opcjonalnie z folderem `logs`): moduły, nieudane testy ze stack trace i **findingami z logcata w chwili błędu**, porównanie dwóch przebiegów test po teście (nowe błędy, naprawione, wciąż nieudane). W UI zakładka *Test Lab* z działem *Learn* o tym, czym są te zestawy i jak czytać wynik. Opis i plan uruchamiania testów na emulatorze: [docs/CTS_VTS.md](docs/CTS_VTS.md).

```powershell
python -m ala testlab import results\2026.12.13_10.00.00.zip logs.zip
python -m ala testlab compare <przebieg_bazowy> <przebieg_nowy> --fail-on-new
```

## Dumpsys

- **Wejście:** pełny `adb shell dumpsys` (podział po `DUMP OF SERVICE`) albo pojedyncza usługa (`dumpsys meminfo`, `cpuinfo`, `gfxinfo`, `package`, `activity processes` …), rozpoznawana po treści. W trybie na żywo zrzuty zbierane okresowo są parsowane od razu.
- **Parsery:** meminfo (procesy PSS/RSS, grupy OOM, kategorie, RAM całkowity/wolny/zajęty/utracony, ZRAM), cpuinfo (load, procesy, user/kernel/iowait), gfxinfo (klatki, % zacinających się, percentyle), package (wersje, systemowe/użytkownika, instalator), activity (wznowiona aktywność, lista LRU procesów), thermalservice (status termiczny, czujniki), bluetooth_manager (stan, liczba crashy stosu), car_service (stan zasilania, garage mode, stan jazdy) i audio (stos audio focus, wyciszone strumienie). Inne usługi są dostępne jako tekst.
- **Analizy:** mało wolnej pamięci, ciągły wzrost pamięci procesu w kolejnych zrzutach (podejrzenie wycieku), wysokie i długotrwałe użycie CPU, wysoki I/O wait, zacinanie UI, throttling termiczny, crashe stosu Bluetooth.
- **UI:** zakładka *dumpsys* z tabelami (Summary) i surowym tekstem (Raw), a w *Overview* wykresy wolnego RAM-u, pamięci największych procesów i CPU w czasie.

## Tryb na żywo z linii poleceń

```powershell
python -m ala devices                                  # urządzenia widoczne dla adb
python -m ala devices --connect 192.168.1.20           # adb connect (Wi-Fi), potem lista
python -m ala live --serial <serial>                   # problemy na bieżąco, Ctrl+C kończy
python -m ala live -s <serial> --dumpsys meminfo,cpuinfo,car_service --interval 120
```

Po zakończeniu w katalogu sesji powstaje `report.html`. Własną ścieżkę do adb ustawia zmienna `ALA_ADB`.

Jednorazowe zebranie logów z urządzenia (tylko odczyt) do folderu `logs\<model>_<data>`: logcat ze wszystkich buforów, dmesg, getprop, dumpsys usług IVI i opcjonalnie bugreport. Na Windows: `collect.bat`.

```powershell
python -m ala collect                                  # jedno urządzenie albo wybór z listy
python -m ala collect -s <serial> --bugreport --analyze
```

## Analiza plików z linii poleceń (faza 1)

```powershell
python -m ala analyze logcat.txt                       # lista problemów w konsoli
python -m ala analyze logcat.txt -o raport.html        # raport HTML (jeden plik)
python -m ala analyze logi\ -o wynik.json              # katalog, .zip, .gz, logcat.0..N
python -m ala analyze logcat.txt --fail-on high        # kod wyjścia 1 przy problemach >= high (CI)
python -m ala analyze logcat.txt --year 2025           # rok, gdy log go nie zawiera
python -m ala detect plik.txt                          # jaki to plik i format
```

- **Wejście:** logcat we wszystkich formatach `-v` (`threadtime`, `time`, `brief`, `process`, `tag`, `long`, z modyfikatorami `year`, `epoch`, `monotonic`, `uid`, `usec`, `zone`, `color`), wiele plików, katalogi, `.zip`, `.gz`, rotowane `logcat.N`. Kodowanie wykrywane automatycznie, łącznie z UTF-16 z `adb logcat > plik` w PowerShellu 5.
- **Normalizacja:** rok dla logów bez roku (z daty pliku, przejście przez Nowy Rok), skoki zegara, podział na starty systemu, mapowanie PID → nazwa procesu.
- **Analizy:**

  | Reguła | Co wykrywa |
  |---|---|
  | `crash.java` | `FATAL EXCEPTION`, grupowane po sygnaturze (wyjątek, przyczyna źródłowa, ramki kodu aplikacji), z podpowiedzią dla typowych wyjątków |
  | `crash.native` | `Fatal signal` i zrzut `DEBUG`: sygnał, adres, `Abort message`, backtrace, build fingerprint |
  | `anr` | `ANR in` i zdarzenie `am_anr` (połączone), rodzaj ANR i podpowiedź |
  | `system.watchdog`, `system.framework_restart` | Watchdog zabijający system_server, restart frameworku |
  | `memory.lmk` | kille lmkd z wagą zależną od `oom_score_adj` (cache, usługa, widoczny, pierwszy plan, systemowy) |
  | `process.restart_loop`, `process.service_restart` | pętle restartów i usługi wznawiane po crashu |
  | `boot.reboot`, `boot.soft_restart`, `boot.incomplete`, `clock.jump` | restarty urządzenia w trakcie logu, restart samego Androida (soft reboot), niedokończony start, skoki zegara |
  | `logging.dropped`, `logging.chatty`, `logging.storm` | utrata logów w logd, zwinięte linie, burze logów |

- **Wydajność:** ok. 180 tys. linii/s (1 mln linii, 92 MB w ok. 6 s na laptopie).

## Dokumentacja

Pełna dokumentacja jest w [docs/](docs/README.md): architektura, obsługiwane formaty, opis każdej reguły analizy, instrukcja użytkownika (CLI, UI, język zapytań, tryb na żywo), REST API, praca nad projektem oraz bezpieczeństwo i prywatność.

## Dalsze plany

Szczegóły i kolejność w [docs/PLAN.md](docs/PLAN.md):

- **Sprawdzenie reguł domenowych i parserów `car_service` / `audio` na logach z prawdziwego IVI.**
- **Pakowanie do jednego `.exe`**, opcjonalne podsumowanie AI (faza 7).

## Stos technologiczny

Python 3.12+ · DuckDB · FastAPI · Typer · React + TypeScript + Vite · TanStack Virtual · wykresy w SVG

## Struktura repozytorium

```
backend/    silnik analizy (pakiet `ala`), API, CLI, testy
frontend/   interfejs webowy
docs/       dokumentacja i plan
```

Wbudowane reguły YAML są w `backend/ala/rules/builtin/`; własne trzymaj poza repozytorium.

## Współtworzenie

Zobacz [CONTRIBUTING.md](CONTRIBUTING.md). **Nigdy nie wrzucaj do repozytorium ani do zgłoszeń surowych logów z urządzeń** — zawierają dane osobowe. Używaj wyłącznie zanonimizowanych plików.

## Licencja

[MIT](LICENSE)
