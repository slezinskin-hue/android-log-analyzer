# Współtworzenie

## Logi i prywatność

Logi z Androida (zwłaszcza z Bluetooth i synchronizacji telefonu) zawierają dane osobowe: adresy MAC, numery telefonów, kontakty, IMEI, VIN, e-maile, lokalizacje.

- **Nie commituj surowych logów.** `.gitignore` blokuje typowe nazwy (`*.log`, `logcat*.txt`, `bugreport*.zip` …).
- Pliki testowe trafiają wyłącznie do `backend/tests/fixtures/` i **muszą być zanonimizowane** (docelowo: `ala anonymize`).
- W zgłoszeniach (issues) wklejaj tylko niezbędny, zanonimizowany fragment logu.

## Gałęzie i commity

- Gałąź główna: `main`. Zmiany przez pull requesty z gałęzi `feature/...`, `fix/...`, `rules/...`.
- Commity w stylu [Conventional Commits](https://www.conventionalcommits.org/): `feat(parser): ...`, `fix(bt): ...`, `docs: ...`, `test: ...`.

## Środowisko

Wymagania: Python 3.12+, Node.js 22+.

**Backend** (z katalogu `backend/`):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1        # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
ruff check . ; ruff format --check . ; mypy ala ; pytest
python -m ala serve --reload      # API (i zbudowany UI) na http://127.0.0.1:8000
```

Narzędzie uruchamiaj przez `python -m ala`. Plik `ala.exe` w `.venv\Scripts` to automatycznie wygenerowany przez pip launcher; niektóre antywirusy (np. Norton) błędnie oznaczają go jako podejrzany.

**Frontend** (z katalogu `frontend/`):

```powershell
npm ci
npm run dev                       # UI na http://localhost:5173 z hot reload (proxy /api → backend)
npm run lint ; npm run typecheck ; npm test ; npm run build
```

Zmienne środowiskowe: `ALA_HOME` (katalog sesji, domyślnie `~/.ala`), `ALA_ADB` (ścieżka do adb), `ALA_UI_DIR` (zbudowany frontend; domyślnie `frontend/dist`).

Tryb na żywo bez urządzenia: testy używają udawanego adb (`backend/tests/fakes.py`). Do ręcznych prób można wskazać przez `ALA_ADB` własny skrypt, który odpowiada jak adb.

## Nowe reguły analizy

1. Dodaj regułę YAML (format opisany w [docs/PLAN.md](docs/PLAN.md#55-silnik-reguł-rozszerzalność-bez-kodu)).
2. Dodaj zanonimizowany fragment logu, który ją wyzwala, oraz taki, który nie powinien jej wyzwolić.
3. Sprawdź: `ala rules test twoja_regula.yaml fragment.txt`.

## Nowe parsery / analizatory

Każdy parser i analizator potrzebuje testów jednostkowych oraz testu golden (oczekiwana lista findingów dla pliku z `fixtures/`).
