# Fixtures

Pliki wejściowe do testów parserów i analizatorów. Pliki są zachowywane bajt w bajt (`.gitattributes`: `-text`), żeby dało się testować CRLF, kody ANSI i kodowania.

## Zasady

- **Tylko dane syntetyczne albo zanonimizowane.** Test `tests/test_fixtures.py` sprawdza, czy nie ma tu adresów e-mail, numerów telefonów, IMEI ani prawdziwych adresów MAC.
- Syntetyczne adresy MAC zaczynają się od `00:11:22`, e-maile kończą się na `@example.com`.
- Nazwa pliku mówi, co zawiera: `<źródło>/<format>_<scenariusz>.txt`, np. `logcat/threadtime_java_crash.txt`.
- Do każdego pliku używanego w teście golden dodaj oczekiwany wynik w `tests/golden/` (od fazy 1).

## Zawartość

| Plik | Opis |
|---|---|
| `logcat/threadtime_mixed.txt` | syntetyczny logcat `-v threadtime -b all`: boot, crash Java, ANR, kill LMK, skipped frames, rozłączenie BT, `avc: denied`, chatty |
