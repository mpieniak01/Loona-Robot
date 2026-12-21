# Mapa bloków Blockly w Hello Loona

Źródło to kopia Hello Loona 3.0.1 (build 77) z podłączonego tabletu. Katalog pochodzi z palety w `assets/graphicalprogram/bac.zip`, z definicji i generatorów w `bac/blockpy/973.bundle.js` oraz z polskiego tłumaczenia `106.bundle.js`. `bundle.js` dostarcza blok startowy, zmienne i opakowanie kodu. Nazwy funkcji i zasobów poniżej są identyfikatorami, a opisy polskie streszczają interfejs.

Paleta ma **148 stałych wpisów**: 18 w Percepcji, 23 w Wykonaj, 9 w Logice, 8 w Oblicz i 90 w Zawartości. Ten ostatni dział obejmuje 45 akcji w dwóch wariantach. Trzy typy bloków zmiennych są dodawane dynamicznie dla zmiennych projektu. Blok **Uruchom program** jest na planszy.

Generator tworzy kod dla środowiska `module.Module()` na robocie. Wywołania w tabelach identyfikują prymitywy programu Blockly. Format przesyłki i dostawę do sesji zbadano na programie LED. Sam katalog nie potwierdza bezpośrednich odpowiedników ramek w trybie pilota ani dostępności wyników programu przez HTTP. Na `1.5.22` operator potwierdził krótkie zgaśnięcie diod po próbie Blockly. [Ślad przesyłki `101200`](mapa-funkcji-loony.md#programowanie-blockly-i-diody-uszu)

## Percepcja · 18 bloków

| Funkcja | Identyfikator bloku i prymityw | Parametry i wynik zadeklarowany przez blok |
| --- | --- | --- |
| Klepnięcie w głowę | `perception_head_clap` → `percept_head_pat` | Pojedyncze `0`, podwójne `1`. Prawda/fałsz. |
| Głaskanie głowy | `perception_head_stroke` → `percept_head_caress` | Prawda/fałsz. |
| Kąt ucha | `perception_ear_angle` → `percept_ear_angle` | Lewe `0`, prawe `1`. Liczba. |
| Prędkość koła | `perception_wheel_speed` → `percept_wheel_speed` | Lewe `0`, prawe `1`. Liczba w m/s według etykiety. |
| Usłyszenie „Hello Loona” | `perception_hello` → `percept_hear` | Prawda/fałsz dla hasła wybudzającego. |
| Włączenie lub wyłączenie rozpoznawania | `perception_vision_start` → `percept_operate_check_vision` | Włącz `0`, wyłącz `1`. Detekcja twarzy `0`, człowieka `1`, rozpoznawanie twarzy `2`, gesty `3`, przeszkody `4`. |
| Wykrycie twarzy lub sylwetki | `perception_vision_person` → `percept_identify_facebody` | Twarz `0`, człowiek `1`. Prawda/fałsz. |
| Rozpoznanie właściciela lub obcego | `perception_vision_master` → `percept_identify_persion` | Właściciel `0`, obcy `1`. Prawda/fałsz. Pisownia identyfikatora jak w generatorze. |
| Wykrycie gestu | `perception_vision_gesture` → `percept_identify_gesture` | Lewo `0`, prawo `1`, góra `2`, serce `3`, pięść `4`, pstryk `5`, rock `6`, gest miłości `7`, kciuk `8`. Prawda/fałsz. |
| Strefa w kadrze | `perception_vision_offset` → `percept_camera_vision_location` | Twarz `0`, człowiek `1`. Strefy: lewo `0`, prawo `1`, środek poziomy `2`, góra `3`, dół `4`, środek pionowy `5`. Prawda/fałsz. |
| Odległość do przeszkody | `perception_distance` → `percept_obstacle_distance` | Liczba w cm według etykiety. Źródło czujnika, zakres i częstotliwość odświeżania pozostają do sprawdzenia. |
| Przeszkoda przed Looną | `perception_ob_exist` → `percept_obstacle_for_distance` | Próg liczbowy w cm według etykiety. Prawda/fałsz. |
| Kąt głowy względem koła | `perception_head_wheel_angle` → `percept_head_waist_angle` | Lewe `0`, prawe `1`. Liczba w stopniach według etykiety. |
| Odchylenie w polu widzenia | `perception_vision_offset_angle` → `percept_camera_vision_angle` | Twarz `0`, człowiek `1`. Oś pozioma `0`, pionowa `1`. Liczba. |
| Podniesienie Loony | `perception_pickup` → `percept_up_with` | Prawda/fałsz. |
| Upadek | `perception_fall` → `percept_down` | Prawda/fałsz. |
| Powrót do zwykłej postawy | `perception_recover` → `percept_posture_normal` | Prawda/fałsz. |
| Próba wstania po upadku | `perception_standup` → `percept_down_up` | Instrukcja programu. Blok nie zwraca prawdy/fałszu. |

## Wykonaj · 23 bloki

Wersja `_until` generuje wywołanie z `True` na końcu. Jej zwykły odpowiednik podaje `False`. Edytor opisuje pierwszą jako czekanie do zakończenia. Wyświetlane niżej zakresy dotyczą edytora Blockly. Pilot LAN zachowuje własne, sprawdzone mapowanie jazdy oraz zakresy nastaw głowy i uszu.

| Funkcja | Blok i prymityw | Parametry |
| --- | --- | --- |
| Skręt z minimalnym promieniem | `implement_minr_rotate` / `implement_minr_rotate_until` → `execute_min_radius` | Kąt `−360…360°`. |
| Wspólne pochylenie głowy | `implement_head_angle` / `implement_head_angle_until` → `execute_head_angle` | Kąt głowy względem obu kół `0…130°`. |
| Skręt i przejazd na odległość | `implement_moveto` / `implement_moveto_until` → `execute_direction_distance` | Kąt `−360…360°`, kierunek przód `0` lub tył `1`, odległość `0…10 m`. |
| Jazda z zadaną prędkością | `implement_movewith_speed` → `execute_direction_speed` | Kąt `−360…360°`, prędkość `0…1 m/s`, kierunek przód `0` lub tył `1`. |
| Jazda po okręgu | `implement_rotate_turns` / `implement_rotate_turns_until` → `execute_radius_circle` | Promień `0…100 cm`, zgodnie z zegarem `0` lub przeciwnie `1`, `0…10` okrążeń. |
| Obrót po zadanym promieniu | `implement_rotate_radius` → `execute_radius_run` | Promień `0…100 cm`, kierunek zgodnie z zegarem `0` lub przeciwnie `1`. |
| Ruch ucha | `implement_ear_angle` / `implement_ear_angle_until` → `execute_ear_angle` | Lewe `0`, prawe `1`, kąt `0…300°`. |
| Prędkość jednego koła | `implement_wheel_speed` → `execute_setwheel_speed` | Lewe `0`, prawe `1`, prędkość `0…1 m/s`, przód `0` lub tył `1`. |
| Kąt głowy względem jednego koła | `implement_wheel_angle` / `implement_wheel_angle_until` → `execute_waist_angle` | Lewe `0`, prawe `1`, kąt `0…130°`. |
| Diody uszu | `implement_ear_light` → `execute_ear_status` | Oba `0`, lewe `1`, prawe `2`. Wyłączone `0`, włączone `1`, oddychanie `2`, miganie `3`. |
| Animacja na ekranie | `implement_anim` / `implement_anim_until` → `play_video` | Dziewięć zasobów MP4: `Happy`, `Angry`, `Sad`, `Shy`, `Heart`, `Wink`, `Pettish`, `Make_face`, `Stick_tongue`. |
| Grafika na ekranie | `implement_image` → `execute_svg` | Rysunek lub obraz z galerii, zapisany przez aplikację jako JPG w paczce programu. |
| Wbudowany dźwięk | `implement_audio` / `implement_audio_until` → `play_audio` | Jedenaście zasobów AAC: krowa, alarm, pies, oczekiwanie na polecenia, hamulec, rozruch silnika, zakończenie zadania, wykrycie obiektu, świnia, kot, tygrys. |
| Nagranie | `implement_recorder` / `implement_recorder_until` → `execute_play_recording` | Odwołanie do wybranego nagrania. Edytor umożliwia nagranie dźwięku przez aplikację. |

**Różne identyfikatory dla różnych poleceń dotyczących uszu.** Ruch i odczyt kąta używają `0` dla lewego i `1` dla prawego. Sterowanie światłem używa `0` dla obu, `1` dla lewego oraz `2` dla prawego.

### Sterowanie treścią ekranu

- `implement_anim` i `implement_anim_until` generują `module_obj.play_video("Happy.mp4", False)` lub odpowiednik z `True`, który czeka na zakończenie. Edytor wybiera jeden z dziewięciu dołączonych klipów. Android kopiuje wskazany MP4 do katalogu paczki uruchomieniowej razem z `graphical.py`.
- `implement_image` generuje `module_obj.execute_svg(...)`. Okno `ScrawlDialog` pozwala rysować lub wybrać obraz z galerii. Android zapisuje bitmapę jako JPG. Przy tworzeniu paczki `GraphicalProgramViewModel.localFileManage` kopiuje JPG obok `graphical.py` i zmienia ścieżkę `../../source_tmp/<nazwa>.jpg` w kodzie na `./<nazwa>.jpg`. Nazwa metody nie określa formatu pliku w ZIP-ie.
- W zbadanym generatorze Blockly brakuje bloku do włączania lub wyłączania LCD oraz do regulacji podświetlenia. Osobną regulację jasności w pilocie potwierdzono na robocie w zakresie `10–100`. Czarny JPG byłby próbą zmiany treści, a stan podświetlenia wymaga osobnego sprawdzenia. Działanie przykładowego JPG i MP4 z naszego ZIP-a potwierdzono w próbie opisanej poniżej. Czas utrzymania obrazu po zakończeniu programu i stan podświetlenia pozostają do sprawdzenia.

**Próba własnych plików · 7 grudnia 2026, firmware `1.5.22`.** Lokalny sterownik wysłał dwa osobne ZIP-y w trybie `3000`, oba bez komend ruchu.

- **JPG:** oryginalny żółty obraz 320 × 256 z napisem `JPG`, w ZIP-ie obok `graphical.py`. Program wykonał `module_obj.execute_svg("./test.jpg")` i odczekał 2 s. Operator potwierdził obraz na LCD.
- **MP4:** oryginalny 3-sekundowy klip 320 × 256, 24 kl./s, H.264 Main Level 4.0, `yuv420p` i cicha ścieżka AAC-LC. Program wykonał `module_obj.play_video("test.mp4", True)`. Operator potwierdził napis i zmianę tła z niebieskiego na różowe.
- Obie paczki pobrano i obie operacje zakończyły się poprawnie. Pilot `1000` wrócił po każdej próbie na tym samym TLS. Za każdym razem uruchomiono nowe WebRTC i potwierdzono świeże klatki.

## Logika, obliczenia i zmienne

| Kategoria | Bloki |
| --- | --- |
| Logika (9) | Warunek (`controls_if`), pętla aż do spełnienia warunku (`logic_loopUntil`), pętla bez końca (`logic_loop`), czekanie (`logic_wait`), pętla z warunkiem (`logic_while_loop`), powtarzanie określoną liczbę razy (`controls_repeat_ext`), czekanie na warunek (`logic_wait_until`), następna iteracja (`logic_continue`) i wyjście z pętli (`logic_break`). |
| Oblicz (8) | Liczba (`operation_num`), porównania (`my_logic_compare`), cztery działania (`my_logic_math_arithmetic`), lub (`my_logic_or`), i (`my_logic_and`), negacja (`my_logic_negate`), reszta z dzielenia (`my_logic_math_modulo`), losowanie liczby całkowitej (`my_logic_math_random_int`). |
| Zmienne | Tworzenie, wybór i usuwanie zmiennych w palecie. Dynamiczne bloki ustawienia (`my_variable_set`), zwiększenia lub zmniejszenia (`my_variable_change`) i odczytu (`my_variable_get`). |

Polska etykieta czekania podaje milisekundy, a generator przekazuje wartość bez przeliczenia do `time.sleep()`. Faktyczna jednostka czasu na robocie wymaga pomiaru. Generator losowania używa `random.randrange`, więc w standardowej semantyce Pythona górna granica jest wyłączona.

## Zawartość · 45 akcji, 90 bloków

Każdy wiersz ma odpowiednik z końcówką `_until`. Obie wersje używają tego samego zasobu w `execute_screen_animation(zasób, czekaj)`. Identyfikator `Cr_*` identyfikuje zasób programu. Nie jest numerem gotowego gestu `100900/102`. Nazwy w katalogu obejmują też akcje sugerujące ruch podwozia.

| Akcja | Identyfikator bloku bez czekania | Identyfikator zasobu |
| --- | --- | --- |
| Wąchanie | `material_smell` | `Cr_smell` |
| Pchnięcie | `material_push` | `Cr_mini_obstacle` |
| Pierdnięcie | `material_fart` | `Cr_fart` |
| Radość podczas głaskania | `material_stroke` | `Cr_touchhead` |
| Stukanie | `material_hit_hand` | `Cr_s_hand` |
| Reakcja na uderzenie | `material_rush` | `Cr_qigong` |
| Kokietowanie | `material_spoiled` | `Cr_headdown` |
| Przybicie żółwika | `material_fist` | `Cr_highfive` |
| Całus | `material_love` | `Cr_happy` |
| Obrót w kółko | `material_turn` | `Cr_turn` |
| Uniesienie nogi | `material_lift` | `Cr_leg_right` |
| Urocza poza | `material_pose` | `Cr_pose` |
| Powiedziane powitanie | `material_hi` | `Cr_douer` |
| Powitanie | `material_welcome` | `Cr_welcome` |
| Szpiegowanie | `material_agent` | `Cr_spy` |
| Szczeknięcie | `material_shout` | `Cr_bark` |
| Kichnięcie | `material_sneeze` | `Cr_sneeze` |
| Zły humor | `material_huff` | `Cr_angry` |
| Biedny | `material_not_leaving` | `Cr_leave` |
| Nieśmiałość | `material_shy` | `Cr_blush` |
| Zrobienie miny | `material_face` | `Cr_attention` |
| Powiedzenie „tata” | `material_papa` | `Cr_papa` |
| Wątpliwość | `material_confuse` | `Cr_doubt` |
| Mrugnięcie | `material_wink` | `Cr_wink` |
| Drapanie uszu | `material_ear` | `Cr_scratch_ears` |
| Cofnięcie ze strachu | `material_scared` | `Cr_afraid` |
| Cześć | `material_hello` | `Cr_say_hi` |
| Prośba o dotyk | `material_touch` | `Cr_ask_For_Touch` |
| Radosne zawstydzenie | `material_happy_shy` | `Cr_happy_shy` |
| Radosne tupanie | `material_happy_stamp` | `Cr_happy_feet` |
| Radosne spojrzenie w górę | `material_happy_lookup` | `Cr_happy_look_up` |
| Radosne potrząśnięcie uszami | `material_happy_shakeear` | `Cr_happy_ear` |
| Podekscytowane tupanie | `material_excited_stamp` | `Cr_excited_feet` |
| Podekscytowane oczekiwanie | `material_excited_expect` | `Cr_excited_expect` |
| Podekscytowana zgoda | `material_excited_agree` | `Cr_excited_afree` |
| Smutek | `material_sad` | `Cr_sad` |
| Smutne westchnienie | `material_sad_sign` | `Cr_sigh` |
| Bezradny smutek | `material_sad_helpless` | `Cr_sad_no_idea` |
| Złość | `material_angry` | `Cr_angry_short` |
| Spojrzenie w górę z wątpliwością | `material_doubt_lookup` | `Cr_doubt_look_up` |
| Cofnięcie z wątpliwością | `material_doubt_back` | `Cr_doubt_back` |
| Cofnięcie z zaskoczenia | `material_scared_back` | `Cr_surprised_back` |
| Szok | `material_scared_shocked` | `Cr_surprised_shocked` |
| Ukłon ze strachu | `material_afraid_bow` | `Cr_afraid_bow` |
| Zmaganie | `material_struggle` | `Cr_struggle` |

## Pomiary potrzebne do wykorzystania w Venomie

1. **Odległość od przeszkody.** Porównać próg Blockly dla kilku znanych odległości przy nieruchomej Loonie i użyć zmiany diod jako obserwowalnego wyniku warunku. Ustalić, czy funkcja działa w trybie programowania przy wyłączonej detekcji Vision. Wynik może pomóc odróżnić funkcje czujnika od heurystyki kamery.
2. **Odczyt pozycji i prędkości.** Porównać kąt ucha i głowy z pozycjami zadawanymi w pilocie. Sprawdzić, czy Blockly odczytuje położenie fizyczne czy ostatnią pozycję zadaną. Dla prędkości pierwszą referencją jest nieruchome koło.
3. **Diody i tryb eco.** Jednoblokowa próba potwierdziła chwilowe zgaszenie i powrót wcześniejszych ustawień w pilocie. Nadal trzeba rozróżnić stan tuż po zakończeniu programu od stanu po wznowieniu pilota.
4. **Postawa i dotyk.** Zweryfikować rozróżnienie między klepnięciem i głaskaniem oraz zdarzenia podniesienia i normalnej postawy. Sygnały zdarzeń należy oddzielić od komend wstawania.

Sterownik Loona-Robot może wykorzystać tę mapę do identyfikacji i weryfikacji wspólnych funkcji. Przed wystawieniem nowych danych w Venomie potrzebny jest zmierzony sposób odbioru wyniku i aktualizacji stanu robota.

## Jeden pakiet z kilkoma blokami

Edytor składa bloki w funkcji `start()` w pliku `graphical.py`. Kolejność, warunki i pętle wykonuje Loona w trybie `3000`. Załączniki dźwiękowe lub graficzne trafiają do tego samego ZIP-a, jeśli program ich używa. Na robocie potwierdzono pobranie paczki i wykonanie jednego bloku gaszenia obu diod. Poniższe dwa scenariusze sprawdzono na robocie.

1. **Sekwencja i pętla.** Zgasić obie diody. Powtórzyć dwa razy: zapalić tylko lewą, odczekać, zgasić ją, zapalić tylko prawą, odczekać i zgasić ją. Zapisać liczbę cykli, kolejność i rzeczywisty czas oczekiwania.
2. **Warunek z czujnika.** Przed startem ustawić obiekt w znanej odległości. W jednym przebiegu użyć bloku progu 30 cm i zapalić na chwilę lewą diodę po spełnieniu warunku lub prawą w przeciwnym przypadku. Powtórzyć z obiektem bliżej i dalej niż próg. Diody służą za wskaźnik gałęzi, dopóki nie zweryfikujemy odczytu wartości przez API.

Oba przebiegi są bez jazdy i bez ruchu głowy oraz uszu. Zarejestrować przyjęcie paczki (`101200 [3,0]`), efekt widoczny na robocie i zakończenie (`101200/2`). W dotychczasowej próbie pilot został wznowiony na tym samym TLS i uruchomił nowy podgląd WebRTC. Stan diod wrócił wtedy do wcześniejszych ustawień. Dla pojedynczego bloku diod sterownik czeka 5 s na zakończenie po przyjęciu paczki. Generuje też pakiety wyświetlania JPG i MP4, dla których limit wynosi 20 s. Przed próbą dłuższego programu trzeba zmierzyć jednostkę czekania i dopasować limit wykonania.

### Wynik próby na Loonie · 7 grudnia 2026

- **Sekwencja działa.** Operator potwierdził dwa pełne cykle, kolejno lewe, prawe, lewe, prawe ucho z perspektywy robota. Program zawierał cztery wywołania `time.sleep(0.7)`. Od potwierdzenia paczki do zakończenia upłynęło 4,394 s. Czas całego przebiegu obejmuje narzut robota, więc nie jest pomiarem pojedynczego odstępu.
- **Warunek odległości nie rozróżnił prób.** Ten sam pakiet wywołał `percept_obstacle_for_distance(30)`. Zarówno z przedmiotem około 15 cm przed robotem, jak i przy wolnym przodzie operator widział światło na lewym uchu Loony. W kodzie to sygnał przypisany do prawdziwego warunku. Od potwierdzenia paczki do zakończenia upłynęło odpowiednio 4,111 s i 4,135 s. Wyniku liczbowego czujnika nie odczytano. Operator doprecyzował po próbie, że oświetlenie otoczenia było słabe.
- **Transport i obraz.** Robot pobrał ZIP i potwierdził zakończenie we wszystkich trzech uruchomieniach. Każde przejście pilot `1000` → Blockly `3000` → pilot `1000` odbyło się na tym samym TLS. Po każdym przejściu uruchomiono nowe WebRTC i zweryfikowano świeże klatki. Programy nie zawierały ruchu, a proces testowy blokował ramki jazdy.
