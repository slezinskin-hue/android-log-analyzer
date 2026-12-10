# Android Log Analyzer

Narzędzie do kompleksowej analizy logów z urządzeń z Androidem. Wczytujesz **logcat**, **dumpsys** albo **bugreport**, a program sam rozpoznaje format, parsuje dane i pokazuje, co poszło nie tak: crashe, ANR-y, restarty, problemy z pamięcią, wydajnością, Bluetooth, audio, zasilaniem i inne.

> **Status:** faza 4. Analiza logcata, dumpsys, bugreportu (`.zip`/`.txt`), dmesg, tombstone'ów i śladów ANR z pliku albo na żywo z urządzenia (adb), w przeglądarce i z linii poleceń, ze wspólną osią czasu i powiązaniami między problemami. Pełny plan: [docs/PLAN.md](docs/PLAN.md).
>
> Uruchomienie środowiska deweloperskiego: [CONTRIBUTING.md](CONTRIBUTING.md#środowisko).

## Interfejs w przeglądarce

```powershell
cd frontend; npm ci; npm run build; cd ..        # raz, po każdej zmianie frontendu
python -m ala serve                               # http://127.0.0.1:8000
```

- **Otwórz plik:** przeciągnij logcat (także `.zip`, `.gz`, kilka plików naraz) i dostajesz przegląd, listę problemów z liniami logu oraz przeglądarkę logów.
- **Urządzenie na żywo:** wybierz urządzenie z listy `adb devices` (albo połącz się po Wi-Fi podając IP), ustaw zrzuty dumpsys i interwał, kliknij *Start live analysis*. Problemy pojawiają się chwilę po wystąpieniu, log przewija się na bieżąco, zrzuty dumpsys są w osobnej zakładce.
- **Przeglądarka logów:** płynna przy milionach linii, filtr po poziomie i język zapytań, np. `level:E tag:Bt* -tag:chatty "timeout" proc:com.example.* /fail(ed|ure)/`. *Show in log* przy problemie przenosi do jego linii.
- **Tylko odczyt:** narzędzie wykonuje wyłącznie `logcat` (bez `-c`), `dumpsys`, `getprop`. Lista dozwolonych poleceń jest w kodzie i w testach, więc bezpiecznie działa na współdzielonym stanowisku.
- Sesje (nagrany `logcat.txt`, zrzuty `dumpsys/`, `getprop.txt`, baza DuckDB) zapisują się w `%USERPROFILE%\.ala\sessions` (zmienna `ALA_HOME` zmienia katalog) i można je otworzyć ponownie po restarcie.

## Bugreport, kernel, tombstone'y, ślady ANR

- **bugreport.zip / .txt** (`adb bugreport` albo „Zgłoś błąd” w opcjach programisty): narzędzie rozbiera tekst `dumpstate` na sekcje i kieruje je do właściwych parserów: logcat (bufory main, system, events… łączone po czasie), dmesg, `getprop` (model, wersja, strefa czasowa), dumpsys, ślady ANR, tombstone'y; pozostałe sekcje są do przejrzenia w zakładce *Sections*. Z archiwum biorą też udział pliki `FS/data/tombstones/*` i `FS/data/anr/*`; binaria (proto, obrazy) są pomijane.
- **Osobne pliki:** `dmesg` (także `dmesg -T`), tombstone, `traces.txt` / `anr_*`.
- **Nowe analizy:** kernel panic, oops, soft/hard lockup, zawieszone zadania, OOM killer, błędy pamięci masowej, alarmy temperatury, ostrzeżenia `WARNING:`, crashe usług natywnych uruchamianych przez init. Crashe natywne z logcata i z tombstone'ów są łączone w jeden problem z pełnym backtrace'em.
- **ANR + ślady wątków:** problem ANR pokazuje, co robił wątek main (stan, stos, na jaką blokadę czeka i kto ją trzyma), a podpowiedź zależy od stanu wątku. Zakleszczenia (cykl blokad z udziałem main) są osobnym problemem.
- **Korelacja:** powiązane problemy (ANR ↔ zakleszczenie, pętla restartów ↔ crash, Watchdog ↔ restart frameworku, crash/ANR ↔ kille LMK tuż przed nim), kontekst „co było tuż przed restartem urządzenia”. Zakładka *Timeline* pokazuje wszystkie zdarzenia na torach (start, system, crashe/ANR, procesy, pamięć).

## Dumpsys

- **Wejście:** pełny `adb shell dumpsys` (podział po `DUMP OF SERVICE`) albo pojedyncza usługa (`dumpsys meminfo`, `cpuinfo`, `gfxinfo`, `package`, `activity processes` …), rozpoznawana po treści. W trybie na żywo zrzuty zbierane okresowo są parsowane od razu.
- **Parsery:** meminfo (procesy PSS/RSS, grupy OOM, kategorie, RAM całkowity/wolny/zajęty/utracony, ZRAM), cpuinfo (load, procesy, user/kernel/iowait), gfxinfo (klatki, % zacinających się, percentyle), package (wersje, systemowe/użytkownika, instalator), activity (wznowiona aktywność, lista LRU procesów). Inne usługi są dostępne jako tekst.
- **Analizy:** mało wolnej pamięci, ciągły wzrost pamięci procesu w kolejnych zrzutach (podejrzenie wycieku), wysokie i długotrwałe użycie CPU, wysoki I/O wait, zacinanie UI.
- **UI:** zakładka *dumpsys* z tabelami (Summary) i surowym tekstem (Raw), a w *Overview* wykresy wolnego RAM-u, pamięci największych procesów i CPU w czasie.

## Tryb na żywo z linii poleceń

```powershell
python -m ala devices                                  # urządzenia widoczne dla adb
python -m ala devices --connect 192.168.1.20           # adb connect (Wi-Fi), potem lista
python -m ala live --serial <serial>                   # problemy na bieżąco, Ctrl+C kończy
python -m ala live -s <serial> --dumpsys meminfo,cpuinfo,car_service --interval 120
```

Po zakończeniu w katalogu sesji powstaje `report.html`. Własną ścieżkę do adb ustawia zmienna `ALA_ADB`.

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
  | `boot.reboot`, `boot.incomplete`, `clock.jump` | restarty urządzenia w trakcie logu, niedokończony start, skoki zegara |
  | `logging.dropped`, `logging.chatty`, `logging.storm` | utrata logów w logd, zwinięte linie, burze logów |

- **Wydajność:** ok. 180 tys. linii/s (1 mln linii, 92 MB w ok. 6 s na laptopie).

## Dokumentacja

Pełna dokumentacja jest w [docs/](docs/README.md): architektura, obsługiwane formaty, opis każdej reguły analizy, instrukcja użytkownika (CLI, UI, język zapytań, tryb na żywo), REST API, praca nad projektem oraz bezpieczeństwo i prywatność.

## Dalsze plany

Szczegóły i kolejność w [docs/PLAN.md](docs/PLAN.md):

- **Moduły domenowe** — Bluetooth, Audio, Android Automotive (CarService, VHAL, zasilanie), SELinux, Wi-Fi, termika (faza 5).
- **Własne reguły w YAML** — bez zmian w kodzie, także prywatne reguły projektu poza repozytorium (faza 5).
- **Porównanie dwóch logów**, JUnit XML, eksport do Jiry, anonimizacja, biblioteka Robot Framework (faza 6).
- **Pakowanie do jednego `.exe`**, opcjonalne podsumowanie AI (faza 7).

## Stos technologiczny

Python 3.12+ · DuckDB · FastAPI · Typer · React + TypeScript + Vite · TanStack Virtual · wykresy w SVG

## Struktura repozytorium

```
backend/    silnik analizy (pakiet `ala`), API, CLI, testy
frontend/   interfejs webowy
docs/       dokumentacja i plan
```

Katalog `rules/` na własne reguły YAML dojdzie w fazie 5.

## Współtworzenie

Zobacz [CONTRIBUTING.md](CONTRIBUTING.md). **Nigdy nie wrzucaj do repozytorium ani do zgłoszeń surowych logów z urządzeń** — zawierają dane osobowe. Używaj wyłącznie zanonimizowanych plików.

## Licencja

[MIT](LICENSE)
