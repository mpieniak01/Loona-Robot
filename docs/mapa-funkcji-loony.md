# Loona — mapa funkcji aplikacji i API

Audyt z 7 grudnia 2026 r. obejmuje aplikację Hello Loona 3.0.1 (build 77, Android `com.keyitech.loona`), lokalny kod Loona-Robot i publiczną specyfikację społeczności. Tablet był dostępny przez ADB. Robot był wyłączony i ładował się. Mapa rozróżnia wcześniejsze pomiary na fizycznej Loonie, obserwacje interfejsu, analizę kodu APK i zakres obecnego API.

W `Ustawienia → Loona` aplikacja pokazała brak połączenia i nie wyświetliła ustawień urządzenia. Katalog w zakładce `Aplikacja` był dostępny. Nie uruchamiano gier, zdalnego sterowania ani poleceń robota.

## Co wnoszą odzyskane notatki

- Mapa R40 zachowuje pomiary dwóch joysticków, ramki puszczenia, zależność między pozycją głowy i jazdą oraz wyniki prób wcześniejszego pilota na fizycznym robocie. Pomiary uzupełniają analizę głowy i ramek puszczenia. Obowiązujące przypisanie kierunków jazdy określa bieżący kod Loona-Robot. W razie rozbieżności przyjmujemy mapowanie z kodu. [Mapa komend pilota R40](r40-mapa-komend-pilota.md)
- Opis wydania samodzielnego dokumentuje zakres odejścia od `project_loona`, kolejne etapy testów oraz udany odczyt baterii, firmware, głośności i trybu bez importu tamtego SDK. Adresy i porty w odzyskanych notatkach dotyczą opisanych w nich prób. Sposób uruchomienia samodzielnego pakietu i integracji z Venomem podaje aktualny README. [Opis wydania samodzielnego](pr-samodzielna-loona.md) · [README](../README.md)
- Nowsza analiza APK doprecyzowuje selektory i format zapisu głośności oraz jasności, niezależne wejścia dla obu uszu i zapis ustawień Vision. Efekty tych operacji na robocie mają osobne punkty weryfikacji poniżej.

## Ustawienia i tryb eco

| Funkcja | Dowód w aplikacji 3.0.1 | Stan Loona-Robot i zakres weryfikacji |
| --- | --- | --- |
| Głośnik robota | `SettingRobotAdapter.onStopTrackingTouch` wywołuje `sendSettingCommand(3, wartość, 2)`. Fabryka ustawień buduje polecenie `100600` z identyfikatorem `3` jako `int32` i wartością jako `int16`. Aplikacja zapisuje wartość po obsłudze odpowiedzi. | Czytamy `volume` (`0–100`) z informacji systemowych. Zapis, wyciszenie i odczyt po zmianie wymagają testu na robocie. |
| Jasność robota | Suwak `robot_brightness` używa `sendSettingCommand(2, wartość, 2)`. Komenda `100600` koduje identyfikator `2` jako `int32` i wartość jako `int16`. Aplikacja obsługuje odpowiedź ustawienia jasności. | **Robot, firmware `1.5.22`.** Zapis `100600 [2, 0]` otrzymał odpowiedź `100600` z selektorem `2` i czterema zerowymi bajtami. Ponowny odczyt `100600 [4]` zwrócił `brightness: "10"`. Operator zauważył przyciemnienie i ikonę regulacji jasności. Po przywróceniu `46` odczyt zwrócił `brightness: "46"`. Próba przebiegła w trybie `1000`. Sterowanie jasnością działa w lokalnym protokole. W lokalnej gałęzi panel i API udostępniają regulację w zakresie `10–100` przez `POST /brightness`. Zmianę potwierdza ponowny odczyt z Loony. |
| Odczyt ustawień | Ekran Loony wczytuje informacje poleceniem `100600 [4]`, bez wartości ustawienia. | Sterownik używa tej samej operacji. Wcześniejsza próba bez SDK odczytała m.in. `volume=23` przy firmware `1.5.22`. Odpowiedź LAN zawiera także `brightness` jako tekst liczbowy. Lokalne API udostępnia odczyt w `readings.brightness`. [Opis wydania samodzielnego](pr-samodzielna-loona.md) |
| Ekran i mimika | Ekran pokazuje mimikę. Aplikacja ma akcje i pokazy. Pozycja `face/master name` w specyfikacji społeczności nie stanowi dowodu, że ten identyfikator wybiera buźkę. | `make-a-face` uruchamia gotową akcję. Nie znaleziono osobnego ustawienia buźki, pauzy animacji ani jednoznacznego wyłączenia LCD. |
| Diody na uszach | W Hello Loona 3.0.1 **Aplikacja → Programowanie → Wykonaj** ma blok sterowania światłami obu uszu lub jednego wybranego ucha. Dostępne tryby to wyłączone, włączone, oddychanie i miganie. | Log potwierdził wysyłkę przez `101200`. Operator widział krótkie zgaśnięcie diod, po którym zaczęły migotać. W tej próbie stan wyłączenia się nie utrzymał. Brak zweryfikowanej bezpośredniej ramki LED w sesji pilota. |
| Uśpienie i ładowanie | R40 wiąże opcję snu z wariantem wyjścia z pilota `100900 [2, 3]` w kodzie APK. KEYi opisuje rozłączanie sieci podczas snu. | `404 [40000]` i `404 [50000]` sygnalizują postawę złożoną i wyprostowaną. Stan ładowania i dostępność przez LAN podczas uśpienia wymagają osobnego sprawdzenia. [Mapa R40](r40-mapa-komend-pilota.md) |

