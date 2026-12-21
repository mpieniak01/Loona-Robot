# R40 — Mapa komend pilota Loony

7 grudnia 2026 r. · Hello Loona 3.0.1, wersja 77 · analiza zainstalowanej paczki Androida · próby LAN na firmware 1.5.22

**Sesja pilota, postawa robota i ładowanie to osobne stany.** Potwierdzony tryb pilota `1000` nie mówi, czy Loona stoi na kołach. W poprzedniej próbie Loona przyjęła sesję, a operator widział złożoną postawę. Nie zarejestrowano wtedy sygnału postawy, więc nie da się ustalić, czy potrzebowała komendy wstania. Wyzerowanie pozycji tułowia w starszym STOP również mogło wpłynąć na ułożenie. Wynik próby (archiwum lokalne)

## Sesja i stan robota

W tabeli kod oznacza numer komendy na zewnątrz ramki, a nawias zawiera jej dane. Liczby całkowite użyte przez klienta LAN są kodowane jako 32-bitowe little-endian, z wyjątkiem wskazanych pól odpowiedzi.

| Operacja | Kod i dane | Co potwierdzono |
| --- | --- | --- |
| Podtrzymanie połączenia | `2`, bez danych | Zapisane w protokole i użyte w naszej sesji po STOP. |
| Odczyt baterii | `3`, odpowiedź z wartością 16-bitową | W aplikacji `ControlRemoteNewViewModel` i w pomiarze z Windowsa. |
| Odczyt bieżącego trybu | `4`, odpowiedź z numerem trybu | W sesji pilota potwierdziliśmy `1000`. Numer jest odrębnym odczytem od sygnału postawy. |
| Odczyt wersji | `8`, odpowiedź z danymi wersji | Z Windowsa odczytano `1.5.22`. |
| Wejście do pilota | `100900 [1]` | W LAN Loona odesłała `100900 [1, 0]` i zgłosiła tryb `1000`. |
| Pozycja złożona lub wymagane wstanie | **Odpowiedź** `404 [40000]` | Aplikacja ustawia `isDown` i pokazuje prośbę o wstanie. Kod nie podaje przyczyny złożenia. |
| Gotowość po wstaniu | **Odpowiedź** `404 [50000]` | Aplikacja zamyka komunikat i po wcześniejszym `isDown` pokazuje sukces. Kod `50000` pojawił się także po wejściu do pilota w naszej próbie diagnostycznej. |
| Wstań | `100900 [104, 1]` | Przycisk lub potwierdzenie komunikatu o wstaniu w `ControlRemoteNewActivity`. Fizyczny efekt z Windowsa czeka na próbę. |
| Anuluj wstawanie | `100900 [104, 2]` | Przycisk anulowania w aplikacji. |
| Usiądź lub wstań w ekranie pozy | `100900 [101, 1]` lub `[101, 0]` | Osobny przełącznik bazowego ekranu pozy. Aktualny ekran zdalnego pilota go ukrywa i używa osobnego `104`. |
| Wyjście z pilota | `100900 [2, 0]` | Domyślna ścieżka `finishAll` w aplikacji. Istnieją też warianty `[2, 1]`, `[2, 2]` i `[2, 3]` dla wyboru na ekranie końcowym. `[2, 3]` jest powiązane z opcją snu. |
| Otwarcie kamery | `100900 [6, 0]`, następnie `[3, JSON]` z `session_type=0` | Zestawienie obrazu potwierdzono na Windowsie. |
| Zamknięcie kamery | `100900 [3, JSON]` z `session_type=2` | Osobna operacja wyłączenia wideo w kodzie aplikacji. |
| Gotowa akcja | `100900 [102, id]` | Aplikacja przekazuje identyfikator wybranego gestu. W próbie przez oficjalną aplikację Loona podrapała się po uszach. |

Główne miejsca w analizowanym kodzie to `CommDataFactory`, `ControlRemoteNewViewModel.receiveDataObserve`, `sendStartUpCommand`, `sendActionStartupCommand`, `offVideo`, `ControlRemoteNewActivity.createObserver`, `finishAll` oraz `BaseSteerWheelActivity.initRobotClick`. Pole wczesnego odczytu trybu `40` i zdarzenie postawy `40000` mają różne znaczenie. Nazwy stałych `project_loona` w metodach `exit_drive()` i `drive_startup()` wymagają porównania z komendami konkretnego ekranu aplikacji. Próba pilota LAN (archiwum lokalne) · Kamera (archiwum lokalne) · Gest przez aplikację (archiwum lokalne)

