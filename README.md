# Android Log Analyzer

Narzędzie do kompleksowej analizy logów z urządzeń z Androidem. Wczytujesz **logcat**, **dumpsys** albo **bugreport**, a program sam rozpoznaje format, parsuje dane i pokazuje, co poszło nie tak: crashe, ANR-y, restarty, problemy z pamięcią, wydajnością, Bluetooth, audio, zasilaniem i inne.

> **Status:** faza 1. Analiza logcata działa z linii poleceń i daje raport HTML/JSON. Interfejs webowy, dumpsys i bugreport pojawią się w kolejnych fazach. Pełny plan: [docs/PLAN.md](docs/PLAN.md).
>
> Uruchomienie środowiska deweloperskiego: [CONTRIBUTING.md](CONTRIBUTING.md#środowisko).

## Co już działa (faza 1)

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

## Planowane możliwości

- **Auto-detekcja formatu** — wszystkie formaty logcata (`threadtime`, `brief`, `long`, …), pełny i częściowy `dumpsys`, `bugreport.zip`, `dmesg`, tombstone'y, `traces.txt`.
- **Analiza logcata** — crashe Java i natywne zgrupowane po sygnaturze, ANR, Watchdog, pętle restartów, kille LMK, zacinanie UI, błędy binder, statystyki tagów, czas bootu.
- **Analiza dumpsys** — meminfo, cpuinfo, activity, package, gfxinfo, audio, bluetooth, car_service, thermal i inne.
- **Moduły domenowe** — Bluetooth, Audio, Android Automotive (CarService, VHAL, zasilanie), SELinux, Wi-Fi, termika.
- **Oś czasu i korelacja** zdarzeń z wielu źródeł, health score.
- **Własne reguły w YAML** — bez zmian w kodzie.
- **Interaktywne UI** — dashboard, lista problemów, szybka przeglądarka logów (10M+ linii), eksplorator dumpsys, porównanie dwóch logów.
- **CLI do CI** — raporty HTML/JSON/Markdown, JUnit XML, `--fail-on`, eksport do Jiry, biblioteka Robot Framework.
- **Prywatność** — działa w pełni lokalnie, anonimizacja adresów MAC, numerów telefonów, VIN itp.

## Planowany sposób użycia

Po instalacji (`pip install`) dostępna jest komenda `ala`; równoważnie `python -m ala`.

```bash
ala analyze bugreport.zip -o raport.html     # raport HTML
ala analyze logcat.txt --fail-on high        # do CI: kod wyjścia != 0 przy problemach
ala compare ok.txt fail.txt -o diff.html     # porównanie dwóch przebiegów
ala serve                                     # interaktywne UI w przeglądarce
```

## Stos technologiczny (proponowany)

Python 3.12+ · DuckDB · FastAPI · Typer · React + TypeScript + Vite · ECharts

## Struktura repozytorium

```
backend/    silnik analizy (pakiet `ala`), API, CLI, testy
frontend/   interfejs webowy
rules/      reguły użytkownika / projektu (YAML)
docs/       dokumentacja i plan
```

## Współtworzenie

Zobacz [CONTRIBUTING.md](CONTRIBUTING.md). **Nigdy nie wrzucaj do repozytorium ani do zgłoszeń surowych logów z urządzeń** — zawierają dane osobowe. Używaj wyłącznie zanonimizowanych plików.

## Licencja

[MIT](LICENSE)