Eco w Venomie ma utrzymać połączenie z Looną, odczyt stanu, możliwość zatrzymania i dostępne czujniki bezpieczeństwa. Zakres funkcji obejmuje przygaszenie LCD, wygaszenie mimiki i diod, ograniczenie ekspresji oraz cichszą pracę, w miarę potwierdzania poleceń. Przy zmianie ustawień trzeba odczytać bieżące wartości i sprawdzić, czy da się je przywrócić. Fabryczny sen jest osobnym stanem.

## Pozycja, ruch i czujniki

| Funkcja | Dowód i stan wdrożenia |
| --- | --- |
| Lewe i prawe ucho | **APK.** Dwa niezależne `ArcSeekBarEar` zmieniają `leftEar` i `rightEar` w zakresie `600–2400`. Oba wracają w aplikacji do `1200` po puszczeniu. Na testowanej Loonie operator widział przy `1200/1200` oba uszy równo położone do tyłu. Przy `1800` na kanale `right-ear` operator zaobserwował ustawienie prawego ucha pionowo. Po zmianie prawego kanału na `2100` ucho wysunęło się do przodu w pozycji „byka”. Lewe ucho w obu tych próbach pozostawało na `1200`. Dokładne wartości położeń pionowego i przedniego dla lewego ucha pozostają do potwierdzenia. **Loona-Robot.** Suwaki w panelu utrzymują zadaną pozycję do kolejnej zmiany. Jazda i STOP zachowują ostatnie wysłane pozycje uszu. Podczas próby na fizycznej Loonie wysłano dla każdego ucha osobno `1500 → 1200 → 900 → 1200`. Dziennik i test ramek potwierdzają, że pozycja drugiego ucha pozostała `1200`, a kół `0`. W osobnych próbach w tej samej sesji operator potwierdził ruch obu uszu po zadaniu `1800` kolejno dla każdego kanału. `left-ear` poruszył lewym uchem Loony, po prawej stronie osoby patrzącej od przodu. `right-ear` poruszył prawym uchem Loony, po lewej stronie osoby patrzącej od przodu. |
| Głowa w poziomie | W „Wesołym wyścigu” prawy kontroler `ControlIntranetActivity` wysyłał `100900 [103, wychylenie, 0, leftWaist, rightWaist, leftEar, rightEar]`. Wychylenie ma znak ujemny w lewo i dodatni w prawo. Po puszczeniu zapisano `100900 [100, 0, 70, 700, 700, 1200, 1200]`. Operator potwierdził ruch głowy. Wcześniejsze próby przypisania `103` do skrętów podwozia nie pozwoliły jednoznacznie przypisać efektu do ramki ruchu lub puszczenia. [Pomiar joysticków](r40-mapa-komend-pilota.md#pomiar-obu-joysticków-w-wesołym-wyścigu) |
| Głowa w pionie i pozycja przy jeździe | **APK.** Przyciski góra/dół w ekranie LAN używają `currentPitch` od `10` do `130` i pozycji wyjściowej `40`. Po przemnożeniu przez `10` obie wartości `leftWaist` i `rightWaist` mają zakres `100–1300`, z pozycją wyjściową `400`. Prawy joystick używa węższego zakresu `400–1000`. **Robot.** Na `8780` przeszedłem stopniowo przez oba krańce przy zerowej prędkości kół. Podgląd pokazał ruch w obie strony i powrót po `400`. Powyżej ok. `1100` nie udało się rozróżnić kolejnych pozycji z obrazu kamery. `1300` to limit nastawy z APK. **Loona-Robot.** Suwak udostępnia cały zakres nastawy. Szybkie akcje dalej ustawiają `700` i `400`. Stara próba `700/700` zamiast skrętu jest zapisana w R40. Jazda i STOP zachowują ostatnie wysłane pochylenie. Początkowa para to `400, 400`. [Pochylenie przy skręcie](r40-mapa-komend-pilota.md#pochylenie-przy-skręcie) |
| Jazda i STOP | Bieżące mapowanie API to przód `forward` → `forward-stop`, tył `backward` → `backward-stop`, lewo `left` → `opposite-turn-stop`, prawo `right` → `turn-stop`. Kontroler wykonuje skręty według profili przypisanych w kodzie. API raportuje wysłanie STOP i udostępnia akcję `stand`. Brak publicznego odczytu rzeczywistej prędkości, odometrii i pozycji aktuatorów. [Mapowanie API](../loona_robot/http/router.py) · [profile skrętów](../loona_robot/controller.py) |
| Vision i przeszkody | `LoonaVisionViewModel` wysyła `100600` z selektorem `18` i ustawieniami `image_text` oraz `image_text_chat`. To osobna funkcja od bloków percepcji przeszkód, ludzi, twarzy i gestów. Nie znaleziono w tym selektorze odczytu odległości ani mapy głębi ToF. |
| ToF, IMU i dotyk | KEYi potwierdza obecność ToF, akcelerometru, żyroskopu i czujnika dotyku. Dokument społeczności identyfikuje osobny tryb IMU `100300`. Brak potwierdzonego formatu bieżących odczytów, zdarzeń przeszkód i publicznego wyjścia tych danych w Loona-Robot. |
| Kamera i audio | Loona-Robot udostępnia podgląd i rozmowę przez WebRTC oraz pomocnicze klatki JPEG. Operator potwierdził obraz, odsłuch z robota i nadawanie na jego głośnik w poprzednim panelu. Odsłuch w panelu steruje lokalnym odtwarzaniem. Dostęp do osobnych kanałów mikrofonów Loony nadal jest niepotwierdzony. [Wynik próby na robocie](r40-mapa-komend-pilota.md#potwierdzenie-na-fizycznej-loonie) |
| Dokowanie i poziom baterii | Repo czyta procent baterii. Specyfikacja społeczności wymienia operacje dotyczące ładowania i trasy do stacji. Brakuje zweryfikowanego kontraktu stanu ładowania, dokowania i samodzielnego powrotu do bazy w naszym API. |

### Odczyt w aktywnym pilocie z kamerą · 7 grudnia 2026

Na firmware `1.5.22` odświeżenie stanu o `22:48:54` potwierdziło baterię 2%, tryb `1000`, postawę `50000`, wersję, głośność i jasność. W 24 próbkach działała ta sama sesja WebRTC, a najstarsza zaobserwowana klatka miała 176 ms. Próba nie wysyłała poleceń ruchu i nie zmieniała trybu.

Sterownik w tym trybie nie udostępnia odczytu ToF, dotyku, IMU ani prędkości kół. Obsługa pilota w `ControlIntranetActivity.commandControlResult` rozpoznaje `404 [40000]` jako wspólne zdarzenie przewrócenia lub podniesienia i `404 [50000]` jako powrót do prawidłowej postawy. Nie stymulowano czujników podczas próby. Brak danych w API nie rozstrzyga, czy firmware wysyła dodatkowe ramki, których sterownik jeszcze nie dekoduje.

## Figury, pokazy i katalog aplikacji

- Pilot Loona-Robot ma `make-a-face` (`100900 [102, 21]`) i `shy` (`100900 [102, 20]`). R40 dokumentuje przerwanie akcji przez `[102, 0]` oraz osobny STOP kół. Pokazy używają `100000` i wariantów `101`, `201`, `301`, `401`. Kliknięcie przy zamkniętym pilocie otwiera połączenie TLS, autoryzuje konto i wysyła żądanie wejścia w pokaz. Aktualne próby `101` i `201` na `8780` zakończyły się brakiem odpowiedzi na wejście. W żadnej z nich klient nie wysłał numeru wariantu. Wcześniejsza notatka operatora dotyczy poprzedniej wersji pilota. Przypisanie tych numerów do kategorii „Śpiewaj”, „Taniec”, „Beatbox” i „Pokaz” nadal jest otwarte. [Mapa akcji i pokazów](r40-mapa-komend-pilota.md#stan-audio-i-gotowe-akcje-w-panelu-8770)
- W zakładce `Aplikacja` są widoczne „Wesoły wyścig” i „Zdalne sterowanie”, gry z piłką, corrida, gra w łapki i pościg za laserem. Pierwsze zapisane sekwencje skrętów z Wesołego wyścigu są już w kontrolerze Loona-Robot.
- Katalog zawiera też gry AR (gotowanie, magia, proca, przepowiednie i rekwizyty), minigry (automat, łowienie ryb, gra w kubki i uderzanie kreta) oraz `Programowanie`. Sekcje Czat AI i Rozwój są dostępne w nawigacji. Sama obecność w katalogu nie oznacza obsługi w lokalnym API.

## Programowanie Blockly i diody uszu

[Katalog bloków Blockly i ich parametrów](mapa-blokow-loony.md).

- Blok `implement_ear_light` w zasobie `assets/graphicalprogram/bac.zip` wywołuje `module_obj.execute_ear_status(ucho, stan)`. Identyfikatory uszu to `0` oba, `1` lewe i `2` prawe. Stany to `0` wyłączone, `1` włączone, `2` oddychanie oraz `3` miganie. Dotyczy diod. `execute_ear_angle` odpowiada za ruch mechaniczny.
- W instalacji Hello Loona 3.0.1 build 77 nie ma flagi `DEBUGGABLE`. Do pomiaru użyto wbudowanego logowania wysyłek `SocketManager.onSocketWriteResponse` i wyłączono je po próbie. W edytorze wykonano dwa programy, każdy z jednym blokiem dla obu uszu. Zapis wysyłki dla obu wariantów pokazał `101200 [1]` oraz `101200` z `int32 LE(3)` i JSON z polem `url`. Kod Androida przewiduje `101200 [2]` do wyjścia z trybu programowania.
- `GraphicalProgramActivity` kompresuje program i uruchamia serwer pliku. Zarejestrowany adres HTTP wskazywał tablet, z portem `23031` w tej próbie. Ramka `101200/3` przekazuje adres archiwum. Nazwy funkcji Blockly występują w kodzie programu udostępnianego robotowi. W logu widać wysyłkę do robota i powrót edytora do stanu gotowego. Operator widział, że obie diody na chwilę zgasły, a następnie migotały. W tej próbie uruchomiono kolejno program wyłączający i włączający, a następnie przywrócono Web Pilot. Nie ustalono, przy którym przejściu zaczęło się migotanie ani czy samo zakończenie programu wyłączającego przywraca światło.
- Generator zawiera również prymitywy odczytu położenia głowy i uszu, odległości od przeszkody, wykrywania twarzy i gestów oraz odtwarzania dźwięku, animacji i SVG. Obecność bloku potwierdza funkcję w edytorze. Bezpośrednie ramki, format wyników i działanie tych funkcji w sesji pilota wymagają osobnego śladu.

**Próba równoległa, 7 grudnia 2026 r., 20:16.** Web Pilot na porcie 8780 miał aktywny tryb `1000` i otwarty podgląd. Na tablecie wybrano „Wykonaj” dla programu zawierającego jeden blok „Ustaw Dwoje uszu stan światła na Wyłączone”, bez bloków ruchu. Aplikacja szukała robota, a po czasie zgłosiła „Nie znaleziono Loony”. Brak potwierdzenia wysłania `101200` lub wykonania programu. Przez 12 s wszystkie 80 próbek pokazały tryb `1000` i tę samą sesję wideo. Maksymalny wiek ostatniej klatki w próbkach wyniósł 95 ms. Pilot i obraz pozostawały aktywne także po komunikacie tabletu. Wynik dotyczy próby uruchomienia z drugiego klienta. Odpowiedź na `101200` wysłane przez aktywne połączenie pilota nadal pozostaje do sprawdzenia.

**Próba sekwencyjna, 7 grudnia 2026 r., 20:24.** Po potwierdzonym zamknięciu Web Pilota na tablecie wybrano „Wykonaj” dla jednego bloku gaszącego obie diody. Edytor przez kilkanaście sekund pokazywał szukanie robota, po czym wrócił do planszy. Bez potwierdzenia wysłania `101200`, trybu programowania ani fizycznego zgaśnięcia diod. Pierwsze dwie próby wznowienia Web Pilota zakończyły się rozłączeniem przy nawiązywaniu połączenia. Kolejna przywróciła tryb `1000`, a ponownie otwarty podgląd dostarczał klatki. Ostatni pomiar baterii po powrocie wyniósł 21%.

### Pakiet uruchomieniowy Blockly

Ślad `LogCat` na tablecie zawiera dwa wcześniejsze wykonania bloku LED. Dla każdego zarejestrowano wysyłkę podkomend `1` i `3` oraz odpowiedzi o typach `1`, `3`, `2`. W obu próbach kod Pythona zapisany w tym samym śladzie odpowiada nazwie wysłanego ZIP-a. Poniższe warunki odpowiedzi pochodzą z `GraphicalProgramActivity.commandResult` w Hello Loona 3.0.1, build 77.

| Etap | Ramka lub zdarzenie | Interpretacja |
| --- | --- | --- |
| Wejście w tryb programowania | TX `101200 [1]`, RX `101200 [1, 0]` | Aplikacja czeka maksymalnie 5 s na wejście. Dopiero drugi `int32` równy `0` pozwala wysłać adres paczki. |
| Przekazanie adresu paczki | TX `101200`, `int32 LE(3)` + JSON UTF-8 `{"url":"http://192.0.2.10:23031/down/downloadFile?fileName=3abecddf09b3d95a16eaf29264da03ec8502ce87.zip"}` | Adres przykładowy. Tablet używa adresu LAN, pod którym robot może pobrać ZIP metodą HTTP GET. W Androidzie znak `=` może być zapisany w JSON jako `\u003d`. |
| Potwierdzenie | RX `101200 [3, 0]` | Edytor przechodzi w stan wykonywania. Inna wartość uruchamia komunikat o błędzie pobierania. Oczekiwanie aplikacji wynosi 20 s. |
| Zakończenie lub przerwanie | RX `101200` z typem `2`. Ręczne przerwanie używa TX `101200 [2]`. | Odbierana ramka może zawierać JSON z polem `error` po identyfikatorze typu. |

Android układa `graphical.py` oraz ewentualne pliki dźwiękowe lub graficzne w korzeniu archiwum. Podczas podglądu usuwa z paczki robocze `graphical.json`. Dla bloku LED jedynym wpisem jest `graphical.py` w UTF-8.

```python
# coding=utf-8
import module
def start():
  module_obj = module.Module()
  module_obj.execute_ear_status(0,0)
```

Nazwa pliku z apkowego adresu to SHA-1 tekstu `graphical.py` odczytanego bez separatorów wierszy, z rozszerzeniem `.zip`. Dla diod wyłączonych wychodzi `3abecddf09b3d95a16eaf29264da03ec8502ce87.zip`, dla włączonych `2291cb9e83f0bf164e1ac1bcf127d39e498c9461.zip`. Lokalna próba porównała bajt w bajt ciała obu historycznych ramek TX i sprawdziła poprawność odtworzonego archiwum. Nagłówek nadaje istniejące `loona_robot.protocol.encode_frame`.

Sterownik Loona-Robot obsługuje tę sekwencję w aktywnym połączeniu TLS pilota. `POST /api/v1/blockly/ear-lights` przyjmuje `{"enabled":false}` lub `{"enabled":true}`. Moduł Venom montuje tę samą trasę pod własnym prefiksem. Odpowiedź HTTP `202` zawiera identyfikator operacji. Po `confirmed` robot przyjął paczkę, po `completed` zgłosił zakończenie programu. Potwierdzenie trwałego zgaśnięcia diod i zachowania wideo wymaga próby na robocie. Archiwum jest udostępniane chwilowo na adresie używanym przez połączenie pilota. Robot musi mieć dostęp do tego adresu również wtedy, gdy klient działa w WSL. Ubuntu-Venom działa w trybie NAT. Jego adres widoczny z sesji wychodzącej należy do podsieci WSL, więc robot w LAN wymaga osiągalnej ścieżki powrotnej do serwera ZIP. Trasa API została sprawdzona w Venomie. Dostępność pobrania z LAN pozostaje do rozwiązania przed próbą sprzętową z WSL.

**Próba połączenia z ekranu głównego, 7 grudnia 2026 r., 20:34.** Po zwolnieniu Web Pilota tablet nie potwierdził połączenia i nie wysłano nowego programu. Web Pilot i obraz przywrócono. Dane o transmisji powyżej pochodzą z odczytanego śladu wcześniejszych prób, a nie z tej próby połączenia.

**Próba z tego samego połączenia pilota**, 2026-12-07 21:53. Loona po naładowaniu zgłaszała 52% baterii. Po zamknięciu aplikacji na tablecie Web Pilot otworzył tryb 1000 i obraz. Sterownik z lokalnego commita 3168844 wysłał 101200 [1] przy otwartym pilocie. Robot przez 5 s nie odesłał odpowiedzi na wejście. Sterownik wysłał 101200 [2] do zakończenia ewentualnego przejścia. Nie wysłał 101200 [3] ani adresu ZIP-a, więc wykonania programu LED nie potwierdzono. We wszystkich 105 próbkach ten sam podgląd dostarczał klatki, maksymalny zmierzony wiek klatki wyniósł 163 ms, a panel nadal zgłaszał tryb 1000. Sterownik nie wysłał komend ruchu i nie otwierał ponownie pilota.

**Przełączenie trybu na jednym TLS**, 2026-12-07 22:02. W dwóch próbach Loona potwierdziła wyjście z pilota po 100900 [2,0], zgłosiła tryby 1 i 3000 i przyjęła wejście 101200 [1,0]. Po wysłaniu URL jedynego programu gaszącego obie diody robot pobrał ZIP metodą GET, lecz zwrócił 101200 [3,1]. Pierwsza próba ujawniła odpowiedzi 501 na HEAD. Po lokalnej poprawce HEAD i GET zwracały 200, ale kod 3,1 pozostał. Nie potwierdzono wykonania bloku ani zgaśnięcia diod. Wyjście z Blockly i powrót pilota 1000 odbyły się na tym samym TLS, bez ramek ruchu. Po ponowieniu Loona zgłosiła tryb 1000 po około 5,3 s od rozpoczęcia próby. Przejście przerwało dotychczasowe WebRTC. Drugą próbę zakończono ponownym otwarciem podglądu na tym samym TLS i potwierdzono świeże klatki. Oryginalny DownController dokłada ETag z MD5 archiwum, Content-Disposition z nazwą oraz Accept-Ranges i obsługę pobierania części pliku. Zgodność tych elementów pozostaje do sprawdzenia. Poprawkę HEAD zapisano lokalnie w commicie a73eba8.

**Blockly po odwzorowaniu pobierania ZIP-a**, 2026-12-07 22:09. Serwer podaje ETag z MD5 archiwum, nazwę w Content-Disposition i Accept-Ranges. Obsługuje HEAD, GET i zakres pojedynczy w konwencji klienta Hello Loona. W obu próbach robot użył HEAD i GET bez nagłówka Range, po czym potwierdził przyjęcie paczki 101200 [3,0] i zakończenie jednego bloku gaszącego obie diody 101200/2. Sekwencja od 100900 [2,0] przez tryb 3000 do ponownego 1000 przebiegła na tym samym TLS i bez ramek ruchu. Powrót do 1000 zajął około 6 s. W każdej próbie przełączenie zatrzymało poprzedni obraz. Nowa sesja WebRTC na tym samym TLS ponownie dostarczała klatki. Odpowiedź protokołu potwierdza wykonanie programu. Obserwacja operatora potwierdziła, że zgaszenie trwało tylko podczas programu. Po powrocie do pilota Loona przywróciła wcześniejsze ustawienia. Zgodność zakresów sprawdzono lokalnie, ponieważ w wykonanych próbach robot pobierał cały plik. Kod pobierania zapisano lokalnie w commicie 328be0d.

**Obserwacja operatora po udanej próbie.** W trakcie programu diody uszu zgasły. Loona wydała dźwięk i pokazała na ekranie zielony znak ✓, po czym wróciła do pilota. Operator potwierdził, że po wykonaniu programu Loona wróciła do poprzednich ustawień. Zgaszenie diod nie utrzymało się po powrocie do pilota.

### Tryby 2000 i 4000

- **4000 · kalibracja IMU.** W Hello Loona 3.0.1 `MonitorDeviceUtils` zapisuje kod trybu z odpowiedzi `4` w `SocketManager.BRAIN_MODEL`. `RobotIMUCalibrationViewModel` interpretuje zdarzenia `404` z kodami `4001`, `4002`, `4003` i `4008` jako wyniki kalibracji, gdy `BRAIN_MODEL == 4000`. Ekran kalibracji obsługuje również odpowiedź `100300`. To ustalenie z kodu aplikacji bez fizycznej próby na naszej Loonie.
- **2000 · znaczenie trybu nieustalone.** W analizowanej wersji `SocketManager` wpisuje `2000` jako kod diagnostyczny błędu połączenia. W zweryfikowanym logu nie znaleziono odpowiedzi `4` zgłaszającej tryb `2000`. Kod `404 [40000]` oznacza osobne zdarzenie postawy złożonej.

## Ramki LAN i interpretacja odpowiedzi

Zapis `komenda [pola]` opisuje ramkę wewnątrz sesji TLS. Nagłówek to `uint32 LE długość` i `uint32 LE komenda`, po czym następują dane. Długość wynosi `4 + liczba bajtów danych`. Pola liczbowe w nawiasach są `int32 LE`, o ile w tabeli nie podano innego typu. Dekoder składa ramki z kolejnych odczytów TLS i może zwrócić kilka ramek z jednego odczytu. Do powiązania odpowiedzi trzeba użyć kodu i właściwej podkomendy lub selektora. [Kod ramki i dekodera](../loona_robot/protocol.py)

### Obsługa w sterowniku

| Operacja | Co wysłać | Co odczytać i jaki mamy dowód |
| --- | --- | --- |
| Autoryzacja i heartbeat | `1` z JSON UTF-8 z polami `id`, `host`, `guide`. W trakcie sesji `2` bez danych jako heartbeat. | **Robot.** Odpowiedź `1` z JSON zawierającym `res: true` oznacza autoryzację. |
| Wejście i wyjście z pilota | Otwarcie `100900 [1]`. W razie potrzeby odczyt trybu `4` bez danych. Normalne wyjście `100900 [2, 0]`. | **Robot.** Otwarcie wymaga `100900 [1, 0]` i trybu `1000`. Po wyjściu sprawdzamy stan sesji i ewentualny nowy odczyt trybu. |
| Bateria, tryb, wersja | `3`, `4`, `8`, każda bez danych. | **Robot.** Odpowiedzi o tych samych kodach. Bateria to `uint16 LE` z pierwszych 2 bajtów, tryb to `int32 LE` z pierwszych 4, wersję sterownik rozpoznaje z treści odpowiedzi `8`. |
| Głośność i informacje systemowe | `100600 [4]`. | **Robot.** `100600` z prefiksem `04 00 00 00` i obiektem JSON UTF-8. Pole `volume` jest tekstem liczbowym, np. `"23"`. |
| Postawa i wstawanie | Po sygnale `404 [40000]` obecny pilot może wysłać `100900 [104, 1]`. Anulowanie wstawania wysyła `[104, 2]`. | **Kod i pomiar postawy.** `404 [50000]` sygnalizuje wyprostowanie i jest warunkiem, po którym sterownik potwierdza wstanie. Fizyczny efekt samego przycisku wstawania wymaga próby, gdy pojawi się stan `40000`. |
| Jazda i STOP | `100900 [100, prędkość, kąt, leftWaist, rightWaist, leftEar, rightEar]`. STOP zeruje prędkość i kąt jazdy, zachowując ostatnie wysłane pozycje głowy i uszu. Przy nastawach początkowych ramka ma postać `[100, 0, 0, 400, 400, 1200, 1200]`. Mapowanie czterech kierunków i profile bierze się z bieżącego routera i kontrolera opisanych wyżej. | **Robot.** Jazdę i zatrzymanie potwierdza obserwacja operatora. Status wysłania STOP rejestruje zapis ramki do sesji. |
| Obraz i audio | `100900 [6, 0]`, potem `100900` z `int32(3)` i JSON z `session_type: 0` oraz `session_id`. SDP i ICE idą przez `int32(5)` + JSON. Zamknięcie to podkomenda `3` z `session_type: 2`. | **Robot.** Szukaj podkomendy `3` z `session_type: 1`, `result: true` i zgodnym identyfikatorem, jeśli robot go zwróci. Obraz i dźwięk przychodzą w ścieżkach WebRTC. |
| Miny i pokazy | Mina `100900 [102, 21]`, zawstydzenie `[102, 20]`, przerwanie `[102, 0]` plus STOP kół. Po połączeniu i autoryzacji żądanie wejścia w pokaz to `100000 [0]`. Dopiero po `100000 [1, 0]` klient wysyła `100000 [wariant]`. Przyjęcie wariantu to `[wariant, 0]`, wyjście `[3]`. | **Robot.** Miny działają. **APK i kod.** Znana jest sekwencja pokazu. W aktualnych próbach robot nie zwrócił oczekiwanego `[1, 0]`. |

[Odczyt i sterowanie LAN](../loona_robot/transport.py) · [sygnalizacja WebRTC](../loona_robot/media_protocol.py) · [obsługa akcji i pokazów](../loona_robot/controller.py) · [wcześniejsze próby na robocie](r40-mapa-komend-pilota.md#potwierdzenie-na-fizycznej-loonie)

### Ramki do potwierdzenia na urządzeniu

| Operacja | Co ustalono o wysyłce | Co trzeba odebrać lub zaobserwować |
| --- | --- | --- |
| Zapis głośności | **APK.** `100600` z danymi `int32 LE(3) + int16 LE(wartość)`. | Zarejestruj odpowiedź na zapis, potem wyślij `100600 [4]` i porównaj `volume` z wartością zadaną. Odczyt głośności już działa na robocie. Kod sukcesu zapisu wymaga pomiaru. |
| Jasność | **APK i robot.** `100600` z danymi `int32 LE(2) + int16 LE(wartość)`. | Odpowiedź na zapis `0` zawierała selektor `2` i 4 bajty zerowe. Odczyt `100600 [4]` zwrócił `brightness` równe `10`, po czym operator widział przyciemnienie i ikonę regulacji. Po próbie przywrócono `46`. Osobna komenda wygaszenia LCD pozostaje niepotwierdzona. |
| Głowa w poziomie | **Pomiar na robocie.** Prawy joystick wysłał `100900 [103, wychylenie, 0, leftWaist, rightWaist, leftEar, rightEar]`. W jednym pomiarze puszczenie dało `[100, 0, 70, 700, 700, 1200, 1200]`. | Operator potwierdził ruch głowy. Brak zweryfikowanego odczytu jej aktualnej pozycji. Zapisana ramka puszczenia dotyczy stanu w tej próbie. |
| Głowa w pionie i oba uszy | `100900 [100, 0, 0, leftWaist, rightWaist, leftEar, rightEar]`. Przykład tylko dla lewego ucha `100900 [100, 0, 0, 400, 400, 1500, 1200]`. | `POST /pose` przyjmuje `axis` (`head`, `left-ear`, `right-ear`), `position` i `operator_ready: true`. `completed` potwierdza wysłanie. `GET /status` zwraca `pose` z zadanymi pozycjami w aktywnej sesji. Brak odczytu położenia z silników. |
| Vision, czujniki, ładowanie i sen | **APK.** Ustawienie Vision używa `100600` z selektorem `18` i JSON. Wariant wyjścia `100900 [2, 3]` jest powiązany z opcją snu. | Brak zweryfikowanego formatu danych ToF, IMU, dotyku i stanu ładowania. Uśpienie wymaga pomiaru dostępności po LAN i powrotu do sesji. |

Przykładowe bajty przed szyfrowaniem TLS:

```text
100900 [1]        08 00 00 00 24 8a 01 00 01 00 00 00
100600 [4]        08 00 00 00 f8 88 01 00 04 00 00 00
100600 zapis 24   0a 00 00 00 f8 88 01 00 03 00 00 00 18 00
```

Ostatni przykład pokazuje kodowanie wartości, której zapisu na robocie jeszcze nie potwierdzono.

## Weryfikacja po włączeniu robota

[Pakiet prób Loony](proby-loony.md) opisuje pomiary nowych funkcji w Hello Loona oraz dane, które trzeba zebrać, zanim dodamy polecenia do pilota.

## Źródła

- [Opis lokalnego protokołu project_loona](https://github.com/EldoonNemar/project_loona/blob/master/docs/PROTOCOL.md). Wykorzystany jako źródło dokumentacyjne.
- [Sterownik ruchu i telemetrii](../loona_robot/transport.py) · [kontroler](../loona_robot/controller.py) · [router API](../loona_robot/http/router.py).
- [Specyfikacja sprzętu KEYi](https://keyirobot.com/en-gb/loona-petbot-app) · [opis snu i ładowania](https://keyirobot.com/blogs/loona-tutorials/loona-robot-interaction-guide-modes-functions-and-troubleshooting) · [Wi-Fi podczas snu](https://keyirobot.com/blogs/loona-tutorials/how-to-connect-loona-to-the-network-loona-wi-fi-app-connection-and-troubleshooting-guide).
- [Odzyskany opis wydania samodzielnego](pr-samodzielna-loona.md) · [odzyskana mapa R40 z pomiarami](r40-mapa-komend-pilota.md).
