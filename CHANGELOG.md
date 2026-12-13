# Zmiany

Format według [Keep a Changelog](https://keepachangelog.com/pl/1.1.0/), wersje według [SemVer](https://semver.org/lang/pl/). Do wersji 1.0 format danych (raport JSON, API, pliki reguł i znanych problemów) może się jeszcze zmieniać.

## [Unreleased]

### Dodane
- **Test Lab, faza T3:**
  - 7 lekcji z postępem, które zaliczają się same, gdy potwierdza je zaimportowany przebieg (`ala testlab lessons`, sekcja *Lessons*).
  - Ponawianie tylko nieudanych testów przez `--include-filter`, z podziałem na testy niestabilne (*flaky*), powtarzalne i nieuruchomione (`ala testlab retry`, *Retry failed tests*).
  - Przegląd HAL-i urządzenia z nazwami modułów VTS, tylko odczyt: `service list`, `lshal --neat` (`ala testlab hals`, *HALs of the device*). Lista dozwolonych poleceń adb dopuszcza teraz tylko te dwa nowe polecenia.
  - Postęp przebiegu „N/M testów” z licznika Tradefeda.
- **Test Lab, faza T2:** uruchamianie zestawów Google na emulatorze. Trade Federation działa w Ubuntu w WSL2 (sieć lustrzana, adb z Linuksa używa serwera adb z Windows), skrypt przygotowania hosta `backend/scripts/testlab_wsl_setup.sh`. Pobieranie CTS 14 i CATBox 14 z dl.google.com. Przebieg pojedynczego modułu lub testu z wyjściem na żywo i etapami, a na koniec automatyczny import wyniku i analiza logów błędów. Strażnik celu dopuszcza tylko emulatory (inne urządzenia tylko przez `ALA_TESTLAB_DEVICES`). `ala testlab host|download|run`, `/api/testlab/host|command|jobs`, panel *Run tests on an emulator* i widok zadania w UI. Sprawdzone na `ala_aaos`: `CtsGestureTestCases` 58/58 w 45 s, `CtsCarTestCases` 560/630 (2 błędy, 67 nie dotyczy) w 26 min. Logi błędów z CTS 14 r14, który nie wpisuje odnośników do wyniku, są dopasowywane po nazwie testu.
- **Test Lab** (faza T1, [docs/CTS_VTS.md](docs/CTS_VTS.md)): import wyników zestawów testów Google uruchamianych przez Trade Federation (CTS, VTS, CATBox; `test_result.xml` czytany strumieniowo), logi nieudanych testów przepuszczane przez analizator (findingi przy teście), porównanie przebiegów test po teście, zakładka *Test Lab* z działem *Learn* w UI, `ala testlab import|list|show|compare`, `/api/testlab/*`.
- `ala collect` i `collect.bat`: jednorazowe zebranie logów z urządzenia do folderu (logcat `-b all`, dmesg, getprop, dumpsys usług IVI, opcjonalnie bugreport, `collect.json` z opisem), tylko do odczytu. Gdy podłączonych jest kilka urządzeń, `collect` i `live` pytają, z którego zbierać.
- `boot.soft_restart`: restart Androida bez restartu jądra (crash system_server, Watchdog) jako osobny problem zamiast „Device rebooted”.
- `boot.previous` (info): koniec poprzedniego uruchomienia z `LAST LOGCAT` w bugreporcie.
- Test regresji z usterkami wywołanymi na emulatorze AAOS 14 (crash Java, crashe natywne, ANR, pętla crashy, crash system_server): każda daje dokładnie jeden problem.

### Poprawione
- Bugreport z Androida 14: bufor jądra był czytany dwa razy (`SYSTEM LOG` i `KERNEL LOG`), co podwajało zdarzenia jądra i dawało fałszywy restart; bufory w sekcji są teraz scalane osobno, a `LAST LOGCAT` nie jest liczony jako restart.
- Plik `anr_*`: procesy zrzucone tylko dla kontekstu (system_server, surfaceflinger …) nie są już zgłaszane jako ANR; proces z ANR jest brany z linii `Subject:`.
- Start bootu liczony od linii jądra `Linux version`, nie od `init first stage`.
- `dumpsys` z nazwą usługi zaczynającą się od `-` jest odrzucany.

## [0.1.0] – 2026-12-10

Pierwsze wydanie: fazy 0–6 z [docs/PLAN.md](docs/PLAN.md).

### Wejście i analiza
- Automatyczne rozpoznawanie formatu: logcat (wszystkie formaty `-v`, rotowane pliki, `.zip`, `.gz`, UTF-8/UTF-16), pełny i pojedynczy `dumpsys`, bugreport (`.zip`/`.txt`), dmesg, tombstone'y, ślady ANR.
- Normalizacja czasu (rok, Nowy Rok, skoki zegara, nieustawiony RTC), podział na starty systemu, mapowanie PID → proces.
- Analizy: crashe Java i natywne (z tombstone'ami), ANR ze stanem wątku main i zakleszczeniami, Watchdog, restarty frameworku i urządzenia, pętle restartów, LMK i OOM, jądro (panic, oops, lockup, hung task, pamięć masowa, termika), SELinux z propozycjami polityki, dumpsys (pamięć, wycieki, CPU, I/O wait, zacinanie UI, termika, crashe Bluetooth).
- Silnik reguł YAML (5 typów) i 33 wbudowane reguły domenowe: Bluetooth, audio, Android Automotive (zasilanie, VHAL, CarService, EVS), Wi-Fi, termika, binder, wydajność UI, StrictMode, pakiety, wejście. Własne reguły przez `--rules` / `ALA_RULES`.
- Parsery dumpsys usług domenowych: `thermalservice`, `bluetooth_manager`, `car_service`, `audio`.
- Korelacja problemów i wspólna oś czasu z torami domen; health score 0–100.

### Interfejs i tryb na żywo
- Interfejs w przeglądarce: przegląd, problemy, oś czasu, przeglądarka logów (miliony linii, język zapytań), eksplorator dumpsys i sekcji bugreportu, porównanie dwóch sesji.
- Tryb na żywo przez adb (USB i Wi-Fi), tylko do odczytu, z okresowymi zrzutami dumpsys; `ala live` i sesje w UI.
- `start.bat` (instalacja i uruchomienie jednym kliknięciem) i `ala.bat` na Windows.

### CI i współpraca
- Raporty HTML, JSON, Markdown i JUnit XML; `--fail-on`, `ala compare … --fail-on-new`.
- Znane problemy (`--baseline`, `--write-baseline`, *Mark as known* w UI): pozostają w raporcie, ale nie psują CI.
- Anonimizacja (`ala anonymize`, `--anonymize`) ze spójnymi pseudonimami.
- Tekst zgłoszenia do Jiry / Markdown dla każdego problemu.
- Biblioteka Robot Framework `ala.robot.AndroidLogAnalyzer` (pliki i analiza na żywo w trakcie testów).

### Sprawdzone na emulatorze Android Automotive 14
- Poprawiono: fałszywe restarty przy `logcat -b all`, fałszywe `init.service_crash` z normalnych zakończeń usług (nowa reguła `init.command_failed` dla nieudanych poleceń jednorazowych), brzmienia AAOS 14 w `car_service` i zmianie stanu Bluetooth, fałszywy błąd HAL audio przy braku modułu `a2dp`/`usb`.

### Wydajność
- ~150 tys. linii/s; logcat 270 MB (3 mln linii) w ok. 20 s i 0,9 GB pamięci, bugreport tej wielkości 1,7 GB; strona przeglądarki logów na 3 mln wierszy w 16–80 ms. Benchmark: `backend/scripts/bench.py`.

### Znane ograniczenia
- Reguły domenowe i parsery `car_service`/`audio` nie były jeszcze sprawdzone na logach z produkcyjnego IVI (tylko emulator i dane syntetyczne).
- Bugreport jest czytany w całości do pamięci.
- Brak paczki `.exe` i podsumowania AI (faza 7); anonimizacja nie rozpoznaje imion, nazw urządzeń ani kont.

[0.1.0]: https://github.com/slezinskin-hue/android-log-analyzer/releases/tag/v0.1.0
