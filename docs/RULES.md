# Reguły YAML

Silnik reguł (`backend/ala/rules/`) pozwala dodawać analizy bez zmiany kodu. Reguła opisuje, jakie wpisy logu są ważne (tag, poziom, wyrażenie regularne na treść), jak je grupować i kiedy zgłosić problem. Wbudowane reguły (Bluetooth, audio, Car/VHAL, zasilanie, termika, Wi-Fi, binder, wydajność UI, StrictMode, pakiety, wejście) leżą w `backend/ala/rules/builtin/*.yaml`. Własne, np. prywatne reguły projektu, trzyma się **poza repozytorium** i wskazuje opcją `--rules` albo zmienną `ALA_RULES`.

Spis treści:

- [Szybki start](#szybki-start)
- [Skąd biorą się reguły](#skąd-biorą-się-reguły)
- [Wspólne pola](#wspólne-pola)
- [Warunek na wpis (`match`)](#warunek-na-wpis-match)
- [Typy reguł](#typy-reguł)
- [Grupowanie i szablony tekstów](#grupowanie-i-szablony-tekstów)
- [Oś czasu](#oś-czasu)
- [Testowanie reguł](#testowanie-reguł)
- [Wydajność](#wydajność)
- [Ograniczenia](#ograniczenia)

---

## Szybki start

Plik `~/ivi-rules/radio.yaml` (poza repozytorium):

```yaml
- id: myproject.radio.tuner_timeout
  category: other
  severity: high
  title: "Tuner timeout on {band}"
  group_by: [band]
  match:
    tag: [TunerHal, "vendor.radio*"]
    level: ">=W"
    message: 'timeout band=(?P<band>\w+)'
  hint: "The tuner did not answer. Check the tuner module and its firmware."
```

```bash
ala rules test ~/ivi-rules/radio.yaml logcat.txt     # czy reguła działa na przykładowym logu
ala analyze logcat.txt --rules ~/ivi-rules           # analiza z regułami wbudowanymi i własnymi
ala rules list --rules ~/ivi-rules                   # aktywne reguły i skąd pochodzą
```

Teksty, które reguła pokazuje w aplikacji (`title`, `description`, `hint`), pisz po angielsku, jak resztę interfejsu.

## Skąd biorą się reguły

Reguły są wczytywane w tej kolejności; reguła o tym samym `id` wczytana później **zastępuje** wcześniejszą w całości:

1. wbudowane: `backend/ala/rules/builtin/*.yaml` (kolejność nazw plików),
2. ścieżki z `ALA_RULES` (oddzielone jak w `PATH`: `;` w Windows, `:` w Linuksie/macOS),
3. ścieżki z `--rules` (opcję można podać wiele razy).

Ścieżka może być plikiem albo folderem; folder jest przeszukiwany rekurencyjnie (`*.yaml`, `*.yml`, w kolejności nazw).

Plik to lista reguł albo mapa z jednym kluczem `rules:` zawierającym listę. Pusty plik (same komentarze) jest dozwolony.

Wyłączenie reguły (np. wbudowanej, która w Twoim projekcie daje fałszywe alarmy):

```yaml
- id: bt.profile_disconnects
  enabled: false
```

`--rules` działa w `ala analyze`, `ala live`, `ala serve` (serwer przekazuje reguły sesjom z UI) i `ala rules list`. Błąd w pliku reguł (zły YAML, nieznany klucz, błędne wyrażenie regularne) zatrzymuje polecenie z kodem 2 i komunikatem wskazującym plik i regułę, np. `my.yaml: rule my.x: 'match.message' is not a valid regular expression: …`.

## Wspólne pola

| Pole | Wymagane | Opis |
|---|---|---|
| `id` | tak | Małe litery, cyfry i `_`, części oddzielone kropkami, np. `bt.hfp.connect_timeout`. Staje się `rule_id` findingu. |
| `type` | nie (`match`) | `match`, `threshold`, `sequence`, `absence` albo `rate` ([niżej](#typy-reguł)). |
| `category` | tak | Jedna z: `crash`, `native_crash`, `anr`, `system`, `boot`, `process`, `memory`, `performance`, `binder`, `strict_mode`, `logging`, `bluetooth`, `audio`, `car`, `power`, `thermal`, `network`, `selinux`, `package`, `input_display`, `other`. |
| `severity` | tak | `critical`, `high`, `medium`, `low`, `info` (wielkość liter bez znaczenia). |
| `title` | tak | Tytuł findingu; może zawierać `{pola}` ([szablony](#grupowanie-i-szablony-tekstów)). |
| `description` | nie | Opis; też szablon. Silnik dopisuje do niego linię z liczbami (np. szczyt w oknie). |
| `hint` | nie | Podpowiedź: prawdopodobna przyczyna, co sprawdzić. Szablon. |
| `tags` | nie | Lista dodatkowych tagów findingu (każdy finding z reguły YAML ma też tag `rule`). |
| `enabled` | nie (`true`) | `false` wyłącza regułę. |
| `timeline` | nie | Nazwa toru osi czasu (np. `power`); każde wystąpienie daje zdarzenie na tym torze ([oś czasu](#oś-czasu)). |
| `finding` | nie (`true`) | `false`: reguła daje tylko zdarzenia na osi czasu (wymaga `timeline`). |

Nieznany klucz jest błędem, żeby literówka (np. `mesage`) nie wyłączyła po cichu warunku.

## Warunek na wpis (`match`)

Ten sam zestaw pól jest używany w `match`, w krokach `steps` reguły `sequence` oraz w `expect`/`when` reguły `absence`. Wszystkie podane warunki muszą być spełnione.

| Pole | Opis |
|---|---|
| `tag` | Tag albo lista tagów. Dokładna nazwa (`AudioFlinger`) albo wzorzec z `*`, `?`, `[…]` (`android.hardware.audio*`). Bez `tag` reguła ogląda **każdy** wpis (wolniej, [wydajność](#wydajność)). Wpisy z dmesg mają tag `kernel`. |
| `level` | Poziom: `E` (dokładnie), `>=W`, `<=D`, `>I` … Litery `V D I W E F` (`A` = `F`). |
| `message` | Wyrażenie regularne (składnia Pythona `re`), szukane w treści wpisu (`re.search`, nie musi pasować do całej linii). Grupy nazwane `(?P<nazwa>…)` są dostępne w `group_by`, `where` i szablonach. W YAML-u pisz je w pojedynczych cudzysłowach, żeby `\` nie wymagał podwajania. |
| `process` | Nazwa procesu albo lista (wzorce jak w `tag`). Nazwa jest znana, gdy w logu był `Start proc` dla tego PID-a albo pochodzi z innego źródła; dla nieznanego procesu warunek nie jest spełniony. |
| `where` | Warunki liczbowe na grupy nazwane, np. `where: {ms: ">=100"}`. Operatory: `>=`, `>`, `<=`, `<`, `==` (albo `=`), `!=`; sama liczba znaczy `>=`. Wpis, w którym grupa nie jest liczbą, nie pasuje. |

## Typy reguł

### `match` — pojedyncze wpisy

Każdy pasujący wpis to wystąpienie. Wystąpienia z tymi samymi wartościami `group_by` tworzą jeden finding (`count` = liczba wystąpień). Opcjonalne `count` (np. `">=3"`) wymaga minimalnej liczby wystąpień w całym logu.

```yaml
- id: package.install_failed
  category: package
  severity: medium
  title: "Package installation failed ({code})"
  group_by: [code]
  match:
    tag: [PackageManager, PackageInstaller]
    message: '(?P<code>INSTALL_(?:PARSE_)?FAILED_[A-Z_]+)'
```

### `threshold` — N wystąpień w oknie czasu

Jak `match`, ale finding powstaje tylko, gdy w jakimkolwiek przesuwanym oknie `window` było co najmniej `count` wystąpień (dla każdej grupy osobno). W szablonach dostępne są `{peak}` (największa liczba w oknie) i `{window}`. `count` w findingu to liczba wszystkich wystąpień.

```yaml
- id: audio.underrun
  type: threshold
  category: audio
  severity: medium
  title: "Audio underruns ({peak} within {window})"
  match: {tag: [AudioTrack, AudioFlinger], message: '(?i)underrun'}
  count: ">=5"
  window: 60s
```

Czas trwania: liczba z jednostką `ms`, `s`, `m` (albo `min`), `h`, np. `500ms`, `30s`, `10m`, `24h`; sama liczba to sekundy. Wpisy bez czasu nie liczą się do okna.

### `rate` — skok częstotliwości

Wpisy są liczone w stałych oknach (`rate.window`). Finding powstaje, gdy w oknie jest więcej wpisów niż `max` i/lub co najmniej `factor` × mediana liczby wpisów w oknach (od pierwszego do ostatniego wystąpienia, łącznie z pustymi). Gdy podano oba, obowiązuje wyższy próg. W szablonach: `{peak}`, `{window}`.

```yaml
- id: myproject.vhal.event_storm
  type: rate
  category: car
  severity: low
  title: "VHAL event storm ({peak} per {window})"
  match: {tag: [VehicleHal]}
  rate: {window: 10s, max: 200, factor: 10}
```

### `sequence` — A, potem B w czasie T

`steps` to lista co najmniej dwóch warunków. Każdy krok po pierwszym może mieć `within` (maksymalny czas od poprzedniego kroku). Grupy nazwane z różnych kroków muszą się zgadzać, gdy mają tę samą nazwę (np. ten sam `mac` w kroku 1 i 2).

- Wszystkie kroki `expect: present` (domyślnie): finding, gdy cała sekwencja wystąpiła w zadanych czasach.
- Ostatni krok `expect: absent` (wymaga `within`): finding, gdy po poprzednich krokach ostatni **nie** wystąpił w czasie `within`. Liczy się też restart urządzenia (nowy boot) przed upływem czasu. Gdy log kończy się, zanim czas minął, reguła nic nie zgłasza (jeszcze nie wiadomo).

Powtórzony pierwszy krok, gdy sekwencja dla tych samych wartości grup już czeka, nie zaczyna nowej (np. kilka logów `SHUTDOWN_PREPARE` to jedno zdarzenie).

```yaml
- id: car.power.no_resume
  type: sequence
  category: car
  severity: high
  title: "Car power: device restarted instead of resuming from suspend"
  timeline: power
  steps:
    - {tag: CarPowerManagementService, message: '\bSUSPEND_ENTER\b'}
    - {tag: CarPowerManagementService, message: '\bSUSPEND_EXIT\b', within: 24h, expect: absent}
```

### `absence` — oczekiwanego wpisu nie ma

`expect` to warunek na wpis, który powinien się pojawić. `after` mówi, ile logu musi minąć, żeby brak był problemem. `scope`:

- `log` (domyślnie): w całym logu; liczone od początku logu.
- `boot`: osobno w każdym starcie systemu; liczone od początku bootu, a boot, którego początku nie ma w logu (log zaczyna się w środku), jest pomijany.

Opcjonalne `when` zawęża sprawdzanie do zakresów (logu albo bootów), w których wystąpił wpis `when`; czas `after` jest wtedy liczony od pierwszego takiego wpisu.

```yaml
- id: myproject.car.vhal_not_ready
  type: absence
  category: car
  severity: high
  title: "VHAL never reported ready"
  scope: boot
  when: {tag: CarServiceHelperService, message: 'Starting car service'}
  expect: {tag: CarServiceHelperService, message: 'VHAL is ready'}
  after: 2m
```

## Grupowanie i szablony tekstów

`group_by` to lista nazw: grup nazwanych z `message` albo pól wpisu `tag`, `process`, `pid`. Każda kombinacja wartości to osobny finding (sygnatura = wartości połączone `|`, bez `group_by` sygnatura to `all`).

W `title`, `description` i `hint` można użyć `{nazwa}`:

- grupy nazwane i pola `tag`, `process`, `pid` z **pierwszego** wystąpienia w grupie,
- `{count}` – liczba wystąpień,
- `{peak}`, `{window}` – w `threshold` i `rate`,
- `{boot}` – w `absence` ze `scope: boot`.

Nieznana nazwa albo brak wartości daje `?`.

## Oś czasu

`timeline: <tor>` dodaje zdarzenie na osi czasu dla każdego wystąpienia (do 300 na regułę), z etykietą z szablonu `title`. Zdarzenie jest powiązane z findingiem, gdy reguła dała dokładnie jeden finding. Tory znane w UI: `boot`, `system`, `crash`, `process`, `memory`, `power`, `car`, `bluetooth`, `audio`, `network`, `thermal`; inna nazwa też zadziała, tylko tor pokaże się pod surową nazwą i bez własnego koloru.

`finding: false` + `timeline` to reguła „kronikarska”: zapisuje stany (np. stan zasilania samochodu, włączenie Bluetootha) na osi czasu, nie zaśmiecając listy problemów.

## Testowanie reguł

```bash
ala rules test moje_reguly.yaml log1.txt log2.txt
```

- uruchamia **tylko** reguły z pliku (albo folderu) na podanych logach, bez reguł wbudowanych i bez analizatorów w Pythonie,
- najpierw sprawdza poprawność (błąd → kod 2),
- wypisuje findingi i tabelę *Per rule*: liczbę findingów, wystąpień i zdarzeń osi czasu każdej reguły,
- kończy się kodem **1**, gdy któraś reguła nic nie znalazła – można tak pilnować w CI, że reguła wciąż łapie swój przypadek.

Dobra praktyka: dla każdej reguły trzymaj zanonimizowany fragment logu, który ją wyzwala, i taki, który nie powinien.

## Wydajność

Wpisy są rozdzielane po tagu. Reguły z dokładnymi tagami nic nie kosztują dla wpisów z innymi tagami; dla wzorców tagów wynik dopasowania jest zapamiętywany per tag. Reguła **bez** `tag` sprawdza wyrażenie regularne na każdym wpisie – używaj jej oszczędnie. Wbudowane reguły i analizator SELinux spowalniają analizę 1 mln linii o ok. 8% (ok. 163 tys. linii/s zamiast 176 tys.).

## Ograniczenia

- Reguły działają na wpisach logcata i dmesg (tag `kernel`). Nie widzą zrzutów dumpsys, tombstone'ów ani śladów ANR – do tego są analizatory w Pythonie ([DEVELOPMENT.md](DEVELOPMENT.md#7-jak-dodać-analizator)).
- Wyrażenia regularne wykonuje Python (`re`), więc lookahead i odwołania wsteczne działają (inaczej niż w filtrze przeglądarki logów, gdzie działa RE2). Złe wyrażenie, np. z zagnieżdżonymi kwantyfikatorami, może być bardzo wolne – uruchamiasz je na swoim komputerze, na swoich logach.
- Sekwencje czekające na kolejny krok są ograniczone do 500 na regułę (najstarsze są odrzucane), evidence do 40 linii na grupę.
