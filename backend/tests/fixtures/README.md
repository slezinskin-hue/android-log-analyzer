# Fixtures

Pliki wejściowe do testów parserów i analizatorów. Pliki są zachowywane bajt w bajt (`.gitattributes`: `-text`), żeby dało się testować CRLF, kody ANSI i kodowania.

## Zasady

- **Tylko dane syntetyczne albo zanonimizowane.** Test `tests/test_fixtures.py` sprawdza, czy nie ma tu adresów e-mail, numerów telefonów, IMEI ani prawdziwych adresów MAC.
- Syntetyczne adresy MAC zaczynają się od `00:11:22`, e-maile kończą się na `@example.com`.
- Nazwa pliku mówi, co zawiera: `<źródło>/<format>_<scenariusz>.txt`, np. `logcat/threadtime_java_crash.txt`.
- Każdy plik `logcat/*.txt` ma oczekiwany wynik w `tests/golden/<nazwa>.json` (test `tests/test_golden.py`). Brakujący plik golden powstaje przy pierwszym uruchomieniu testów; po zamierzonej zmianie analizy odśwież je poleceniem `ALA_UPDATE_GOLDEN=1 pytest tests/test_golden.py` i przejrzyj różnice.

## Zawartość

| Plik | Opis |
|---|---|
| `logcat/threadtime_mixed.txt` | `-v threadtime -b all`: boot, crash Java z przyczyną źródłową, ANR, kill LMK, skipped frames, rozłączenie BT, `avc: denied`, chatty |
| `logcat/threadtime_native_crash.txt` | crash natywny w HAL audio (`Fatal signal` + zrzut `DEBUG` z backtrace) oraz `SIGABRT` bez zrzutu |
| `logcat/threadtime_multiboot.txt` | dwa starty systemu, pętla restartów usługi, kill aplikacji na pierwszym planie, Watchdog, restart frameworku, reset zegara RTC |
| `logcat/long_basic.txt` | format `-v long` z crashem Java |
| `logcat/threadtime_aaos.txt` | head unit AAOS: Bluetooth (stan adaptera, nieudane połączenie profilu, rozłączenia HFP, parowanie, restart stosu), audio (blokada zapisu, underruny, błąd HAL, śmierć audioserver), VHAL, CarService, przełączanie użytkownika, EVS, termika, Wi-Fi, SELinux (z duplikatem tej samej odmowy), binder, instalacja pakietu, zasilanie samochodu (`SHUTDOWN_PREPARE` bez końca, `SUSPEND_ENTER` i restart); adresy MAC zamaskowane `XX:XX:…` |
| `dumpsys/meminfo.txt`, `cpuinfo.txt`, `gfxinfo.txt`, `package.txt`, `activity_processes.txt` | pojedyncze usługi dumpsys (mało wolnego RAM-u, proces zużywający CPU, zacinanie UI, pakiety, lista LRU) |
| `bugreport/bugreport-demo.txt` | tekst bugreportu (Android 12+): logcat main/system/events, dmesg, getprop, dumpsys, ślady ANR z zakleszczeniem; kille LMK przed ANR |
| `bugreport/tombstone_00`, `tombstone_01` | crash natywny aplikacji (ten sam co w logcacie) i crash HAL-a widoczny tylko w tombstone |
| `bugreport/anr_…` | ślady wątków ANR (kopia sekcji z bugreportu, do testu łączenia duplikatów); testy budują z tych plików `bugreport.zip` |
| `dumpsys/thermalservice.txt`, `bluetooth_manager.txt`, `car_service.txt`, `audio.txt` | usługi domenowe w formacie AOSP: status termiczny SEVERE z czujnikami, dwa crashe stosu Bluetooth z *Enable log* (adresy `00:11:22:…`, nazwy `Demo …`), stan zasilania i jazdy AAOS, stos audio focus i wyciszony `STREAM_MUSIC` |
| `dumpsys/full_dumpsys.txt` | pełny `dumpsys` z sekcjami `DUMP OF SERVICE` i liniami czasu trwania |
