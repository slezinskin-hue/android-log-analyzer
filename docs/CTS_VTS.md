# Testy Google (CTS, VTS i spółka) – deep dive i projekt modułu „Test Lab”

Status: fazy **T1 i T2 zrobione**: import, podgląd i porównanie wyników, logi błędów przez analizator, zakładka *Learn*, a także pobieranie i uruchamianie CTS/CATBox na emulatorze przez WSL ([§4.7](#47-przygotowanie-hosta-zrobione-w-t2), [USER_GUIDE.md](USER_GUIDE.md#testlab)). Faza **T3 zrobiona** ([§4.8](#48-faza-t3-lekcje-retry-hal-e)): lekcje z postępem, ponawianie nieudanych testów z wykrywaniem testów niestabilnych, przegląd HAL-i dla VTS. CTS Verifier i VTS nie są uruchamiane: wymagają odpowiednio człowieka przy urządzeniu i buildu AOSP. Fakty sprawdzone na stronach source.android.com 2026-12-13 (źródła na końcu). Rozmiary paczek zmierzone zapytaniem HEAD do `dl.google.com`.

## 1. Co to jest

Google wymaga, żeby każde urządzenie z Androidem, które ma się nazywać „Android” i mieć usługi Google, przeszło zestaw testów zgodności. Dla IVI to te same testy co dla telefonu, plus część samochodowa.

| Zestaw | Co sprawdza | Kto pisze testy / dla kogo | Skąd wziąć |
|---|---|---|---|
| **CTS** (Compatibility Test Suite) | Czy **publiczne API Androida** zachowuje się tak, jak opisuje CDD (Compatibility Definition Document): aplikacje, uprawnienia, media, sieć, bezpieczeństwo, API samochodowe (`android.car`) … Ok. 1000+ modułów, setki tysięcy testów. | Google, publiczne (AOSP) | gotowe paczki: `dl.google.com/dl/android/cts/` |
| **CTS Verifier** | To, czego nie da się zautomatyzować: kamera, czujniki, audio, Bluetooth z drugim urządzeniem. Aplikacja na urządzeniu, człowiek klika i ocenia. | Google, publiczne | paczka obok CTS (71 MB) |
| **VTS** (Vendor Test Suite) | **Warstwa producenta**: HAL-e (np. audio, Vehicle HAL, Bluetooth HAL), jądro (kselftest, LTP), interfejs vendor ↔ framework (Treble). Testy C++ (GTest) uruchamiane na urządzeniu. | Google, publiczne | **brak gotowej paczki**, budowa z AOSP (`make vts`) |
| **GTS** (GMS Test Suite) | Usługi Google (Play, Maps …), na IVI: Google Automotive Services | Google, **tylko dla partnerów z umową** | niedostępne publicznie |
| **CATBox** (Complete Automotive Tests in a Box) | Testy funkcjonalne i wydajnościowe **samochodowe** (UI przez UI Automator: ustawienia, media, telefon, launcher …). Nie są testami zgodności. | Google, publiczne | gotowe paczki: Android 14 x86-64 (670 MB) |
| **STS** (Security Test Suite) | Łatki bezpieczeństwa | partnerzy | dla partnerów |

Wszystkie te zestawy działają na tym samym silniku:

- **Trade Federation (Tradefed)** – program w Javie na **komputerze (hoście)**. Steruje urządzeniem przez adb: sprawdza warunki wstępne, instaluje APK z testami, uruchamia je (instrumentacja, binarki GTest, testy hosta), zbiera wyniki, logcat i bugreporty przy błędach. Dla każdego zestawu jest osobny „launcher”: `cts-tradefed`, `vts-tradefed`, `catbox-tradefed`.
- **OmniLab Android Test Station (ATS)** – interfejs WWW od Google nad Tradefedem (Docker na Linuksie, `mtt start`, `localhost:8000`). Pobiera zestawy, pokazuje urządzenia i wyniki.

### Jak przebiega pojedynczy test CTS

```text
komputer (Linux)                                 urządzenie / emulator
────────────────                                 ─────────────────────
cts-tradefed run cts -m CtsGestureTestCases -s emulator-5560
  1. warunki wstępne (preconditions) ─────────►  sprawdza ekran, język, sieć, kopiuje media
  2. zbiera informacje o urządzeniu   ─────────►  DeviceInfo.apk (build, funkcje, ekran)
  3. instaluje moduł                  ─────────►  adb install CtsGestureTestCases.apk
  4. uruchamia testy                  ─────────►  am instrument … (JUnit na urządzeniu)
     ◄──── wynik każdego testu (pass/fail + stack trace) ─────
  5. przy błędzie: logcat, (opcjonalnie) bugreport, zrzut ekranu
  6. odinstalowuje moduł
  7. zapis: android-cts/results/<data>.zip  → test_result.xml, test_result.html
           android-cts/logs/<data>/         → logcaty, host_log
```

Wynik każdego testu to `pass`, `fail`, `timed out` albo `not executed`. „Ignored” i „Assumption failure” liczą się jako pass, czyli test nie dotyczy tego urządzenia. Moduł z `done="false"` nie dobiegł końca.

### CTS a VTS w jednym zdaniu

**CTS** testuje urządzenie „od strony aplikacji” (czy API działa). **VTS** testuje „od strony producenta” (czy HAL-e i jądro spełniają kontrakt, na którym stoi framework). Na IVI błąd w Vehicle HAL pokaże się w VTS jako błąd HAL-a, a w CTS jako dziwne zachowanie `CarPropertyManager`.

## 2. Ograniczenia, które decydują o projekcie

| Fakt | Skutek dla nas |
|---|---|
| Host CTS: „64-bit Linux, glibc 2.17+”. Windows i macOS nie są wspierane. | Na Windows 11 potrzebny **WSL2 z Ubuntu**. Teraz WSL **nie jest zainstalowany** (`wsl --install`, wymaga administratora i restartu). |
| CTS 14 dla x86 (`android-cts-14_r14-linux_x86-x86.zip`) ma **10,9 GB** (po rozpakowaniu więcej). Folder `android-cts` nie może zmienić nazwy. | Pobieranie raz, z postępem i wznawianiem, do `D:` (na C: i D: jest miejsca dość). |
| Zalecane: 32 GB RAM, 256 GB dysku. Ten komputer: 15,6 GB RAM. | **Pełny** CTS nie wchodzi w grę (na jednym emulatorze trwałby dziesiątki godzin). Uruchamiamy **pojedyncze moduły** (minuty), co do nauki wystarcza. |
| JDK 11 dla CTS Androida 11+; adb i aapt2 z platform-tools/build-tools; FFmpeg 5.1.3+ do części modułów media | Instalowane w Ubuntu w WSL. |
| Urządzenie do oficjalnego przebiegu: build `user`, reset fabryczny, bez blokady ekranu, Wi-Fi z IPv6, język en-US, „Stay awake” … | Emulator AAOS jest `userdebug`. Do nauki to dobre, ale część testów może padać z tego powodu. Wynik **nie jest** wynikiem certyfikacyjnym. |
| **VTS nie ma gotowej paczki**; budowa z AOSP (`lunch` + `make vts`) to setki GB i wiele godzin. VTS wymaga `adb root` (userdebug). | VTS na razie tylko **do nauki i do czytania wyników**, bez uruchamiania. Uruchamianie dopiero, gdy będzie maszyna z buildem AOSP (np. w firmie). |
| CATBox 14 x86-64 jest gotowy (670 MB), uruchamiany tak samo jak CTS (`catbox-tradefed`). | Najtańszy start do **testów samochodowych** na emulatorze. |
| Tradefed **zmienia urządzenie**: instaluje APK, zmienia ustawienia, kopiuje pliki, czasem restartuje. | To **łamie zasadę „tylko odczyt”**. Wolno uruchamiać testy tylko na **własnym emulatorze**, nigdy na współdzielonym stanowisku IVI (patrz §4.4). |

## 3. Rozważone warianty

| Wariant | Plusy | Minusy | Ocena |
|---|---|---|---|
| **A. OmniLab ATS** (gotowy interfejs Google w Dockerze) | oficjalny, pełny interfejs | Linux + Docker (w WSL2 da się, ale ciężko), kolejny duży system, mało widać „pod maską”, brak powiązania z analizą logów | dobre do pracy w zespole, słabe do nauki |
| **B. Ręcznie: `cts-tradefed` w konsoli WSL** | najlepiej widać, jak to działa | wszystko ręcznie, wyniki jako XML/HTML bez kontekstu | dobre jako pierwsze ćwiczenie |
| **C. „Test Lab” w ALA**: aplikacja pobiera zestaw, uruchamia Tradefed w WSL na wybranym emulatorze, pokazuje przebieg na żywo i wyniki, a logi z nieudanych testów przepuszcza przez nasz analizator | jedno miejsce; tłumaczy każdy krok; nieudany test od razu ma kontekst: crash, ANR, błąd HAL-a z logcatu; porównywanie przebiegów | do zbudowania (ok. 3 PR-y); nadal potrzebny WSL | **rekomendacja** |
| **D. Tylko import wyników** (`results/*.zip` z czyjegoś przebiegu) | działa od razu na Windows, bez WSL; przydatne w firmie, gdzie CTS/VTS puszcza zespół integracji | nie uruchamia testów | **pierwszy krok wariantu C** |
| **E. Budowa VTS z AOSP** | prawdziwy VTS | setki GB, wiele godzin, zalecane 64 GB RAM | nie na tym komputerze |

**Rekomendacja: C, budowane od D.** Najpierw import i czytanie wyników, co działa bez WSL i od razu przyda się z wynikami z firmy. Potem uruchamianie CTS i CATBox na emulatorze przez WSL. Do tego w aplikacji tryb nauki z gotowymi, krótkimi ćwiczeniami. VTS: import wyników plus materiał do nauki, uruchamianie dopiero z buildem AOSP.

## 4. Projekt „Test Lab” w aplikacji

### 4.1 Elementy

```text
backend/ala/testlab/
  catalog.py    zestawy: CTS 14/15/16 x86, CTS Verifier, CATBox 14 x86-64 (URL, rozmiar, launcher)
  download.py   pobieranie z postępem i wznawianiem (HTTP Range) do ALA_HOME/suites/,
                rozpakowanie z zachowaniem nazwy folderu
  wsl.py        wykrycie WSL/Ubuntu, JDK, adb; polecenia „przygotuj środowisko” (z potwierdzeniem)
  runner.py     uruchomienie <suite>-tradefed w WSL (run commandAndExit …), strumień wyjścia,
                przerwanie, kolejka (jeden przebieg naraz, wymóg Tradefeda)
  results.py    parser test_result.xml (moduły, testy, błędy, stack trace, build urządzenia)
                + powiązanie z logami Tradefeda (logcat przy błędzie)
  guard.py      kto może być celem: tylko emulatory (serial emulator-*) albo urządzenia
                jawnie oznaczone jako „moje”, nigdy domyślnie
  lessons.yaml  ćwiczenia: moduł, ile trwa, czego uczy, na co patrzeć w wyniku
```

API: `/api/testlab/suites` (lista, stan pobrania), `/api/testlab/runs` (start, stan, strumień wyjścia jak w trybie na żywo), `/api/testlab/runs/{id}/results`, `/api/testlab/import` (zip lub `test_result.xml`). CLI: `ala testlab suites|download|run|import|results`.

### 4.2 Połączenie WSL ↔ emulator

Emulator działa na Windows, a Tradefed w Ubuntu w WSL2. Najprostsze połączenie:

1. WSL2 w trybie **mirrored networking** (`.wslconfig`: `networkingMode=mirrored`, Windows 11 22H2+). Wtedy `localhost` w WSL to `localhost` w Windows.
2. W WSL `export ADB_SERVER_SOCKET=tcp:127.0.0.1:5037`: adb i Tradefed w Linuksie używają **serwera adb z Windows**. Emulator widać jako `emulator-5560`, tak samo jak w ALA. Wersje adb po obu stronach muszą się zgadzać (te same platform-tools).

Do sprawdzenia przy wdrożeniu: czy Tradefed respektuje `ADB_SERVER_SOCKET` we wszystkich krokach. Jeśli nie, zapasowo `adb connect 127.0.0.1:5561` (port adb emulatora = port konsoli + 1).

### 4.3 Interfejs

- **Zakładka Test Lab**: kafelki zestawów (pobrany / do pobrania, rozmiar), stan środowiska (WSL, JDK, adb) z przyciskiem „Przygotuj” i opisem każdego kroku.
- **Nowy przebieg**: urządzenie (tylko dozwolone, patrz §4.4), zestaw, moduł albo ćwiczenie z listy, opcje (`--logcat-on-failure`, `--bugreport-on-failure`, retry). Podgląd polecenia, które zostanie wykonane, żeby było jasne, co robi aplikacja.
- **Przebieg na żywo**: wyjście Tradefeda z podświetlonymi etapami (preconditions → install → run → collect), licznik pass/fail.
- **Wyniki**: drzewo moduł → klasa → test; filtr „tylko błędy”; dla błędu komunikat, stack trace i **logcat z chwili błędu przepuszczony przez analizator ALA** (crash, ANR, SELinux, błąd HAL-a z tej samej minuty); porównanie dwóch przebiegów (nowe błędy / naprawione), na tej samej zasadzie co `ala compare`.
- **Import**: przeciągnij `results/*.zip` z CTS, VTS albo CATBox z dowolnego źródła, np. wyniki z firmowego przebiegu certyfikacyjnego.

### 4.4 Bezpieczeństwo

Obecne ALA tylko czyta (`ensure_read_only`). Test Lab z definicji **zmienia urządzenie**, więc:

- Jest oddzielnym modułem z własną ścieżką uruchamiania. Nie omija `ensure_read_only` w trybie na żywo ani w `collect`.
- Domyślnie cel to tylko `emulator-*`. Fizyczne urządzenie wymaga jawnego dopisania do listy „moje urządzenia” w ustawieniach i potwierdzenia przy każdym przebiegu z tekstem: „Tradefed zainstaluje aplikacje i zmieni ustawienia na <serial>”.
- Urządzenia ze stanowiska (Wi-Fi adb, lista z `collect`/`live`) nigdy nie pojawiają się w wyborze celu.
- Paczki pobierane wyłącznie z `dl.google.com` (lista w `catalog.py`, bez dowolnych URL-i), rozpakowanie bez ścieżek wychodzących poza folder (zip-slip).

### 4.5 Ćwiczenia (tryb nauki)

Proponowane kolejne kroki. Nazwy modułów do potwierdzenia przez `list modules` na pobranej paczce:

1. **Pierwszy moduł** – mały moduł bez zależności (np. `CtsGestureTestCases`): cały cykl Tradefeda w kilka minut; patrzymy na `test_result.xml` i logi.
2. **Jeden test** – `run cts -m <moduł> -t <Klasa>#<metoda>`: filtrowanie, czas.
3. **API samochodowe** – moduły `CtsCar*` (np. `CtsCarTestCases`): czym AAOS różni się od telefonu.
4. **Błąd z kontekstem** – na emulatorze celowo psujemy coś, czego używa test (np. wyłączamy usługę), i patrzymy, jak test pada i co pokazuje logcat w ALA. To łączy testy z analizą logów.
5. **Retry i porównanie** – `run retry --retry <sesja>`; porównanie dwóch przebiegów.
6. **CATBox** – samochodowy plan funkcjonalny na emulatorze (`catbox-tradefed list plans`).
7. **VTS na sucho** – czytanie przykładowego wyniku VTS i lista HAL-i emulatora (`adb shell lshal`, tylko odczyt): co VTS by testował.

### 4.6 Fazy

| Faza | Zakres | Wymaga WSL | Efekt |
|---|---|---|---|
| **T1** | parser `test_result.xml`, import zip, widok wyników, logcat z błędu przez analizator, porównanie przebiegów, ten dokument w UI jako „Learn” | nie | czytanie wyników CTS, VTS i CATBox z dowolnego źródła |
| **T2** | katalog + pobieranie (CTS 14 x86, CATBox 14), sprawdzenie i przygotowanie WSL, uruchamianie modułów na emulatorze, przebieg na żywo, strażnik celu | tak | uruchamianie CTS i CATBox z aplikacji |
| **T3** | ćwiczenia (lessons), retry, porównanie, ewentualnie CTS Verifier i VTS (jeśli pojawi się build AOSP) | tak | tryb nauki |

### 4.7 Przygotowanie hosta (zrobione w T2)

Sprawdzone na Windows 11 Home z WSL 3.0, Ubuntu 26.04 LTS i emulatorem `ala_aaos` (AAOS 14).

1. **WSL z Ubuntu** (raz, Ty): `wsl --install` w PowerShellu jako administrator, restart, potem `wsl --install -d Ubuntu`. Przy pierwszym starcie zakładasz konto Linuksa.
2. **Sieć lustrzana**: plik `%USERPROFILE%\.wslconfig`:

   ```ini
   [wsl2]
   networkingMode=mirrored
   ```

   Potem `wsl --shutdown`. `localhost` w Ubuntu to wtedy `localhost` w Windows.
3. **Narzędzia w Ubuntu** (jako root, bez hasła): `wsl -d Ubuntu -u root -- bash backend/scripts/testlab_wsl_setup.sh` z katalogu repozytorium. Instaluje JDK 11, `unzip`, `wget`, `python3`, platform-tools i build-tools 34 (adb, aapt2) do `/opt/android` oraz `/etc/profile.d/android-testlab.sh` z `PATH` i `ADB_SERVER_SOCKET=tcp:127.0.0.1:5037`. Dzięki temu adb w Ubuntu używa **serwera adb z Windows** i widzi te same urządzenia (`emulator-5560` …). Sprawdzone: obie strony mają adb 37.0.3 (protokół 41), więc klient nie restartuje serwera.
4. **Zestaw**: `ala testlab download cts-14` albo przycisk *Download* w Test Lab. Paczka trafia do `~/testlab/suites/cts-14/` w systemie plików Linuksa, bo Tradefed na `/mnt/d` działa bardzo wolno. CTS 14 r14: zip 11,4 GB, po rozpakowaniu 13 GB, 1535 folderów w `testcases`. Paczka ma własne JDK (`android-cts/jdk`).
5. **Stan**: `ala testlab host` albo panel *Run tests on an emulator*. Pokazuje Javę, adb, `ADB_SERVER_SOCKET`, urządzenia, emulatory dozwolone jako cel i zainstalowane zestawy.

Uruchomienie: `ala testlab run -m CtsGestureTestCases -s emulator-5560` albo formularz *New run* w UI. Aplikacja wykonuje w Ubuntu `cd ~/testlab/suites/cts-14 && ./android-cts/tools/cts-tradefed run commandAndExit cts -m <moduł> [-t <Klasa>#<metoda>] -s <serial> --logcat-on-failure [--bugreport-on-failure]` (polecenie widać przed startem). Wyjście czyta na żywo i na koniec importuje najnowszy `results/*.zip` z folderem `logs/<ten sam czas>`. Od CTS 14 r14 konsola to OmniLab ATS console (`AtsConsole`): polecenie `run commandAndExit` zamienia na `run …` + `exit`. Ta wersja **nie wpisuje** odnośników `<Logcat>` do `test_result.xml`, choć logcat z błędu zapisuje w `logs/<czas>/…/<Klasa>#<metoda>-<serial>-logcat-on-failure_<n>.txt`. Import dopasowuje więc takie pliki do błędu po nazwie testu.

Wyniki na `ala_aaos` (CTS 14 r14):

| Moduł | Testy | Zaliczone | Nieudane | Nie dotyczy | Czas |
|---|---|---|---|---|---|
| `CtsGestureTestCases` (+ `[instant]`) | 58 | 58 | 0 | 0 | 45 s |
| `CtsCarTestCases` | 630 | 560 | 2 | 67 | 26 min |

Dwa błędy `CtsCarTestCases` to `CarTelemetryManagerTest#testEndToEndScriptExecution_*`, które przekroczyły limit czasu 5 min. W ich logcatach analizator pokazał m.in. crash `com.android.car.rotary` (`IllegalArgumentException`). 67 testów „nie dotyczy” to funkcje, których emulator nie ma (np. pasażer, część właściwości pojazdu).

Szczegóły techniczne:

- **WSL bez drugiej powłoki.** Polecenia idą przez `wsl.exe -d Ubuntu --exec bash -lc '<skrypt>'`. Zwykłe `wsl -- …` przepuszcza argumenty przez drugą powłokę i gubi cudzysłowy.
- **Pliki z WSL.** Aplikacja czyta je przez `\\?\UNC\wsl.localhost\Ubuntu\…`. Prefiks `\\?\` znosi limit 260 znaków ścieżki, a ścieżki logów Tradefeda są długie.
- **Strażnik celu** (`lab.allowed_target`): domyślnie tylko `emulator-NNNN`. Inne urządzenie trzeba jawnie wpisać do zmiennej `ALA_TESTLAB_DEVICES` (lista po przecinku). Urządzeń ze współdzielonego stanowiska nie wolno tam dopisywać. Nazwy modułów i testów są sprawdzane wzorcem (litery, cyfry, `. _ $ # [ ] : -`) i cytowane w skrypcie.
- **Jedno zadanie naraz** (pobieranie albo przebieg). Tradefed i tak nie uruchomi dwóch przebiegów tego samego zestawu na jednym hoście.

### 4.8 Faza T3: lekcje, retry, HAL-e

- **Lekcje** (`ala.testlab.lessons`, sekcja *Lessons* w UI, `ala testlab lessons`). Siedem kroków od pierwszego modułu do VTS: pierwszy moduł, jeden test, API samochodowe, czytanie błędu, retry i testy niestabilne, porównanie przebiegów, co testowałby VTS. Każda lekcja ma cel, kroki i listę „na co patrzeć”. Lekcja zalicza się sama, gdy potwierdza ją zaimportowany przebieg (np. `-m CtsGestureTestCases` z testami, polecenie z `-t`, przebieg z `retry_of`). Lekcje bez takiego dowodu (porównanie, HAL-e) oznacza się ręcznie, a stan jest w `ALA_HOME/testlab/lessons.json`.
- **Retry** (`ala testlab retry`, przycisk *Retry failed tests*). Zamiast `run retry --retry <sesja>`, które zależy od numerów sesji w lokalnym katalogu wyników Tradefeda, aplikacja uruchamia tylko nieudane testy filtrami `--include-filter "<abi> <moduł> <Klasa>#<metoda>"`. Sprawdzone na CTS 14 r14: uruchamia się dokładnie wskazany test. Wynik ma `retry_of`, a podsumowanie dzieli błędy na *flaky* (tym razem przeszły), *failed again* i *not run*. Na `ala_aaos` retry dwóch błędów `CtsCarTestCases` trwał 10 min 43 s. Oba testy CarTelemetry znowu przekroczyły limit czasu, więc błąd jest powtarzalny, a nie przypadkowy.
- **HAL-e** (`ala testlab hals`, *HALs of the device*). Tylko odczyt: `service list` (HAL-e AIDL) i `lshal --neat` (HIDL; bez roota zwraca ostrzeżenia i kod ≠ 0, ale wypisuje listę, więc wynik jest brany mimo kodu). Na `ala_aaos` jest 45 HAL-i AIDL i 15 HIDL, z czego 9 samochodowych: `automotive.vehicle` (VHAL), `audiocontrol`, `evs`, `ivn`, `remoteaccess`, `can` …. Nazwa modułu VTS wynika z konwencji AOSP (`android.hardware.automotive.vehicle` → `VtsHalAutomotiveVehicle_TargetTest`) i nie jest sprawdzana w żadnym zestawie.
- **Czego nie ma:** CTS Verifier wymaga człowieka przy urządzeniu (kamera, czujniki, drugie urządzenie Bluetooth) i nie da się go zautomatyzować z aplikacji. VTS nie ma gotowej paczki, a budowa z AOSP to setki GB.

## 5. Źródła

- CTS – pobieranie: https://source.android.com/docs/compatibility/cts/downloads
- CTS – przygotowanie hosta i urządzenia: https://source.android.com/docs/compatibility/cts/setup
- CTS – uruchamianie: https://source.android.com/docs/compatibility/cts/run
- CTS – konsola i opcje: https://source.android.com/docs/compatibility/cts/command-console-v2
- CTS – interpretacja wyników: https://source.android.com/docs/compatibility/cts/interpret
- VTS: https://source.android.com/docs/core/tests/vts oraz https://source.android.com/docs/core/tests/vts/systems
- Trade Federation: https://source.android.com/docs/core/tests/tradefed
- CATBox: https://source.android.com/docs/automotive/tools/catbox
- OmniLab ATS: https://source.android.com/compatibility/tests/development/android-test-station/ats-user-guide
- Emulator AAOS: https://developer.android.com/training/cars/testing/emulator