## Pierwsze mapowanie jazdy i STOP

Kod `100900` przenosi `[100, prędkość, kąt, lewy tułów, prawy tułów, lewe ucho, prawe ucho]`. Dla domyślnej pozycji aplikacja przekazuje `400, 400, 1200, 1200` w czterech ostatnich polach, także po puszczeniu joysticka.

| Operacja | Prędkość | Kąt |
| --- | ---: | ---: |
| Przód | 40 | 270 |
| Tył | 40 | 90 |
| Prawo | 40 | 0 |
| Lewo | 40 | 181 |
| STOP | 0 | 0 |

Kod `SteeringWheelLayout` sprawdza joystick co 20 ms i zleca wysyłkę po zmianie. Kierunki i domyślną pozycję wyprowadzono z kodu aplikacji. Ramki o stałym kącie wysyła pierwotny klient CLI. Bieżące strzałki panelu odtwarzają [pełne gesty z aplikacji](#odtworzenie-pełnych-gestów-z-aplikacji). Szczegóły pierwszego mapowania (archiwum lokalne)

## Wybór interfejsu do prób

| Opcja | Praca przed pierwszym testem |
| --- | --- |
| Samo API | Pozwala wykorzystać `Reader` i utrzymać połączenie. Operator nadal musi wywoływać komendy z konsoli i ręcznie łączyć je z obserwacją. |
| API i prosty panel lokalny | Jeden proces Windows, jedna sesja z robotem, przyciski krótkich ruchów, STOP, bieżąca postawa i dziennik. Działa na już sprawdzonym kliencie bez zmian w WSL. |
| Moduł Venoma od razu | Rider‑Pi daje wzorzec panelu operatorskiego, ale jego API jest związane z usługami Pi. Loona wymagałaby własnego backendu lub adaptera, rejestracji modułu, widoku Next.js, nawigacji i obsługi połączenia Windows–WSL. |

Pierwsze próby robimy w samodzielnym projekcie Loony. Lokalne API jest granicą między sesją a panelem, a panel daje operatorowi moment komendy i miejsce na krótką notatkę. Docelowy moduł Loony w Venomie skorzysta z tego samego interfejsu po ustaleniu zachowania fizycznego robota. Smart Life może udostępnić skrót do panelu. [Wzorzec modułu Rider‑Pi](https://github.com/mpieniak01/venom-module-rider/blob/main/README.md)

## Panel do prób (archiwum R40)

Poniższe polecenie i opis dotyczą dawnej wersji panelu. Aktualna [instrukcja uruchomienia](../README_PL.md) opisuje obsługiwany sposób startu.

```powershell
py -B loona_pilot_panel.py --port 8769
```

Otwórz `http://127.0.0.1:8769/`. Po wybraniu „Otwórz sesję” panel pokazuje tryb i ostatnie zgłoszenie postawy. Przy `40000` przyciski jazdy pozostają niedostępne i pojawia się możliwość wysłania „Wstań”. Przed ruchem operator potwierdza wolne miejsce, a przy braku zgłoszenia postawy ocenia także, czy robot opiera się na kołach. Kliknięcie strzałki zleca krótki ruch z osobnym STOP. Przycisk STOP pozostaje dostępny podczas próby. Wpisz obserwację bezpośrednio w dzienniku i pobierz go jako JSON. Zamknięcie sesji to osobna akcja. Po 30 s bez odczytu stanu przez panel klient zwalnia sesję.

Historyczne API panelu używało `GET /api/status` oraz `POST /api/action`. W tej próbie na atrapie sprawdzono odrębne `40000` i `50000`, blokadę jazdy przy złożonej postawie, „Wstań”, pojedynczy ruch, STOP, notatkę i zwolnienie tej samej sesji. Kamera była osobnym odbiornikiem. Bieżące API udostępnia `GET /api/v1/status`, `POST /api/v1/movements` i `POST /api/v1/actions`. Zobacz [router](../loona_robot/http/router.py) i [sterownik sesji](../loona_robot/controller.py).

## Próba fizyczna z dziennika panelu

7 grudnia 2026 r., 08:07–08:08, czas warszawski. W jednej sesji robot potwierdził tryb `1000`, a około 2 s później sam zgłosił `50000`. Operator odnotował gotowość. W tej sesji nie wysłano „Wstań”.

| Godzina | Komendy i obserwacja |
| --- | --- |
| 08:07:31 | Operator wysłał STOP. Kolejna notatka brzmi „uszy w górę”. Dziennik pokazuje kolejność zdarzeń, a przyczyna ruchu uszu pozostaje nieustalona. |
| 08:07:46–08:07:52 | Dwie próby prawo–lewo, po 300 ms każda, z osobnym STOP. Operator zgłosił ruch w tę samą stronę dla obu strzałek. Bieżące mapowanie skrętów wymaga weryfikacji. |
| 08:08:09–08:08:12 | Po jednym ruchu w przód i w tył, z osobnym STOP. Operator potwierdził prawidłowe działanie obu kierunków. |
| 08:08:22 | Po zwolnieniu sesji operator odnotował powrót Loony do autonomii. |

## Sprawdzenie lewego i prawego skrętu

`SteeringWheelLayout.calculateOnOperate` wybiera znak `direction` według początkowej pionowej połowy joysticka. Górna połowa i oś pozioma dają `+1`, dolna daje `-1`. Znak jest utrzymywany podczas gestu. Po przekroczeniu poziomej osi kod przypina wychylenie do poziomu. `BaseSteerWheelActivity.onBoundKeyDragging` liczy `360 - int(kąt)` i zastępuje wynik `180` przez `181` przy `+1` albo `179` przy `-1`. Znak nie występuje jako osobne pole w ramce.

| Początek gestu | Prawo | Lewo |
| --- | ---: | ---: |
| Dokładnie na osi poziomej | 0 | 181 |
| 100 jednostek w bok, 26 nad osią | 346 | 195 |
| 100 jednostek w bok, 26 pod osią | 15 | 166 |

Wiersze poza osią pochodzą z przeliczenia kodu aplikacji dla lustrzanych współrzędnych. Mają też składową jazdy do przodu lub do tyłu. Przy niezerowym wychyleniu dającym dodatnią prędkość `ControlRemoteNewViewModel` wysyła `40` po obu stronach. `CommDataFactory` koduje ten sam zestaw pól dla LAN i WebRTC. `ByteUtils.intToBytes` zapisuje kolejne liczby w little-endian.

Sprawdzenie klienta na sucho dało `100900 [100, 40, 0, 400, 400, 1200, 1200]` dla prawej strzałki oraz `100900 [100, 40, 181, 400, 400, 1200, 1200]` dla lewej. Oba wyniki odpowiadają skrajnemu poziomemu gestowi z pierwszego wiersza. Kod aplikacji pokazuje, jakie liczby wysyła klient. Interpretacja tej pary przez firmware nadal wymaga potwierdzenia, ponieważ w próbie fizycznej obie strzałki dały obrót w tę samą stronę.

Dla kolejnej próby porównawczej kandydatami są `346` i `195` przy prędkości `40`, jeden krótki impuls w każdą stronę z osobnym STOP. Te wartości odsuwają oba testy od szczególnych przypadków na osi poziomej. Mapowanie panelu i czasy impulsów pozostały takie jak w dotychczasowym pomiarze.

## Powtórka obejmująca wszystkie strzałki

7 grudnia 2026 r., 08:22:52–08:23:04. Panel odnotował tryb `1000` i postawę `50000`. W tej samej sesji wysłano kolejno tył, przód, prawo, lewo, lewo i prawo. Każdy impuls zakończył się osobnym STOP. Operator zgłosił, że po każdej strzałce Loona obracała się w lewo. Wynik różni się od wcześniejszej obserwacji jazdy w przód i w tył, więc problem obejmuje obecnie wszystkie kierunki. Same logi wysłania ramek nie wskazują przyczyny reakcji robota.

Zaktualizowano dziennik, żeby po ponownym uruchomieniu panelu zapisywał rzeczywiste wartości prędkości i kąta wraz z czasem ruchu oraz osobnym wpisem STOP. Mapowanie celowo zachowano na potrzeby porównania z aplikacją. Następna kontrola powinna rozdzielić reakcję na sam STOP od reakcji na polecenie kierunku i porównać wynik z joystickiem Hello Loona.

## Prawy kontroler głowy w aplikacji

W ekranie lokalnym opartym na `ControlIntranetActivity` i `BaseSteerWheelIntranetActivity` są dwie ścieżki. Lewy joystick nadal używa kąta kierunku. Prawy element sterowania `SteeringWheelLayout2` przelicza poziome wychylenie na **ujemną wartość po lewej i dodatnią po prawej**. Przy poziomym geście drugie pole pozostaje równe zero. W wychyleniu pionowym kod wylicza także podpisaną wartość drugiego pola i ustawia pochylenie.

`ControlIntranetViewModel.sendRightAllCommand` wysyła `100900 [103, obrót, drugie pole, lewy tułów, prawy tułów, lewe ucho, prawe ucho]`. Wychylenie poziome po lewej i po prawej przechodzi przez tę samą metodę, ze znakiem w pierwszym polu po `103`. W kodzie Androida puszczenie prawego elementu wraca do zwykłego toru joysticka, ustawia prędkość 0 i pole kąta 70. Dlatego nie należy zakładać, że wystarczy podmienić kąty lewego joysticka na wartości dodatnie i ujemne.

Na ekranie `ControlRemoteNewActivity` nadal występuje tor `100` opisany wcześniej. `VideoControlIntranetActivity` i `BullfightActivity` mają także widoki Fluttera. Ich warstwa Android przyjmuje gotowy bufor i przekazuje go przez `CommDataFactory.sendByteBufferCommand`, więc sam kod Java tych ekranów nie ujawnia mapowania strzałek. Przypisanie przycisków użytych przez operatora wymaga identyfikacji konkretnego ekranu. Nie wykonywano prób ruchu ani zmian mapowania panelu.

## Poprzednia próba przypisania komendy 103 do skrętów

Poprzedni panel udostępniał dwa osobne przyciski **Próba obrotu · komenda 103**. Wartość `25` dobrano jako umiarkowane wychylenie w zakresie znalezionym w aplikacji. Równe pola tułowia wynikają z domyślnego pochylenia `70` dla poziomego gestu prawego elementu.

| Operacja | Dane ramki `100900` |
| --- | --- |
| Obrót w lewo | `[103, -25, 0, 700, 700, 1200, 1200]` |
| Obrót w prawo | `[103, 25, 0, 700, 700, 1200, 1200]` |
| Zwolnienie po 300 ms lub ręcznym STOP | `[100, 0, 70, 700, 700, 1200, 1200]` |

Próba wymaga tej samej sesji pilota oraz potwierdzenia operatora co pozostałe przyciski. Dziennik pokazuje numer podkomendy i znak obrotu. Ręczny STOP, upływ czasu impulsu i zamknięcie sesji w trakcie impulsu używają ramki zwolnienia z prawego toru. Test na atrapie potwierdził oba znaki, zwolnienie po czasie i ręczny STOP. W pełnym zestawie uruchomiono 29 testów, 3 pominięto.

Nową wersję uruchomiono na `http://127.0.0.1:8769/`, żeby zachować dziennik poprzedniej wersji na porcie 8768. Podczas testu fizycznego z robotem może działać jedna sesja. Wynik obrotu `103` na naszym firmware czeka na obserwację operatora.

Próba z 7 grudnia około 08:53 trafiła do czynnej sesji starego panelu na porcie 8768. Jego dziennik pokazuje skręty starego toru i STOP. Panel 8769 był w stanie `idle` i miał pusty dziennik, więc ten pomiar nie sprawdził komendy `103`.

### Obserwacja po uruchomieniu komendy 103

Około 08:55 panel 8769 zarejestrował obie wartości `103`, `+25` i `-25`. Po każdej wysłał tę samą ramkę STOP `[100, 0, 70, 700, 700, 1200, 1200]`. Operator widział mały obrót w prawo po `+25` i uniesienie głowy po próbie w lewo. Z obserwacji nie da się ustalić, czy głowa ruszyła podczas komendy `103`, czy podczas ramki zwolnienia, która również przenosi ustawienie postawy.

Znaleziono diagnostykę w `SocketManager.onSocketWriteResponse` oraz konfigurator `LogUtils.initXLog`. Aplikacja potrafi zalogować kod i bajty ramki na Androidzie. Na danych testowych sprawdzono odczyt wyłącznie ramek ruchu `100` i `103`, także gdy bufor jest przygotowany przez Fluttera. Następny pomiar powinien objąć naciśnięcie i puszczenie działających strzałek w Hello Loona, aby odróżnić ramkę ruchu od ramki zwolnienia.

W powtórce około 09:02 operator zauważył lekki obrót w przeciwną stronę po lewej strzałce i uniesienie głowy po prawej. Dziennik ponownie pokazał `103/-25` i `103/+25` oraz tę samą ramkę STOP z kątem 70. Obserwacja uniesienia głowy zmieniła stronę względem próby z 08:55. Na tej podstawie nie można wiarygodnie przypisać ruchu głowy do znaku obrotu ani zamienić kierunków.

## Pomiar obu joysticków w „Wesołym wyścigu”

7 grudnia 2026 r., około 09:10, czas warszawski. Hello Loona miała otwartą sesję LAN na ekranie `ControlIntranetActivity`. Wykonano po jednym krótkim poziomym wychyleniu na stronę. Dane pochodzą z wpisów wysyłki `SocketManager.onSocketWriteResponse`. Operator potwierdził ruch głowy po użyciu prawego kontrolera i wskazał lewy joystick jako sterowanie podwoziem.

| Kontroler i gest | Dane w ramce `100900` | Ramka po puszczeniu |
| --- | --- | --- |
| Lewy joystick w lewo | `[100, prędkość, 181, 700, 700, 1200, 1200]` | `[100, 0, 0, 700, 700, 1200, 1200]` |
| Lewy joystick w prawo | `[100, prędkość, 0, 700, 700, 1200, 1200]` | `[100, 0, 0, 700, 700, 1200, 1200]` |
| Prawy kontroler głowy poziomo | `[103, wychylenie, 0, 700, 700, 1200, 1200]` z ujemnym wychyleniem po lewej i dodatnim po prawej | `[100, 0, 70, 700, 700, 1200, 1200]` |

| Kierunek lewego joysticka | Prędkości według czasu od pierwszej ramki |
| --- | --- |
| Lewo | 1 po 0 ms, 9 po 24 ms, 15 po 75 ms, 25 po 106 ms, 36 po 139 ms, 48 po 173 ms, STOP po 192 ms |
| Prawo | 1 po 0 ms, 5 po 30 ms, 11 po 64 ms, 20 po 95 ms, 29 po 130 ms, 42 po 164 ms, 56 po 201 ms, STOP po 202 ms |

Pierwsza wersja panelu wykorzystała te czasy i prędkości dla przycisków „Lewo” i „Prawo”. Przyciski testowe `103` zostały usunięte. Aktualne przebiegi opisano poniżej.

## Pochylenie przy skręcie

W próbie panelu o 09:17:51 Loona potwierdziła tryb `1000` i postawę `50000`. Panel wysłał prawy skręt z kątem `0`, prędkościami od `1` do `42` i pozycją `700, 700`, po czym wysłał STOP z tą samą pozycją. Operator widział uniesienie głowy zamiast skrętu.

Starsze wpisy z tej samej sesji Hello Loona rozstrzygają skąd wzięła się pozycja `700, 700`. Przed pierwszym użyciem prawego kontrolera, o 09:06:53–09:06:55, lewy joystick i jego STOP wysyłały `400, 400`. Po użyciu prawego kontrolera o 09:07:12 i 09:07:15 pozycja zmieniła się na `700, 700` i pozostała w późniejszych pomiarach lewego joysticka. W kodzie aplikacji `currentPitch` startuje od `40`, a poziomy gest prawego kontrolera nadpisuje go wartością `70`. `BaseSteerWheelViewModel.sendControlCommand` przenosi to ustawienie do obu pól pozycji po pomnożeniu przez 10.

W panelu przywrócono domyślne `400, 400` dla skrętu i STOP. Testy na atrapie sprawdziły pełne ramki i przerwanie obu sekwencji. W próbie z Windowsa o 09:21:49 dziennik potwierdził sześć ramek skrętu w prawo z pozycją `400, 400` oraz oddzielny STOP. W obu próbach Windowsa ostatni planowany krok `56` minął się z oknem przed STOP. W pomiarze Hello Loona ten krok wypadał 1 ms przed puszczeniem. Tryb pilota po STOP nadal wynosił `1000`.

Na prośbę operatora powtórzono próbę w tej samej sesji o 09:23:09–09:23:10. Panel wysłał prędkości `1, 5, 11, 20, 29, 42` z kątem `0` i pozycją `400, 400`, następnie osobny STOP po 211 ms. Po STOP robot nadal zgłaszał tryb `1000` i postawę `50000`.

Operator wykonał następnie własne próby po przywróceniu `400, 400`. Zauważył bardzo mały ruch, widział reakcję na lewą strzałkę i nie mógł ocenić prawej. W panelu wydłużono ostatni krok, korzystając z czasu od ostatniej próbki do puszczenia joysticka w logu aplikacji sprzed użycia kontrolera głowy. W lewo ostatni krok trwa 233 ms, co daje 406 ms od początku sekwencji do STOP. W prawo ostatni krok trwa 188 ms, co daje 389 ms od początku sekwencji do STOP. Kąty, prędkości i pochylenie pochodzą z wcześniejszych pomiarów. Ręczny STOP nadal przerywa ruch.

W próbie z wydłużonym skrętem w prawo o 09:25:53 panel wysłał cały przebieg, łącznie z krokiem `56`. Od początku do STOP upłynęło 401 ms, a od ostatniego kroku do STOP 185 ms. Po STOP połączenie nadal było aktywne w trybie `1000`.

## Odtworzenie pełnych gestów z aplikacji

Po wydłużeniu skrętu operator dalej widział ten sam kierunek podwozia dla obu strzałek. Dziennik panelu z 09:27:15–09:27:19 potwierdził użycie obu przycisków z kątami `0` i `181`. Same czasy i powrót do pochylenia `400, 400` nie rozwiązały problemu.

Obecny panel odtwarza próbki lewego joysticka z 09:06:53–09:06:55, sprzed użycia kontrolera głowy. Zachowuje zmienny kąt, zmienną prędkość, pochylenie `400, 400` oraz oddzielny STOP. Próbki i czasy zawiera [sterownik](../loona_robot/controller.py#L46-L57).

| Strzałka | Zakres kąta w zapisanym geście | Czas do STOP |
| --- | --- | ---: |
| Prawo | 36° przy starcie, 14° w ostatniej próbce | 702 ms |
| Lewo | 141° przy starcie, 174° w ostatniej próbce | 816 ms |

Odtwarzane gesty mają składową jazdy po łuku. Na atrapie sprawdzono wszystkie pola i czasy wysyłki, ręczny STOP oraz zamknięcie sesji w trakcie ruchu.

7 grudnia 2026 r. około 09:30 operator sprawdził oba kierunki w panelu 8769 i potwierdził skręt podwozia w prawo oraz w lewo. Dziennik tej sesji pokazał między innymi skierowaną w prawo sekwencję od 09:30:16.995 do osobnego STOP o 09:30:17.702 oraz lewą od 09:30:19.057 do STOP o 09:30:19.876. Sesja pozostała w trybie `1000`. Wynik dotyczy obu strzałek w panelu Windows.

## Stan, audio i gotowe akcje w panelu 8770

Wersja z 7 grudnia 2026 r. zachowuje sprawdzone skręty podwozia. Przy rozłączonym pilocie przycisk „Odczytaj stan” otwiera krótkie połączenie do odczytu. W aktywnej sesji stan baterii odświeża się co 15 sekund, kiedy robot nie wykonuje akcji. Przycisk odczytu odświeża również firmware i głośność. Panel pokazuje czas zapamiętanego odczytu oraz oddzielnie stan połączenia.

| Funkcja | Ustalenie |
| --- | --- |
| Bateria | Zapytanie `3`, procent w odpowiedzi. Odczyt był już wykonany na naszej Loonie. |
| Tryb i postawa | Zapytanie `4` zwraca tryb. `404 [40000]` i `404 [50000]` to osobne zdarzenia postawy. Stan ładowania wymaga osobnego mapowania. |
| Firmware | Zapytanie `8`; klient pokazuje wersję rozpoznaną w odpowiedzi. |
| Głośność | Odczyt `100600 [4]`; odpowiedź pochodzi z `RobotSystemInfoBean`, gdzie `volume` jest napisem liczbowym. Przycisk odczytu nie modyfikuje głośności. |
| Głowa | Prawy kontroler Hello Loona używa `100900 [103, wychylenie, …]`. Przypisanie i efekt pól opisuje pomiar obu joysticków powyżej. |
| Gotowa akcja | `100900 [102, act_index]`. Lokalny katalog `assets/photo/local_action.json` zawiera `21` („Zrób minę”) i `20` („Zawstydzenie”), po 5 s. Panel udostępnia obie akcje. Przy STOP wysyła `[102, 0]` do przerwania akcji i osobny STOP kół. Ścieżka `[102, 0]` pochodzi z powrotu do joysticka w `ControlIntranetActivity.steeringWheelAction`. |
| Pokaz talentów | `AppsFragment.enterDanceCommand` wysyła `100000 [0]`. Po odpowiedzi `100000 [1, 0]` metoda `enterDanceCommand2` wysyła model wybranego wariantu. Cztery kafelki w `AppsFragment.initClick` prowadzą do numerów `101`, `201`, `301` i `401`. Panel udostępnia te warianty pod ich numerami. `100000 [3]` służy do wyjścia z pokazu. Pokaz otwiera własny tryb ze stanu rozłączonego panelu. Nazwy i ruchy poszczególnych wariantów nadal wymagają potwierdzenia. [Opis pokazu talentów przez KEYi](https://keyirobot.com/blogs/loona-tutorials/loonas-v22-updates-experience-3x-faster-gpt-faster-replies-smoother-chats) |

„Otwórz audio i wideo” negocjuje WebRTC w istniejącej sesji pilota. Odsłuch odtwarza zdalną ścieżkę audio. „Przytrzymaj, aby mówić” wysyła mikrofon Windows do głośnika robota i wycisza odsłuch na czas nadawania. Puszczenie, utrata fokusu lub opuszczenie strony wyłącza mikrofon. Oferta używa początkowo ścieżki ciszy, tak jak osobny odbiornik kamery. Dostęp do osobnych kanałów fizycznych mikrofonów Loony pozostaje niepotwierdzony. Wcześniejsza mapa audio (archiwum lokalne) · Potwierdzony obraz (archiwum lokalne)

Historyczny panel R40 nasłuchiwał na `127.0.0.1:8770`. Dawne polecenie `py -B loona_pilot_panel.py --port 8770 --open-browser` dotyczyło tej wersji. Obecny panel uruchom według [README](../README_PL.md). Do połączenia z robotem używa się jednej sesji pilota naraz.

W tej rundzie operator był poza domem. Sprawdzono lokalny HTTP, 30 testów automatycznych i trzy pominięcia. Atrapy potwierdziły między innymi kolejność wejścia, wyboru i wyjścia z pokazu oraz brak wyboru przy odmowie robota. Dodatkowy test JavaScript sprawdził włączenie odsłuchu i zwolnienie mikrofonu, także po spóźnionej zgodzie przeglądarki. Nie przełączano tabletu, nie uruchamiano akcji ani pokazów i nie przesyłano dźwięku do fizycznej Loony.

### Potwierdzenie na fizycznej Loonie

7 grudnia 2026 r. operator wykonał własną próbę panelu 8770 i potwierdził działanie wszystkich jego przycisków i funkcji. Potwierdzenie obejmuje sterowanie podwoziem i STOP, odczyt stanu, obraz, odsłuch, nadawanie do głośnika, gotowe akcje i pokaz talentów. To wynik dla obecnej Loony i konfiguracji Windows.

Dziennik z 09:52–09:53 potwierdza wysłanie jazdy w przód i w tył oraz skrętów w obie strony, osobne ramki STOP, akcję `102/21` („Zrób minę”) oraz otwarcie i zamknięcie audio i wideo. Efekt fizyczny i tor audio pochodzą z obserwacji operatora. Potwierdzenie pokazu dotyczy funkcji panelu. Dokładne nazwy i przebieg poszczególnych wariantów `101`, `201`, `301` i `401` pozostają otwarte. [Zakres wydania samodzielnego](pr-samodzielna-loona.md)

### Samodzielna wersja na porcie 8771

Panel WWW korzysta z wersjonowanego API FastAPI i tego samego klienta LAN, mapy komend oraz sygnalizacji WebRTC co wersja pilotażowa. API zwraca statusy operacji, kolejność wpisów dziennika i wiek klatki. Przeglądarkę sprawdzono na symulowanej sesji w układzie komputerowym i mobilnym, w tym skręt z panelu oraz STOP klawiszem Escape. Potwierdzenie fizyczne ruchu, audio i pokazów pochodzi z panelu 8770. O 10:21 nowa wersja przyjęła żądanie odczytu stanu przez HTTP `202`, ale połączenie z Looną przekroczyło limit czasu. Operacja zakończyła się błędem, a panel pozostał rozłączony ze stanem napędu `unknown`. [Uruchomienie i dokumentacja API](../README.md)
