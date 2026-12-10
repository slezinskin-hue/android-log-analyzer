# Współtworzenie

## Logi i prywatność

Logi z Androida (zwłaszcza z Bluetooth i synchronizacji telefonu) zawierają dane osobowe: adresy MAC, numery telefonów, kontakty, IMEI, VIN, e-maile, lokalizacje.

- **Nie commituj surowych logów.** `.gitignore` blokuje typowe nazwy (`*.log`, `logcat*.txt`, `bugreport*.zip` …).
- Pliki testowe trafiają wyłącznie do `backend/tests/fixtures/` i **muszą być zanonimizowane** (docelowo: `ala anonymize`).
- W zgłoszeniach (issues) wklejaj tylko niezbędny, zanonimizowany fragment logu.

## Gałęzie i commity

- Gałąź główna: `main`. Zmiany przez pull requesty z gałęzi `feature/...`, `fix/...`, `rules/...`.
- Commity w stylu [Conventional Commits](https://www.conventionalcommits.org/): `feat(parser): ...`, `fix(bt): ...`, `docs: ...`, `test: ...`.

## Środowisko (gdy powstanie kod)

```bash
# backend
cd backend
python -m venv .venv
.venv/Scripts/activate      # Windows; na Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
ruff check . && mypy ala && pytest

# frontend
cd frontend
npm ci
npm run lint && npm test
```

## Nowe reguły analizy

1. Dodaj regułę YAML (format opisany w [docs/PLAN.md](docs/PLAN.md#55-silnik-reguł-rozszerzalność-bez-kodu)).
2. Dodaj zanonimizowany fragment logu, który ją wyzwala, oraz taki, który nie powinien jej wyzwolić.
3. Sprawdź: `ala rules test twoja_regula.yaml fragment.txt`.

## Nowe parsery / analizatory

Każdy parser i analizator potrzebuje testów jednostkowych oraz testu golden (oczekiwana lista findingów dla pliku z `fixtures/`).
