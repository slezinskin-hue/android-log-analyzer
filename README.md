# Android Log Analyzer

Narzędzie do kompleksowej analizy logów z urządzeń z Androidem. Wczytujesz **logcat**, **dumpsys** albo **bugreport**, a program sam rozpoznaje format, parsuje dane i pokazuje, co poszło nie tak: crashe, ANR-y, restarty, problemy z pamięcią, wydajnością, Bluetooth, audio, zasilaniem i inne.

> **Status:** faza 0 — szkielet projektu (model danych, CLI, API, UI). Analiza logów pojawi się w fazie 1. Pełny plan: [docs/PLAN.md](docs/PLAN.md).
>
> Uruchomienie środowiska deweloperskiego: [CONTRIBUTING.md](CONTRIBUTING.md#środowisko).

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
