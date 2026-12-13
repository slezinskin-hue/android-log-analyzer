# Dokumentacja Android Log Analyzer

Dokumentacja opisuje wersję **0.1.0** (fazy 0–6 z [PLAN.md](PLAN.md) i część fazy 7); zmiany między wersjami: [CHANGELOG.md](../CHANGELOG.md). Rzeczy, które są dopiero w planach, są wyraźnie oznaczone jako *planowane* i odsyłają do planu.

| Dokument | Zawartość |
|---|---|
| [USER_GUIDE.md](USER_GUIDE.md) | Instalacja, uruchomienie, wszystkie polecenia CLI (także `compare` i `anonymize`), raporty HTML/JSON/Markdown/JUnit i zgłoszenia do Jiry, ekrany UI, język zapytań, raporty, kody wyjścia i CI, tryb na żywo (telefon, IVI po Wi-Fi), zmienne środowiskowe, rozwiązywanie problemów. |
| [FORMATS.md](FORMATS.md) | Wszystkie obsługiwane wejścia (logcat, dumpsys, bugreport, dmesg, tombstone, ślady ANR), wykrywanie formatu, kodowania, archiwa, normalizacja czasu, bootów i PID-ów. |
| [ANALYZERS.md](ANALYZERS.md) | Leksykon wszystkich reguł (`rule_id`), także wbudowanych reguł YAML i SELinux: co wykrywają, progi i stałe, waga, sygnatura, podpowiedź, łączenie i korelacja findingów. |
| [ROBOT_FRAMEWORK.md](ROBOT_FRAMEWORK.md) | Biblioteka Robot Framework: analiza logów z plików i na żywo w trakcie testów, słowa kluczowe, filtry. |
| [CTS_VTS.md](CTS_VTS.md) | Testy Google (CTS, CTS Verifier, VTS, CATBox, GTS, Trade Federation): czym są, jak działają, ograniczenia na Windows; projekt i fazy modułu *Test Lab*. |
| [RULES.md](RULES.md) | Format reguł YAML (pięć typów, grupowanie, szablony, oś czasu), własne i prywatne reguły (`--rules`, `ALA_RULES`), `ala rules test`. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Potok przetwarzania od wejścia do UI, moduły i ich odpowiedzialność, model danych, schemat DuckDB, wątki trybu na żywo, foldery sesji. |
| [API.md](API.md) | Każdy endpoint REST (`/api/...`): metoda, parametry, kształt odpowiedzi z przykładami, kody błędów. |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Środowisko deweloperskie, struktura repozytorium, testy, lint, CI, fixtures i pliki golden, udawane adb, jak dodać analizator / parser dumpsys / nowy rodzaj wejścia, konwencje. |
| [SECURITY_PRIVACY.md](SECURITY_PRIVACY.md) | Gwarancja „tylko odczyt” dla adb (lista dozwolonych poleceń), praca lokalna, dane osobowe w logach, strażnik prywatności fixtures, zalecenia dla prawdziwych logów. |
| [PLAN.md](PLAN.md) | Plan i roadmapa (fazy 0–7): docelowy zakres, którego część nie jest jeszcze zaimplementowana. |

Pozostałe dokumenty w repozytorium: [README.md](../README.md) (skrót możliwości), [CONTRIBUTING.md](../CONTRIBUTING.md) (zasady współtworzenia), [backend/tests/fixtures/README.md](../backend/tests/fixtures/README.md) (biblioteka plików testowych).
