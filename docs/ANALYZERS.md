# Analizatory i reguły

Leksykon wszystkich reguł, które może zgłosić kod (`backend/ala/analyzers/`), wbudowanych reguł YAML (`backend/ala/rules/builtin/`) oraz opis korelacji (`backend/ala/correlate/`). Teksty findingów (tytuły, opisy, podpowiedzi) są w aplikacji po angielsku; tutaj streszczone po polsku, z oryginalnymi fragmentami tam, gdzie to pomaga.

Spis treści:

- [Wspólne zasady](#wspólne-zasady)
- [Indeks reguł](#indeks-reguł)
- Reguły: [`crash.java`](#crashjava) · [`crash.native`](#crashnative) · [`anr`](#anr) · [`anr.deadlock`](#anrdeadlock) · [`system.watchdog`, `system.framework_restart`](#systemwatchdog-systemframework_restart) · [`memory.lmk`](#memorylmk) · [`process.restart_loop`](#processrestart_loop) · [`process.service_restart`](#processservice_restart) · [`boot.reboot`, `boot.incomplete`, `clock.jump`](#bootreboot-bootincomplete-clockjump) · [`logging.*`](#loggingdropped-loggingchatty-loggingstorm) · [`dumpsys.*`](#dumpsys) · [`kernel.*`, `init.service_crash`](#kernel-initservice_crash) · [`selinux.*`](#selinux)
- [Wbudowane reguły YAML](#wbudowane-reguły-yaml)
- [Korelacja (`ala.correlate`)](#korelacja-alacorrelate)
- [Oś czasu](#oś-czasu)

---

## Wspólne zasady

**Identyfikator i scalanie.** Każdy finding ma `id = "<rule_id>:<signature>"`. Po `finalize()` wszystkich analizatorów `engine.merge_findings` scala findingi o tym samym `id`: sumuje `count`, bierze wyższą wagę, poszerza zakres czasu i łączy evidence. Sygnatura decyduje więc o tym, co jest „tym samym problemem”.

**Kolejność na liście.** Waga malejąco, potem findingi z czasem przed tymi bez czasu, czas pierwszego wystąpienia rosnąco, tytuł.

**Wagi** (`Severity`): `critical` > `high` > `medium` > `low` > `info`.

**Procesy krytyczne** (`analyzers/common.py`, `is_critical_process`): podnoszą wagę crashy i ANR-ów do `critical`. Lista `CRITICAL_PROCESSES`: `system_server`, `surfaceflinger`, `zygote`, `zygote64`, `init`, `servicemanager`, `hwservicemanager`, `vndservicemanager`, `vold`, `netd`, `logd`, `lmkd`, `audioserver`, `cameraserver`, `mediaserver`, `com.android.systemui`, `com.android.phone`, `com.android.car`, `com.android.bluetooth`, a także każda nazwa zaczynająca się od `android.hardware.` albo `vendor.` (porównywana jest ostatnia część ścieżki, np. `/vendor/bin/hw/android.hardware.audio.service` → `android.hardware.audio.service`). Wyjątek: `init` jest krytyczny tylko jako PID 1 – procesy potomne init noszą tę nazwę, zanim wykonają `exec`, a ich crash to zwykła awaria usługi.

**Normalizacja liczb** (`normalize_numbers`): liczby dziesiętne i szesnastkowe w tekście są zamieniane na `N`, żeby podobne komunikaty (różne PID-y, adresy) miały tę samą sygnaturę.

**Evidence.** Zakresy linii (`evidence()` łączy sąsiednie linie w zakresy); pomocnik `evidence()` i większość reguł ogranicza listę do 20 zakresów (`MAX_EVIDENCE_RANGES`; wyjątkiem jest `boot.reboot`, który dodaje po dwa zakresy na każdy restart). Raport JSON/HTML dołącza do 40 linii dowodu na finding.

**Powtarzalność.** `finalize()` nie zmienia stanu analizatora (tryb na żywo wywołuje je wielokrotnie). Wyjątek: `crash.native` uzupełnia `DeviceInfo.build_fingerprint` z tombstone'a, gdy nie był znany.

## Indeks reguł

| `rule_id` | Kategoria | Waga | Analizator (plik) | Wejście |
|---|---|---|---|---|
| `crash.java` | `crash` | `high` / `critical` | `JavaCrashAnalyzer` (`java_crash.py`) | logcat `AndroidRuntime`, raporty Java crash reporterów |
| `crash.native` | `native_crash` | `high` / `critical` | `NativeCrashAnalyzer` (`native_crash.py`) | logcat `libc`, `crash_dump32/64`, `DEBUG`; tombstone'y |
| `anr` | `anr` | `high` / `critical` | `AnrAnalyzer` (`anr.py`) | logcat `ActivityManager`, `am_anr`; ślady ANR |
| `anr.deadlock` | `anr` | `high` | `AnrAnalyzer` (`anr.py`) | ślady ANR |
| `system.watchdog` | `system` | `critical` | `SystemServerAnalyzer` (`system.py`) | logcat `Watchdog` |
| `system.framework_restart` | `system` | `critical` | `SystemServerAnalyzer` (`system.py`) | logcat `Zygote`, `zygote`, `zygote64` |
| `memory.lmk` | `memory` | `low` … `critical` | `LmkAnalyzer` (`memory.py`) | logcat `lmkd`, `lowmemorykiller` |
| `process.restart_loop` | `process` | `high` / `critical` | `ProcessAnalyzer` (`process.py`) | logcat `ActivityManager` (+ `lmkd`, `lowmemorykiller` do wykluczeń) |
| `process.service_restart` | `process` | `medium` | `ProcessAnalyzer` (`process.py`) | logcat `ActivityManager` |
| `boot.reboot` | `boot` | `high` | `BootAnalyzer` (`boot.py`) | segmentacja bootów z normalizera |
| `boot.soft_restart` | `boot` | `high` | `BootAnalyzer` (`boot.py`) | segmentacja bootów (restart Androida bez restartu jądra) |
| `boot.previous` | `boot` | `info` | `BootAnalyzer` (`boot.py`) | `LAST LOGCAT` w bugreporcie |
| `boot.incomplete` | `boot` | `medium` | `BootAnalyzer` (`boot.py`) | segmentacja bootów |
| `clock.jump` | `system` | `info` | `BootAnalyzer` (`boot.py`) | skoki zegara z normalizera |
| `logging.dropped` | `logging` | `medium` | `LoggingAnalyzer` (`logd.py`) | logcat `chatty` |
| `logging.chatty` | `logging` | `info` | `LoggingAnalyzer` (`logd.py`) | logcat `chatty` |
| `logging.storm` | `logging` | `low` | `LoggingAnalyzer` (`logd.py`) | tabela `log` (linie na minutę) |
| `dumpsys.meminfo.low_free_ram` | `memory` | `medium` | `DumpsysAnalyzer` (`dumpsys.py`) | sparsowane `meminfo` |
| `dumpsys.meminfo.growth` | `memory` | `medium` | `DumpsysAnalyzer` (`dumpsys.py`) | ≥ 3 zrzuty `meminfo` |
| `dumpsys.cpuinfo.high_cpu` | `performance` | `medium` | `DumpsysAnalyzer` (`dumpsys.py`) | sparsowane `cpuinfo` |
| `dumpsys.cpuinfo.iowait` | `performance` | `low` | `DumpsysAnalyzer` (`dumpsys.py`) | sparsowane `cpuinfo` |
| `dumpsys.gfxinfo.jank` | `performance` | `low` / `medium` | `DumpsysAnalyzer` (`dumpsys.py`) | sparsowane `gfxinfo` |
| `dumpsys.thermal.status` | `thermal` | `medium` … `critical` | `DumpsysAnalyzer` (`dumpsys.py`) | sparsowane `thermalservice` |
| `dumpsys.bluetooth.crashed` | `bluetooth` | `high` | `DumpsysAnalyzer` (`dumpsys.py`) | sparsowane `bluetooth_manager` |
| `kernel.panic` | `system` | `critical` | `KernelAnalyzer` (`kernel.py`) | dmesg/kmsg (tag `kernel`), logcat `init` |
| `kernel.oops` | `system` | `critical` | `KernelAnalyzer` | jw. |
| `kernel.lockup` | `system` | `high` | `KernelAnalyzer` | jw. |
| `kernel.hung_task` | `system` | `high` | `KernelAnalyzer` | jw. |
| `kernel.oom_kill` | `memory` | `high` | `KernelAnalyzer` | jw. |
| `kernel.bug` | `system` | `high` | `KernelAnalyzer` | jw. |
| `kernel.warning` | `system` | `low` | `KernelAnalyzer` | jw. |
| `kernel.thermal` | `thermal` | `high` | `KernelAnalyzer` | jw. |
| `kernel.storage` | `system` | `medium` | `KernelAnalyzer` | jw. |
| `init.service_crash` | `process` | `medium` / `high` | `KernelAnalyzer` | logcat `init`, dmesg z prefiksem `init:` |
| `init.command_failed` | `process` | `low` | `KernelAnalyzer` | logcat `init`, dmesg z prefiksem `init:` |
| `selinux.denial` | `selinux` | `medium` / `low` | `SelinuxAnalyzer` (`selinux.py`) | `avc: denied` w logcacie (dowolny tag) i dmesg |
| `selinux.policy_proposal` | `selinux` | `info` | `SelinuxAnalyzer` (`selinux.py`) | jw., gdy są co najmniej 2 różne odmowy |

Do tego dochodzi 33 [wbudowanych reguł YAML](#wbudowane-reguły-yaml) (Bluetooth, audio, Car/VHAL, zasilanie, termika, Wi-Fi, binder, wydajność UI, StrictMode, pakiety, wejście), wykonywanych przez `RuleAnalyzer`. Moduł korelacji nie tworzy własnych reguł; dodaje tylko powiązania i kontekst ([niżej](#korelacja-alacorrelate)).

---

## `crash.java`

**Co wykrywa:** nieobsłużony wyjątek Java/Kotlin, który zabił proces (`AndroidRuntime: FATAL EXCEPTION`).

| | |
|---|---|
| Analizator | `JavaCrashAnalyzer`, `tag_filter = {"AndroidRuntime"}` |
| Początek crasha | treść zaczyna się od `FATAL EXCEPTION` (wcześniejszy otwarty crash tego samego PID-u jest zamykany) |
| Kolejne linie | dołączane, dopóki mają ten sam `group_id` co linia `FATAL EXCEPTION`, zaczynają się od prefiksu stosu (`at `, `\tat `, `Caused by:`, `... `, `Process: `, `Suppressed: `) albo wyglądają jak nagłówek wyjątku (`pakiet.Klasa` z `:` lub na końcu). Inna linia `AndroidRuntime` tego PID-u zamyka crash. |
| Proces | z linii `Process: <nazwa>, PID: <pid>`, w drugiej kolejności z normalizera, w ostateczności `pid <N>` |
| Sekcje wyjątku | pierwsza sekcja = wyjątek główny, `Caused by:` = kolejne; ostatnia sekcja to przyczyna źródłowa (*root cause*). Zawijany komunikat wyjątku jest doklejany do nagłówka. |
| Waga | `critical`, gdy nagłówek zawiera `IN SYSTEM PROCESS`, proces to `system_server` albo proces krytyczny; w przeciwnym razie `high` |
| Sygnatura | `proces|typ wyjątku głównego|typ przyczyny źródłowej|do 3 ramek` (`FRAMES_IN_SIGNATURE = 3`). Ramki: najpierw ramki aplikacji z przyczyny źródłowej, potem z wyjątku głównego, a gdy ich brak – dowolne. Ramka aplikacji = nie zaczyna się od `java.`, `javax.`, `android.`, `androidx.`, `kotlin.`, `kotlinx.`, `libcore.`, `dalvik.`, `sun.`, `com.android.internal.`. Numery klas anonimowych i lambd są normalizowane (`$1` → `$N`). |
| Tytuł | `Crash <proces>: <krótka nazwa przyczyny źródłowej>`, np. `Crash com.example.radio: NullPointerException` |
| Opis | wątek, wyjątek, przyczyna źródłowa, do 6 ramek każdego stosu |
| Podpowiedź | ze słownika `HINTS` dla krótkiej nazwy przyczyny źródłowej, a gdy jej nie ma – wyjątku głównego |
| Oś czasu | tor `crash`, `kind = java_crash` |

Wyjątki z podpowiedzią (`HINTS`): `NullPointerException`, `IllegalStateException`, `IllegalArgumentException`, `OutOfMemoryError`, `SecurityException`, `DeadObjectException`, `DeadSystemException`, `ClassNotFoundException`, `NoClassDefFoundError`, `UnsatisfiedLinkError`, `ActivityNotFoundException`, `RemoteServiceException`, `ForegroundServiceDidNotStartInTimeException`, `FileNotFoundException`, `ConcurrentModificationException`, `IndexOutOfBoundsException`, `ArrayIndexOutOfBoundsException`, `NumberFormatException`, `ClassCastException`, `TransactionTooLargeException`, `BadTokenException`, `NetworkOnMainThreadException`. Przykłady: NPE → „zacznij od pierwszej ramki aplikacji”, `DeadObjectException` → „proces po drugiej stronie wywołania binder nie żyje; sprawdź, czy chwilę wcześniej nie padła usługa lub system_server”, `TransactionTooLargeException` → „za dużo danych w wywołaniu binder (limit ok. 1 MB)”.

Ten sam crash powtórzony kilka razy (np. w pętli restartów) ma tę samą sygnaturę, więc staje się jednym findingiem z `count > 1`. Raporty `java stacktrace:` z crash reporterów są zamieniane na wpisy `AndroidRuntime` ([FORMATS.md §9.2](FORMATS.md#92-warianty-crash-reporterów)) i trafiają do tej samej reguły.

## `crash.native`

**Co wykrywa:** crash natywny (sygnał) procesu lub usługi.

| | |
|---|---|
| Analizator | `NativeCrashAnalyzer`, `tag_filter = {"DEBUG", "libc", "crash_dump32", "crash_dump64"}` |
| Źródła | (1) linia `libc`/`crash_dump*`: `Fatal signal <n> (<SIG>), code …, fault addr … in tid <tid> (<wątek>), pid <pid> (<nazwa>)`; (2) zrzut `DEBUG` w logcacie zaczynający się od `*** *** ***` (parsowany przez `Tombstone.apply_line` do końca pierwszego backtrace'u); (3) pliki tombstone i sekcje `TOMBSTONE` bugreportu (`ctx.tombstones`). |
| Łączenie wystąpień | Jeden crash bywa widoczny w kilku miejscach. Linia `Fatal signal` i tombstone są dołączane do istniejącego crasha o tym samym PID-ie, jeśli różnica czasu ≤ 120 s (`SAME_CRASH_NS`) i (dla linii logu) ten sam boot; brak czasu po którejś stronie też pozwala połączyć. Gdy tombstone ma więcej ramek albo crash nie znał sygnału, szczegóły są brane z tombstone'a (z zachowaniem `Abort message`). |
| Ramka w tytule | pierwsza ramka spoza `libc.so`, `libbase.so`, `liblog.so`; gdy takiej nie ma – pierwsza ramka |
| Waga | `critical` dla procesu krytycznego (z uwzględnieniem PID-u dla `init`), inaczej `high` |
| Sygnatura | `nazwa procesu|sygnał|ramka` (ramka jako `biblioteka (funkcja)`), a bez ramek – pierwsze 120 znaków `Abort message` po normalizacji liczb |
| Tytuł | `Native crash <proces>: <SIG> in <biblioteka> (<funkcja>)`, np. `Native crash com.example.audio: SIGSEGV in libdemoaudio.so (Mixer::mix(float*, int))` |
| Opis | sygnał i kod, adres błędu, wątek, `Abort message`, nazwa pliku tombstone, do 10 ramek |
| Podpowiedź | wg sygnału (`HINTS`): `SIGSEGV`, `SIGABRT`, `SIGBUS`, `SIGILL`, `SIGFPE`, `SIGSYS`, `SIGTRAP`; dla `SIGSEGV` z adresem < `0x1000` – „dereferencja wskaźnika null” (`NULL_DEREF_HINT`) |
| Evidence | linie logu + cały zakres pliku tombstone (łącznie do 20 zakresów) |
| Oś czasu | tor `crash`, `kind = native_crash` (czas z logu, a dla samego tombstone'a z `Timestamp:` / `Crash time:`) |

## `anr`

**Co wykrywa:** aplikacja nie odpowiadała (Application Not Responding).

| | |
|---|---|
| Analizator | `AnrAnalyzer`, `tag_filter = {"ActivityManager", "am_anr"}` |
| Źródła | (1) `ActivityManager: ANR in <proces> (<komponent>)` z kolejnymi liniami tej samej grupy (`PID: …`, `Reason: …`); (2) zdarzenie `am_anr: [user,pid,proces,flags,reason]`; (3) ślady ANR (`ctx.anr_traces`). |
| Deduplikacja | wpisy tego samego procesu w odstępie ≤ 15 s (`DEDUP_WINDOW_NS`) i w tym samym boocie są łączone; szczegóły z `ActivityManager` mają pierwszeństwo przed zdarzeniem |
| Dopasowanie śladów | ślady tego samego procesu (po nazwie albo PID-ie), najbliższe w czasie, w oknie 180 s (`TRACE_WINDOW_NS`); bez czasu – dowolne ślady tego procesu |
| Ślady bez linii ANR | ślady oznaczone `from_anr` (pliki `traces.txt`/`anr_*`, sekcja `VM TRACES AT LAST ANR`, raport `anr` crash reportera), których nie dopasowano do żadnego ANR-u w logu, tworzą osobny finding (rodzaj `thread dump (no ANR line in the log)`). Migawka `VM TRACES JUST NOW` z bugreportu nie tworzy findingu. |
| Rodzaj ANR (`classify`) | `Input dispatching timed out`; `Broadcast <akcja>` (`Broadcast of Intent`); `executing service <usługa>`; `ContentProvider not responding`; `startForeground not called`; inny powód → jego początek do `(` po normalizacji liczb (do 80 znaków); brak powodu → `unknown reason` |
| Waga | `critical` dla procesu krytycznego, inaczej `high` |
| Sygnatura | `proces|rodzaj` |
| Tytuł | `ANR in <proces>: <rodzaj>` |
| Opis | proces i PID, komponent, powód; gdy są ślady: stan wątku main w chwili ANR, do 6 ramek, na jaką blokadę czeka i który wątek ją trzyma |
| Podpowiedź | wg rodzaju: input (ok. 5 s na zdarzenie wejścia), broadcast (`onReceive()` ok. 10 s na pierwszym planie, 60 s w tle), usługa (ok. 20 s / 200 s), provider, `startForeground`. Gdy są ślady, podpowiedź zależy od stanu wątku main: `Blocked` (blokada trzymana przez wskazany wątek), `Native` (często wywołanie binder lub wolne I/O), `Waiting`/`TimedWaiting`/`Sleeping` (czekanie na wątku UI), `Runnable` (ciężka praca na wątku main). |
| Evidence | linie ANR z logu + linia wątku main w śladach |
| Oś czasu | tor `crash`, `kind = anr` |

## `anr.deadlock`

**Co wykrywa:** zakleszczenie – cykl blokad z udziałem wątku main w śladach ANR ([FORMATS.md §10](FORMATS.md#10-ślady-anr-tracestxt-anr_)).

| | |
|---|---|
| Warunek | ślady dopasowane do ANR-u (albo ślady bez linii ANR, `from_anr`) mają niepuste `deadlock` |
| Waga | `high` |
| Sygnatura | `proces|nazwy wątków z cyklu posortowane i złączone '|'` |
| Tytuł | `Deadlock in <proces>: main ↔ TileLoader` |
| Opis | dla każdego wątku z cyklu: na jaką blokadę czeka i w której ramce |
| Podpowiedź | każdy wątek trzyma blokadę potrzebną drugiemu; brać blokady zawsze w tej samej kolejności albo nie trzymać jednej przy braniu drugiej |
| Evidence | linia nagłówka procesu w pliku śladów |
| Korelacja | łączony z `anr` tego samego procesu |

## `system.watchdog`, `system.framework_restart`

| | `system.watchdog` | `system.framework_restart` |
|---|---|---|
| Analizator | `SystemServerAnalyzer`, `tag_filter = {"Watchdog", "Zygote", "zygote", "zygote64"}` | jw. |
| Wzorzec | tag `Watchdog`, `*** WATCHDOG KILLING SYSTEM PROCESS: <powód>` | tag `Zygote`/`zygote`/`zygote64`, `System server process <N> has died` |
| Waga | `critical` | `critical` |
| Sygnatura | powód po normalizacji liczb, do 160 znaków | `system_server` (wszystkie restarty frameworku w logu to jeden finding) |
| Tytuł | `Watchdog killed system_server` | `Framework restart: system_server died` |
| Proces | `system_server` | `system_server` |
| Podpowiedź | system_server był zablokowany ok. 60 s (zakleszczenie albo długa operacja w wątku systemowym); szukać `Blocked in` wcześniej w logu i stosów system_server w traces.txt | system_server zakończył się i cały framework wystartował od nowa; przyczyny szukać tuż przed: crash system_server, Watchdog albo kill |
| Oś czasu | tor `system`, `kind = watchdog` | tor `system`, `kind = framework_restart` |

Każde wystąpienie tworzy osobny finding przed scaleniem; powtórzenia o tej samej sygnaturze scala `merge_findings` (licznik `count`).

## `memory.lmk`

**Co wykrywa:** kille low memory killera (lmkd w przestrzeni użytkownika albo `lowmemorykiller` w jądrze).

| | |
|---|---|
| Analizator | `LmkAnalyzer`, `tag_filter = {"lowmemorykiller", "lmkd"}` |
| Wzorzec | `Kill(ing) '<nazwa>' (<pid>)[, uid <u>][, oom_score_adj\|oom_adj\|adj <adj>][ to free <rss>kB [rss]][, <swap>kB swap][; reason: <powód>]` |
| Pasma `oom_score_adj` (`band_for`) | patrz tabela niżej |
| Grupowanie | kille spoza pasma *cached* grupowane po `(nazwa procesu, pasmo)`; wszystkie kille *cached* razem w jednym findingu |
| Sygnatura | `<nazwa>|<pasmo>` albo `*|cached` |
| Tytuł | `LMK killed <nazwa> (<etykieta pasma>)`, dla cached: `LMK killed cached processes (<N> distinct)` |
| Licznik | liczba killi |
| Opis | do 15 killi: nazwa, PID, adj, zwolnione kB, powód |
| Oś czasu | **każdy** kill (także cached) jako zdarzenie na torze `memory`, `kind = lmk_kill` (bez powiązania z findingiem); używane przez korelację presji pamięci |

| Pasmo | `oom_score_adj` | Etykieta | Waga | Podpowiedź (skrót) |
|---|---|---|---|---|
| `system` | < 0 | `system/persistent process` | `critical` | zabito proces systemowy lub trwały: pamięć krytycznie niska, sprawdź meminfo i wycieki |
| `foreground` | 0 | `foreground app` | `high` | zabito aplikację, której używa użytkownik |
| `visible` | 1–250 | `visible/perceptible process` | `high` | zabito proces widoczny lub odczuwalny (np. audio, nawigacja) |
| `service` | 251–899 albo brak adj | `service or previous app` | `medium` | zabito usługę w tle lub ostatnio używaną aplikację |
| `cached` | ≥ 900 | `cached process` | `low`; `medium` przy ≥ 30 killach (`MANY_CACHED_KILLS`) | kille procesów cache to normalne zarządzanie pamięcią, problem tylko przy wielu w krótkim czasie |

## `process.restart_loop`

**Co wykrywa:** proces, który umiera i jest uruchamiany ponownie wiele razy w krótkim czasie.

| | |
|---|---|
| Analizator | `ProcessAnalyzer`, `tag_filter = {"ActivityManager", "lowmemorykiller", "lmkd"}` |
| Wzorzec | `ActivityManager: Process <nazwa> (pid <pid>) has died[: <stan>]` |
| Wykluczenia | śmierci w stanie zaczynającym się od `cch` (sprzątanie procesów cache) oraz PID-y zabite przez LMK w tym samym boocie (`Kill … '<nazwa>' (<pid>)` z `lmkd`/`lowmemorykiller`) – te raportuje `memory.lmk` |
| Warunek | w najgęstszym oknie 120 s (`LOOP_WINDOW_NS`) jest co najmniej 3 śmierci (`LOOP_DEATHS`) tego samego procesu (liczą się tylko wpisy z czasem) |
| Waga | `critical` dla procesu krytycznego, inaczej `high` |
| Sygnatura | nazwa procesu |
| Tytuł | `Restart loop: <nazwa>` |
| Licznik | liczba wszystkich (niewykluczonych) śmierci tego procesu w logu |
| Opis | `The process died N times within <czas> (M times in the whole log).` |
| Podpowiedź | proces umiera zaraz po starcie, a system go wznawia; zwykle crash podczas inicjalizacji – zobacz crash tego procesu w pobliżu |
| Oś czasu | tor `process`, `kind = restart_loop`, czas początku najgęstszego okna |
| Korelacja | łączony z `crash.java`/`crash.native` procesu, którego nazwa zaczyna się od nazwy z pętli |

## `process.service_restart`

| | |
|---|---|
| Wzorzec | `ActivityManager: Scheduling restart of crashed service <komponent> in <N>ms` |
| Warunek | co najmniej 3 takie linie (`SERVICE_RESTARTS`) dla tego samego komponentu (bez okna czasowego) |
| Waga | `medium` |
| Sygnatura | komponent, np. `com.example.radio/.TunerService` |
| Tytuł | `Service repeatedly restarted after crashing: <komponent>` |
| Proces | część komponentu przed `/` |
| Podpowiedź | usługa ciągle pada i jest wznawiana; zobacz crash jej procesu |
| Korelacja | jak `process.restart_loop` |

## `boot.reboot`, `boot.soft_restart`, `boot.previous`, `boot.incomplete`, `clock.jump`

Analizator `BootAnalyzer` nie czyta wpisów; korzysta z segmentacji bootów i skoków zegara z normalizera ([FORMATS.md §11](FORMATS.md#11-normalizacja)). Dla każdego bootu widocznego w logu (`started_in_log`) emituje zdarzenie `Boot #N` na torze `boot` (`kind = boot_start`).

| | `boot.reboot` | `boot.incomplete` | `clock.jump` |
|---|---|---|---|
| Warunek | więcej niż jeden segment bootu | segment ze startem w logu, bez `boot_progress_enable_screen` i bez `sys.boot_completed=1`, trwający > 180 s (`INCOMPLETE_BOOT_NS`) | co najmniej jeden skok zegara |
| Kategoria / waga | `boot` / `high` | `boot` / `medium` | `system` / `info` |
| Sygnatura | `reboot` (jeden finding na log) | `boot<N>` | `clock` |
| Tytuł | `Device rebooted (<N>×)` | `Boot #<N> did not complete` | `Clock jumps in the log (<N>)` |
| Licznik | liczba restartów | 1 | liczba skoków |
| Opis | dla każdego restartu: czas startu, linia, koniec poprzedniego segmentu; korelacja dopisuje „Before boot #N: …” | czas trwania segmentu bez włączenia ekranu | do 10 skoków (`MAX_LISTED`): linia, czas przed → po, różnica |
| Evidence | 20 linii przed końcem poprzedniego segmentu (`LINES_BEFORE_REBOOT`) + pierwsza linia nowego segmentu | pierwsza linia segmentu | linie skoków (do 20) |
| Podpowiedź | sprawdź ostatnie linie przed restartem: crash system_server, Watchdog, kernel panic, utrata zasilania; dokładny powód (`sys.boot.reason`) jest w bugreporcie | system wystartował, ale ekran nie został włączony i nie ustawiono `sys.boot_completed`; start mógł utknąć | zegar przeskoczył (RTC, sieć, GPS); czasy sprzed skoku mogą być niewiarygodne, porównuj zdarzenia w obrębie segmentu |
| Oś czasu | – | – | każdy skok: tor `boot`, `kind = clock_jump`, etykieta = różnica czasu |

Restarty dzielą się na dwa findingi:

- **`boot.soft_restart`** (`high`, sygnatura `soft_restart`, tytuł `Android restarted without a reboot (soft reboot, <N>×)`): nowy segment zaczyna się od `boot_progress_start` z wartością (czas od startu jądra w ms) większą niż 180 s (`SOFT_RESTART_MS`). Jądro działało dalej, a od nowa wystartował tylko Android (zygote, system_server), np. po crashu system_server albo zabiciu go przez Watchdog. Ekran gaśnie i wszystkie aplikacje startują od nowa. Opis, evidence i korelacja „Before boot #N: …” działają jak w `boot.reboot`.
- **`boot.reboot`**: pozostałe restarty, czyli pełny start z jądrem.

**`boot.previous`** (`info`): bugreport zawiera sekcję `LAST LOGCAT` (`logcat -L`), czyli koniec poprzedniego uruchomienia urządzenia. Przejście z niego do bieżącego bootu jest oczekiwane (np. wyłączenie zapłonu), więc nie jest liczone jako `boot.reboot`. Opis podaje koniec poprzedniego bootu i start bieżącego. Evidence to ostatnia linia poprzedniego bootu i pierwsza bieżącego.

## `logging.dropped`, `logging.chatty`, `logging.storm`

| | `logging.dropped` | `logging.chatty` | `logging.storm` |
|---|---|---|---|
| Wejście | tag `chatty`, treść `expire <N> line(s)` | tag `chatty`, treść `identical <N> line(s)` | `Store.per_minute()` – liczba linii na minutę (tylko wpisy z czasem) |
| Warunek | ≥ 1 linia | ≥ 1 linia | co najmniej 5 minut z wpisami (`STORM_MIN_MINUTES`); minuta z liczbą linii ≥ max(10 × mediana minut (`STORM_FACTOR`), 3000 (`STORM_MIN_LINES`)) |
| Waga | `medium` | `info` | `low` |
| Sygnatura | `expire` | `identical` | `storm` |
| Tytuł | `Log loss: logd dropped <suma> lines` | `logd collapsed <suma> repeated lines (chatty)` | `Log storm (<N> min)` |
| Licznik | liczba linii `expire` | liczba linii `identical` | liczba minut burzy |
| Opis / podpowiedź | bufor logd się przepełnił; log jest niekompletny – brak zdarzenia nie znaczy, że go nie było; zwiększ bufor (`adb logcat -G 16M`) albo ogranicz gadatliwe tagi | identyczne kolejne linie zastąpiono podsumowaniem (bez podpowiedzi) | do 10 minut burzy z 3 najczęstszymi tagami; gadatliwy tag często wskazuje pętlę błędu, a burza może wypchnąć ważne linie z bufora |

`logging.storm` nie ma evidence (wskazuje minuty, nie linie).

## `dumpsys.*`

Analizator `DumpsysAnalyzer` (`backend/ala/analyzers/dumpsys.py`) działa w `finalize` na sekcjach w `session.dumpsys` ze sparsowanym `kind`. Wszystkie wartości pamięci są w kB, opisy pokazują MB.

| `rule_id` | Warunek | Waga | Sygnatura | Tytuł / opis | Evidence |
|---|---|---|---|---|---|
| `dumpsys.meminfo.low_free_ram` | w zrzucie `meminfo` `Free RAM / Total RAM < 10%` (`LOW_FREE_RAM = 0.10`) | `medium` | `low_free_ram` (jeden finding) | `Low free RAM: <pct>% of <total>`; liczba zrzutów poniżej progu, najniższa wartość, status pamięci | linie `Total RAM` (do 20) |
| `dumpsys.meminfo.growth` | ≥ 3 zrzuty `meminfo` (`LEAK_MIN_SNAPSHOTS`); dla procesu (nazwa + PID) obecnego w ≥ 3 zrzutach: wzrost ostatni − pierwszy ≥ 50 MB (`LEAK_MIN_GROWTH_KB`) **i** ≥ 30% wartości początkowej (`LEAK_MIN_GROWTH_RATIO`) **i** co najmniej 75% kolejnych kroków nie maleje (`LEAK_RISING_SHARE`) | `medium` | nazwa procesu + PID | `Memory of <proces> keeps growing (+<MB>)`; metryka (PSS/RSS), wartości, zakres czasu zrzutów; podpowiedź: zrzut sterty (`am dumpheap`, profiler) | pierwsza i ostatnia linia procesu |
| `dumpsys.cpuinfo.high_cpu` | proces z ≥ 80% (`CPU_HOG_PCT`) w którymkolwiek zrzucie **albo** ≥ 50% (`CPU_SUSTAINED_PCT`) w co najmniej 3 zrzutach (`CPU_SUSTAINED_SNAPSHOTS`) | `medium` | nazwa procesu | `High CPU usage: <proces> (up to <pct>%)`; „100% = jeden pełny rdzeń”; podpowiedź: `top -H -p <pid>` | linie procesu (do 20) |
| `dumpsys.cpuinfo.iowait` | `iowait` w linii `TOTAL` ≥ 10% (`IOWAIT_PCT`) | `low` | `iowait` | `High I/O wait (<pct>%)`; wolna lub zajęta pamięć masowa | linie `TOTAL` (do 20) |
| `dumpsys.gfxinfo.jank` | aplikacja z ≥ 300 klatkami (`JANK_MIN_FRAMES`) i ≥ 10% zacinających się klatek (`JANK_LOW_PCT`); brany najgorszy zrzut tej aplikacji | `medium` przy ≥ 20% (`JANK_MEDIUM_PCT`), inaczej `low` | nazwa aplikacji | `UI jank in <app>: <pct>% janky frames`; percentyle p50/p90/p99; podpowiedź: praca na wątku main, linie `Skipped frames`/`Davey`, Perfetto | linia aplikacji |
| `dumpsys.thermal.status` | w zrzucie `thermalservice` status termiczny ≥ `MODERATE` (2); zrzuty ze stanem wymuszonym z powłoki (`IsStatusOverride: true`) są pomijane | `MODERATE` → `medium`, `SEVERE`/`CRITICAL` → `high`, `EMERGENCY`/`SHUTDOWN` → `critical` (`THERMAL_SEVERITY`); bierze najgorszy zrzut | `status` (jeden finding) | `Thermal status <NAZWA> in dumpsys thermalservice`; liczba zrzutów, czas najgorszego, do 6 najgorętszych czujników ze statusem ≥ `MODERATE` | początek najgorszego zrzutu |
| `dumpsys.bluetooth.crashed` | `Bluetooth crashed N times` z N ≥ 1 w zrzucie `bluetooth_manager` (największe N ze wszystkich zrzutów) | `high` | `crashed` | `Bluetooth stack crashed N time(s) (dumpsys bluetooth_manager)`; `count` = N; podpowiedź: crash `com.android.bluetooth`, błędy HCI, *Enable log* | linia z licznikiem crashy |

Zrzuty `car_service` i `audio` są tylko parsowane (zakładka *dumpsys* → *Summary*): stan zasilania, garage mode, stan jazdy, użytkownik, stos audio focus, wyciszone strumienie; bez findingów, dopóki format nie zostanie sprawdzony na zrzutach z prawdziwego IVI.

Uwagi: findingi dumpsys nie mają czasu (`first_ts_ns = None`), więc nie trafiają na oś czasu ani do korelacji czasowych. Wzrost pamięci jest liczony osobno dla każdej pary (nazwa, PID), a sygnatura to `nazwa|PID`, więc dwa procesy o tej samej nazwie dają osobne findingi. Gdy pierwsza wartość to 0 KB, opis pomija procent wzrostu.

## `kernel.*`, `init.service_crash`

Analizator `KernelAnalyzer` (`backend/ala/analyzers/kernel.py`), `tag_filter = {"kernel", "init"}`. Dla linii z dmesg najpierw usuwany jest prefiks `[czas] `. Reguły są sprawdzane w kolejności z tabeli i **pierwsza pasująca wygrywa**. Reguła `init.*` dla wpisów z tagiem `kernel` (dmesg) działa tylko, gdy treść zawiera `init:`. Dla wpisów z tagiem `init` (logcat) sprawdzane są wszystkie reguły.

| # | `rule_id` | Wzorzec | Kategoria | Waga | Tytuł |
|---|---|---|---|---|---|
| 1 | `kernel.panic` | `Kernel panic - not syncing: <powód>` | `system` | `critical` | `Kernel panic: <powód>` |
| 2 | `kernel.oops` | `Unable to handle kernel NULL pointer dereference` / `… paging request` albo `Internal error: Oops…` | `system` | `critical` | `Kernel crash (oops)` |
| 3 | `kernel.lockup` | `[watchdog: ]BUG: soft lockup` / `hard LOCKUP` (opcjonalnie `[proces]`) | `system` | `high` | `Kernel soft lockup` / `Kernel hard LOCKUP` |
| 4 | `kernel.hung_task` | `INFO: task <zadanie>:<pid> blocked for more than <N> seconds` | `system` | `high` | `Hung task: <zadanie> blocked for more than <N> s` |
| 5 | `kernel.oom_kill` | `Out of memory: Kill(ed) process <pid> (<proces>)` | `memory` | `high` | `Kernel OOM killer killed <proces>` |
| 6 | `kernel.bug` | `BUG: <opis>` na początku linii (bez soft/hard lockup) | `system` | `high` | `Kernel BUG: <opis>` |
| 7 | `kernel.warning` | `WARNING: CPU: <n> PID: <n> at <miejsce>` | `system` | `low` | `Kernel warning at <miejsce>` |
| 8 | `kernel.thermal` | (bez rozróżniania wielkości liter) `critical temperature reached` albo `thermal…shutdown` / `thermal…critical` | `thermal` | `high` | `Thermal emergency` |
| 9 | `kernel.storage` | `EXT4-fs error`, `F2FS-fs…error`, `I/O error`, `mmcN: …timeout/error` | `system` | `medium` | `Storage error: <dopasowanie>` |
| 10 | `init.service_crash` | `Service '<usługa>' (pid <n>) crashed` / `killed by signal <n>` / `exited with status <n>` (≠ 0) zwykłej usługi; `exited with status 0` dopiero przy co najmniej 3 wyjściach tej samej usługi (pętla restartów, `RESTART_LOOP_EXITS`) | `process` | `medium`, `high` dla procesów krytycznych (np. `audioserver`, `vendor.*`) | `Native service <usługa> <jak>` |
| 11 | `init.command_failed` | jednorazowe polecenie init (`exec N (<polecenie>)` albo usługa `oneshot`) zakończone kodem ≠ 0; kod 0 jest pomijany | `process` | `low` | `Init command failed: <ścieżka polecenia> (status <n>)` |

Wspólne dla tych reguł:

- **Sygnatura** = tytuł po normalizacji liczb (tytuł przycięty do 120 znaków). Np. `Hung task: kworker/2:1 …` i `Hung task: kworker/3:0 …` to jeden finding `Hung task: kworker/N:N blocked for more than N s`.
- **Licznik** = liczba dopasowanych linii; opis zawiera do 5 pierwszych linii.
- **Podpowiedzi** (skrót): panic – „linie tuż przed panic wskazują sterownik; kmsg poprzedniego bootu (LAST KMSG / pstore)”; oops – „sterownik odwołał się do złej pamięci; call trace wskazuje moduł”; lockup – „CPU utknął w kodzie jądra”; hung task – „często pamięć masowa lub zablokowany sterownik”; OOM – „jądro wyczerpało pamięć, zanim lmkd zdążył”; warning – „WARN_ON, często nieszkodliwe, powtarzające się wskazują błąd sterownika”; thermal – „krytyczna temperatura, możliwe wyłączenie lub mocny throttling”; storage – „błędy flash/systemu plików, możliwe uszkodzenie lub zużycie”; init – „init restartuje usługę; pętla crashy krytycznej usługi może przełączyć urządzenie w recovery; szukaj jej tombstone'a”.
- **Oś czasu**: reguły z wagą ≥ `high` emitują zdarzenie na torze `system` (`kind = rule_id`), ale tylko gdy wpis ma czas. Zwykły `dmesg` nie ma czasu ściennego ([FORMATS.md §8](FORMATS.md#8-dmesg--kmsg)), więc findingi z niego nie trafiają na oś czasu.
- `init.service_crash` i `init.command_failed` działają też na linie `init` z logcata (np. `init: Service 'vendor.x' (pid 900) exited with status 1`). Sygnatura polecenia to jego ścieżka bez numeru `exec N`, który zmienia się między startami. Normalne zakończenie (`exited with status 0`) jednorazowych usług przy starcie nie jest problemem – na emulatorze AAOS 14 to ok. 50 linii na każdy start.

## `selinux.*`

`SelinuxAnalyzer` (`backend/ala/analyzers/selinux.py`) ogląda każdy wpis (szybki test `"avc:" in message`), bo odmowy SELinux trafiają do logcata pod tagami `auditd`, `SELinux`, a także pod tagiem samego procesu (`type=1400 audit(...)`), oraz do dmesg.

- **Wzorzec:** `avc: denied { <uprawnienia> } … scontext=… tcontext=… tclass=…`, opcjonalnie `permissive=0|1`. Linie `avc: granted` są pomijane.
- **Grupowanie i sygnatura:** `<typ źródła>|<typ celu>|<klasa>`, gdzie typ to trzecia część kontekstu (`u:r:untrusted_app:s0:c512` → `untrusted_app`). Uprawnienia z kolejnych odmów są sumowane.
- **Duplikaty:** ta sama odmowa z tym samym numerem seryjnym audytu (`audit(…:91)`) i tymi samymi kontekstami, klasą i uprawnieniami liczy się raz, choć bugreport ma ją w dmesg, pod `auditd` i pod tagiem aplikacji.
- **Waga:** `medium`, gdy choć jedna odmowa była w trybie wymuszającym (`permissive=0` albo brak pola), `low`, gdy wszystkie tylko zalogowane (`permissive=1`).
- **Tytuł:** `SELinux denied {open read} for hal_audio_default on sysfs:file`. Opis podaje tryb i do 5 przykładów pól `comm`, `name`, `path`, `interface`, `service`.
- **Podpowiedź:** reguła w stylu `audit2allow`, np. `allow untrusted_app vendor_file:dir search;`, z ostrzeżeniem, że lepszy bywa węższy typ, makro albo poprawka w kodzie, i że trzeba sprawdzić reguły `neverallow`.
- **`selinux.policy_proposal`** (`info`, sygnatura `all`): gdy jest co najmniej 2 różnych odmów, wszystkie proponowane reguły `allow` w jednej podpowiedzi, posortowane po domenie źródłowej – gotowe do przejrzenia jak wynik `audit2allow`.

## Wbudowane reguły YAML

Pliki `backend/ala/rules/builtin/*.yaml`, format opisany w [RULES.md](RULES.md). Wynik „oś” oznacza zdarzenia na torze osi czasu; reguły tylko z osią (`finding: false`) zapisują stany i nie pojawiają się na liście problemów. Wzorce treści są celowo luźne, bo komunikaty różnią się między wersjami Androida i producentami; regułę, która w Twoim projekcie daje fałszywe alarmy, wyłącz lub nadpisz własnym plikiem (`enabled: false` albo ta sama `id`).

| `rule_id` | Typ | Kategoria | Waga | Wynik | Tagi | Plik |
|---|---|---|---|---|---|---|
| `audio.server_died` | `match` | `audio` | `high` | finding + oś `audio` | `AudioRecord`, `AudioService`, `AudioSystem`, `AudioTrack` | `audio.yaml` |
| `audio.write_blocked` | `match` | `audio` | `medium` | finding | `AudioFlinger` | `audio.yaml` |
| `audio.underrun` | `threshold` (>= 5 / 60 s) | `audio` | `medium` | finding | `AudioFlinger`, `AudioTrack`, `AudioTrackShared` | `audio.yaml` |
| `audio.hal_error` | `match` | `audio` | `high` | finding | `APM_AudioPolicyManager`, `AudioFlinger`, `AudioPolicyManager`, `AudioPolicyService`, `audio_hw*`, `AudioHAL*`, `audiohal*`, `android.hardware.audio*` | `audio.yaml` |
| `bt.adapter_state` | `match` | `bluetooth` | `info` | oś `bluetooth` | `AdapterState`, `BluetoothAdapterState`, `BluetoothManagerService` | `bluetooth.yaml` |
| `bt.stack_restart` | `match` | `bluetooth` | `high` | finding + oś `bluetooth` | `BluetoothManagerService` | `bluetooth.yaml` |
| `bt.hci_error` | `match` | `bluetooth` | `high` | finding | `bluetooth`, `bt_hci*`, `bt_btif*`, `bt_stack*`, `BluetoothHci*`, `android.hardware.bluetooth*` | `bluetooth.yaml` |
| `bt.bond_failed` | `match` | `bluetooth` | `medium` | finding | `BluetoothBondStateMachine`, `BondStateMachine` | `bluetooth.yaml` |
| `bt.profile_connect_failed` | `match` | `bluetooth` | `medium` | finding + oś `bluetooth` | `A2dpSinkStateMachine`, `A2dpStateMachine`, `AvrcpControllerStateMachine`, `HeadsetClientStateMachine`, `HeadsetStateMachine`, `HidHostStateMachine`, `MapClientStateMachine`, `PbapClientStateMachine` | `bluetooth.yaml` |
| `bt.profile_disconnects` | `threshold` (>= 3 / 600 s) | `bluetooth` | `medium` | finding | `A2dpSinkStateMachine`, `A2dpStateMachine`, `AvrcpControllerStateMachine`, `HeadsetClientStateMachine`, `HeadsetStateMachine`, `MapClientStateMachine`, `PbapClientStateMachine` | `bluetooth.yaml` |
| `car.power.state` | `match` | `car` | `info` | oś `power` | `CAR.POWER`, `CarPowerManagementService` | `car.yaml` |
| `car.power.shutdown_stuck` | `sequence` | `car` | `high` | finding + oś `power` | `CAR.POWER`, `CarPowerManagementService` | `car.yaml` |
| `car.power.no_resume` | `sequence` | `car` | `high` | finding + oś `power` | `CAR.POWER`, `CarPowerManagementService` | `car.yaml` |
| `car.service_restart` | `match` | `car` | `high` | finding + oś `car` | `CAR.SERVICE`, `CarServiceHelper`, `CarServiceHelperService`, `ICarImpl` | `car.yaml` |
| `car.vhal.error` | `match` | `car` | `medium` | finding | `CAR.PROPERTY`, `CarPropertyService`, `VehicleHal`, `VehicleStub`, `VehicleHal*`, `android.hardware.automotive.vehicle*`, `DefaultVehicleHal*`, `AidlVehicleHal*`, `HidlVehicleHal*` | `car.yaml` |
| `car.user_switch_failed` | `match` | `car` | `high` | finding + oś `car` | `CAR.USER`, `CarUserManager`, `CarUserService`, `UserHalService` | `car.yaml` |
| `car.evs_error` | `match` | `car` | `high` | finding | `CarEvsService`, `EvsApp`, `EvsEnumerator`, `EvsManager*`, `evsmanager*`, `android.hardware.automotive.evs*` | `car.yaml` |
| `binder.transaction_failed` | `match` | `binder` | `medium` | finding | `Binder`, `IPCThreadState`, `JavaBinder` | `framework.yaml` |
| `perf.skipped_frames` | `match` | `performance` | `low` | finding | `Choreographer` | `framework.yaml` |
| `perf.davey` | `match` | `performance` | `low` | finding | `OpenGLRenderer` | `framework.yaml` |
| `perf.slow_looper` | `match` | `performance` | `low` | finding | `Looper` | `framework.yaml` |
| `strictmode.violation` | `match` | `strict_mode` | `low` | finding | `StrictMode` | `framework.yaml` |
| `package.install_failed` | `match` | `package` | `medium` | finding | `InstallPackageHelper`, `PackageInstaller`, `PackageInstallerSession`, `PackageManager` | `framework.yaml` |
| `input.dropped_events` | `threshold` (>= 10 / 60 s) | `input_display` | `low` | finding | `InputDispatcher` | `framework.yaml` |
| `wifi.disconnects` | `threshold` (>= 3 / 600 s) | `network` | `medium` | finding + oś `network` | `wpa_supplicant` | `network.yaml` |
| `wifi.assoc_reject` | `match` | `network` | `medium` | finding | `wpa_supplicant` | `network.yaml` |
| `wifi.network_disabled` | `match` | `network` | `medium` | finding | `wpa_supplicant` | `network.yaml` |
| `network.dhcp_failed` | `match` | `network` | `medium` | finding | `DhcpClient`, `IpClient`, `DhcpClient*`, `IpClient*` | `network.yaml` |
| `power.sleep` | `match` | `power` | `info` | oś `power` | `PowerManagerService` | `power.yaml` |
| `power.wake` | `match` | `power` | `info` | oś `power` | `PowerManagerService` | `power.yaml` |
| `power.suspend_failed` | `match` | `power` | `medium` | finding + oś `power` | `kernel` | `power.yaml` |
| `thermal.throttling` | `match` | `thermal` | `medium` | finding + oś `thermal` | `ThermalManagerService`, `thermal-engine`, `thermald`, `android.hardware.thermal*`, `thermal-hal*`, `ThermalHAL*`, `thermal_hal*`, `vendor.thermal*` | `power.yaml` |
| `thermal.shutdown` | `match` | `thermal` | `critical` | finding + oś `thermal` | `PowerManagerService`, `ThermalManagerService`, `thermal-engine`, `thermald`, `android.hardware.thermal*`, `thermal-hal*`, `ThermalHAL*`, `thermal_hal*`, `vendor.thermal*` | `power.yaml` |

Najważniejsze zachowania:

- **`car.power.shutdown_stuck`**: po `SHUTDOWN_PREPARE` w ciągu 15 min nie było `SHUTDOWN_ENTER`, `SUSPEND_ENTER`, `HIBERNATION_ENTER`, `SHUTDOWN_CANCELLED`, `WAIT_FOR_VHAL` ani powrotu do `ON` (albo w międzyczasie nastąpił restart).
- **`car.power.no_resume`**: po `SUSPEND_ENTER` log ciągnie się nowym bootem bez `SUSPEND_EXIT` (do 24 h); gdy log po prostu się kończy (urządzenie nadal uśpione), reguła milczy.
- **`car.vhal.error`**: grupuje po identyfikatorze właściwości, jeśli da się go wyciągnąć z linii (`propertyId=0x11600207`, `prop: 289408000`); bez niego grupa `?`.
- **`bt.profile_connect_failed`**, **`bt.profile_disconnects`**: przejścia `CONNECTING->DISCONNECTED` i `CONNECTED->DISCONNECTED` w maszynach stanów profili (A2DP, HFP, AVRCP, PBAP, MAP); osobny finding dla każdej maszyny (tagu).
- **`audio.write_blocked`**: `write blocked for N msecs` z `N ≥ 100`; **`perf.skipped_frames`**: `Skipped N frames` z `N ≥ 30`; **`perf.davey`**: `≥ 700 ms`; **`perf.slow_looper`**: `≥ 500 ms`.
- **`wifi.*`**: zdarzenia `wpa_supplicant` (`CTRL-EVENT-DISCONNECTED`, `CTRL-EVENT-ASSOC-REJECT`, `CTRL-EVENT-SSID-TEMP-DISABLED`); kody przyczyn w podpowiedziach.

---

## Korelacja (`ala.correlate`)

`correlate(session)` (`backend/ala/correlate/__init__.py`) działa po scaleniu findingów. Tylko dodaje identyfikatory do `related` (zawsze w obie strony) i linie kontekstu w opisach; nie zmienia wag i niczego nie usuwa. W UI powiązania są klikalne (*Related*), w HTML wypisane tytułami.

| Reguła | Stała | Warunek | Efekt |
|---|---|---|---|
| Pętla restartów ↔ crash | – | `process.restart_loop` lub `process.service_restart` oraz `crash.java`/`crash.native`, gdzie proces crasha zaczyna się od procesu pętli | powiązanie |
| Zakleszczenie ↔ ANR | – | `anr.deadlock` i `anr` tego samego procesu | powiązanie |
| Presja pamięci przed crashem/ANR-em | `BEFORE_ANR_NS = 30 s`, `PRESSURE_KILLS = 2` | w 30 s przed pierwszym wystąpieniem `anr`/`crash.java`/`crash.native` były co najmniej 2 kille LMK (zdarzenia `lmk_kill` na osi czasu) | do opisu dopisywane `Context: N low-memory kills in the 30 s before (memory pressure).`; powiązanie z findingami `memory.lmk` i `kernel.oom_kill`, których zakres czasu nachodzi na to okno |
| Śmierć frameworku → kolejne problemy | `AFTER_FRAMEWORK_DEATH_NS = 15 s` | `crash.*` lub `anr`, które zaczęły się w ciągu 15 s po `system.framework_restart` lub `system.watchdog` | powiązanie |
| Watchdog ↔ restart frameworku | – | oba występują w logu | powiązanie (każdy z każdym) |
| Co było przed restartem urządzenia | `BEFORE_REBOOT_NS = 120 s`, `MAX_CONTEXT = 6` | dla każdego restartu: findingi o wadze ≥ `high` (poza `boot.*` i `clock.*`), których zakres czasu nachodzi na ostatnie 120 s poprzedniego segmentu; do 6 na restart, najpierw najcięższe | do opisu `boot.reboot` dopisywane `Before boot #N: <tytuł> (<czas>)`; powiązanie |

Przykład (plik `threadtime_multiboot.txt`): `boot.reboot` zyskuje opis „Before boot #1: Watchdog killed system_server …, Framework restart …, Crash com.example.radio …, Restart loop …” i powiązania z tymi findingami; `crash.java` jest powiązany z `process.restart_loop` i `process.service_restart`.

## Oś czasu

Zdarzenia (`TimelineEvent`) emitują analizatory w `finalize`; potok sortuje je po czasie. Tory (`lane`) i rodzaje (`kind`):

| Tor | `kind` | Źródło | Z findingiem? |
|---|---|---|---|
| `boot` | `boot_start` | `BootAnalyzer`, każdy boot widoczny w logu | nie |
| `boot` | `clock_jump` | `BootAnalyzer`, każdy skok zegara | nie |
| `system` | `watchdog`, `framework_restart` | `SystemServerAnalyzer` | tak |
| `system` | `kernel.*`, `init.service_crash` o wadze ≥ `high` | `KernelAnalyzer` (tylko wpisy z czasem) | tak |
| `crash` | `java_crash`, `native_crash`, `anr` | analizatory crashy i ANR | tak |
| `process` | `restart_loop` | `ProcessAnalyzer` | tak |
| `memory` | `lmk_kill` | `LmkAnalyzer`, każdy kill | nie |
| `power`, `car`, `bluetooth`, `audio`, `network`, `thermal` | `rule_id` reguły YAML | reguły z `timeline:` (tabela wyżej), do 300 zdarzeń na regułę | tak, gdy reguła dała dokładnie jeden finding |

W UI tory mają etykiety *Boot & clock*, *System*, *Crashes & ANRs*, *Processes*, *Memory*, *Power*, *Car*, *Bluetooth*, *Audio*, *Network*, *Thermal*; tor o innej nazwie (z własnej reguły) pokazuje się pod surową nazwą (`frontend/src/components/TimelineView.tsx`). Findingi bez czasu (dumpsys, zwykły dmesg) nie mają zdarzeń.
