# PR-y dla samodzielnej Loony i modułu Venoma

7 grudnia 2026 r.

Punktem odniesienia jest działający panel Windows na porcie 8770. Operator potwierdził przyciski i funkcje na fizycznej Loonie. Osobne repozytorium da właścicielom robota lokalne API i panel WWW do uruchomienia bez Venoma. Dla naszego środowiska priorytetem jest natywny moduł Loony w Venomie. Obie aplikacje korzystają z jednej usługi Loony. Wynik próby (archiwum lokalne)

## PR 1 · Wspólna usługa Loony i kontrakt API

**Cel**
W samodzielnym repozytorium Loony wydzielić usługę ze sprawdzonego klienta LAN, pilota i sygnalizacji WebRTC. Oba panele będą używały tego samego kodu protokołu, mapy komend, stanu sesji i STOP.

| Zadanie | Wynik do oddania |
| --- | --- |
| Wydzielić klienta i sesję robota | Wspólny backend dla CLI i panelu. Jedna aktywna sesja z urządzeniem. Odczyt stanu działa również bez wejścia w tryb pilota. Backend utrzymuje połączenie po STOP i zwalnia je oddzielną operacją. |
| Opisać kontrakt API | Wersjonowane ścieżki pod `/api/v1`, opis OpenAPI i przykłady wywołań. Nazwane polecenia i warianty, z walidacją trybu, postawy i parametrów. Asynchroniczne akcje zwracają identyfikator i rozróżniają zlecenie, wysyłkę, odpowiedź robota i błąd. |
| Przenieść sprawdzony pilot | Przód, tył, oba skręty ze zmiennym kątem i prędkością, „Wstań” i osobny STOP. Obie akcje `20` i `21` oraz cztery warianty pokazu `101`, `201`, `301` i `401`. Pokaz korzysta z osobnego trybu robota. STOP wyprzedza kolejkowane ruchy, a wznowienie połączenia wymaga nowego polecenia ruchu. |
| Udostępnić media | Jeden przebieg sygnalizacji WebRTC dla obrazu i audio, ze stanem i czasem ostatniej klatki. Oprzeć źródło klatek dla analizy na istniejącym odbiorniku MJPEG. Udostępnić ponowne otwarcie mediów w działającej sesji pilota. |

### Proponowany kontrakt API

| Operacja | Ścieżki |
| --- | --- |
| Odczyt | `GET /api/v1/status`, `POST /api/v1/status/refresh`, `GET /api/v1/capabilities` |
| Pilot | `POST /api/v1/pilot`, `DELETE /api/v1/pilot` |
| Ruch i akcje | `POST /api/v1/movements`, `POST /api/v1/actions`, `POST /api/v1/shows`, `POST /api/v1/stop` |
| Wyniki poleceń | `GET /api/v1/operations/{id}` i uporządkowany dziennik w `GET /api/v1/events` |
| Media | `POST /api/v1/media`, `GET /api/v1/media/{id}/status`, `DELETE /api/v1/media/{id}` i sygnalizacja WebRTC przypisana do identyfikatora mediów. Uzgodnić źródło świeżych klatek dla klientów analizujących obraz, korzystając z istniejącego odbiornika MJPEG. |

Domyślny dostęp jest lokalny przez `127.0.0.1`. Zmiana trybu i utrata połączenia kończą bieżące zlecenia. API zwraca nieznany stan napędu, gdy po utracie łączności nie da się potwierdzić wysłania STOP. Zamknięcie pilota może przywrócić autonomię robota.

### Kryteria odbioru

- Usługa uruchamia się z czystego checkoutu według instrukcji. Udokumentowany przykład HTTP odczytuje stan.
- Testy kontraktu sprawdzają odrzucanie poleceń w niewłaściwym trybie, priorytet STOP, przerwanie akcji i pokazu oraz brak wznowienia starego ruchu po ponownym połączeniu.
- Próba na Loonie porównuje usługę z prototypem 8770. Obejmuje oba skręty, jazdę, STOP w tej samej sesji, gotową akcję, uruchomienie i przerwanie pokazu oraz obraz z odsłuchem i nadawaniem.

## PR 2A · Samodzielne wydanie repozytorium Loony

- Wydać usługę z PR 1 wraz z lekkim panelem WWW zgodnym z prototypem 8770. Użytkownik dostaje jedno polecenie uruchomienia, przykładową konfigurację, dokumentację API i opis podłączenia robota. Dane konta i poświadczenia pozostają w konfiguracji lokalnej. Licencję i warunki dystrybucji zależności sprawdzamy przed publikacją.
- Panel zawiera jazdę i STOP, odczyt stanu, gotowe akcje, pokazy, obraz na żywo oraz dwukierunkowe audio. Pokazuje utratę obrazu i umożliwia wznowienie. Mikrofon kończy nadawanie po puszczeniu kontrolki lub opuszczeniu widoku.
- Odbiór obejmuje instalację na Windowsie według instrukcji i dostęp do tych samych funkcji przez WWW i API w środowisku bez Venoma oraz bez tabletu.

### Odbiór lokalnej kopii wydania

- Repo wydania znajduje się w `.release/loona-robot`. Pierwszy commit `d7198ac` obejmuje API, panel, instrukcje PL i EN, MIT dla własnego kodu oraz testy i CI. ZIP `.release/loona-robot-source.zip` zawiera 26 plików z tego commitu. `project_loona` jest instalowane oddzielnie.
- Na Windowsie sprawdzono instalację pakietów, uruchomienie panelu ze świeżą konfiguracją i odpowiedź `/openapi.json`. Bez SDK CI zaliczyło 19 testów i pominęło 20 zależnych od SDK. Z lokalnym SDK zaliczono 39 testów. Audyt pakietów nie zgłosił znanych podatności.
- Po wybudzeniu Loony świeża sesja z istniejącym profilem odczytała baterię, wersję firmware `1.5.22`, tryb i głośność. Konfiguracja działała w pamięci, a pilot pozostał w spoczynku. Pierwsze logowanie na nowe konto KEYi objęły testy na atrapie.

### Samodzielny klient odczytu

- `loona_status` używa biblioteki standardowej Pythona i odczytuje baterię, firmware oraz tryb. Sześć testów obejmuje fragmentację ramek, odmowę autoryzacji, zły odcisk i uszkodzone odpowiedzi. Osobna próba na lokalnym symulatorze w WSL potwierdziła wzajemne TLS 1.3 i pełny odczyt przykładowego stanu.
- Zapisany profil własnego konta jest dostępny. Brakuje potwierdzonego certyfikatu i klucza klienta dla niezależnej instalacji, więc odczyt nowym klientem na fizycznym robocie pozostaje do weryfikacji.
- Po wybudzeniu fizycznej Loony Windows połączył się przez LAN i potwierdził zapisany odcisk urządzenia. Próba bez tożsamości klienta zakończyła się alertem `TLSV13_ALERT_CERTIFICATE_REQUIRED` przed wymianą danych aplikacyjnych. Siedem testów klienta uruchomionych osobno bez SDK zakończyło się pomyślnie.

### Natywne sterowanie i media

- Panel uruchomiony z sekcją `[tls]` korzysta z własnej obsługi LAN i sygnalizacji WebRTC. Porównanie OpenAPI potwierdziło te same 19 ścieżek `/api/v1` poza konfiguracją konta. Obejmują odczyt stanu, pilota, STOP, akcje, pokazy, operacje oraz obraz i audio. To granica integracji dla modułu Loony w Venomie.
- Pełny zestaw 51 testów przeszedł bez `project_loona`, przy dodatkowej blokadzie importu starego klienta. W oddzielnej próbie symulator w WSL zaakceptował połączenie mTLS 1.3, zwrócił odczyt stanu, odebrał skręt i STOP oraz wymienił komunikaty WebRTC dla audio i wideo. Symulator potwierdził sygnalizację, bez transmisji z fizycznych czujników.
- W lokalnej konfiguracji nadal nie ma osobnego certyfikatu klienta z kluczem akceptowanym przez robota. Dotychczasowa ścieżka pozostaje dostępna do czasu odbioru na fizycznej Loonie.
- Prywatne porównanie potwierdziło identyczne odciski publicznego certyfikatu klienta `CN=APP` oraz pośredniego CA w Hello Loona i `project_loona`. Próba LAN przez dotychczasową bibliotekę potwierdziła, że nasz robot akceptował używaną przez nią tożsamość. To odrębne ustalenia od posiadania klucza uprawnionego do użycia w instalacji natywnej. Porównanie (archiwum lokalne) · Próba LAN (archiwum lokalne)
- Użytkownik potwierdził zaliczenie ręcznych prób. Panel testowy na porcie `8772` i panel na `8771` miały aktywny endpoint konfiguracji trybu zgodności. Obie lokalne konfiguracje były bez sekcji `[tls]`. Wynik ręczny dotyczy więc trybu zgodności i nie stanowi odbioru natywnego klienta.
- Ponowny przegląd notatek i plików projektu nie wykazał klucza przypisanego do niezależnego klienta. Katalog `%LOCALAPPDATA%/LoonaRobot/tls` jest pusty. W notatkach pozostają zgodność publicznych certyfikatów i udana próba z tożsamością klienta używaną przez dotychczasową bibliotekę.

## PR 2B · Natywny moduł Loony w Venomie

To priorytet dla naszego środowiska. Implementacja rusza w kolejnym PR po lokalnym odbiorze samodzielnej usługi i panelu z PR 1 i PR 2A. Moduł przejmie kontrakt obejmujący stan, sesję, ruch, STOP i media.

| Granica | Wzorzec Rider-Pi i zastosowanie w Loonie |
| --- | --- |
| Rejestr modułów | Osobne repo modułu pod `modules/venom-module-loona`, z `module.json`, wpisem w `API_OPTIONAL_MODULES`, flagą widoczności i generowanym wpisem nawigacji. Proponowana ścieżka `/loona`. [Manifest Rider-Pi](https://github.com/mpieniak01/venom-module-rider/blob/main/module.json) · [Rejestr modułów Venoma](https://github.com/mpieniak01/Venom/blob/main/docs/PL/MODULES_OPTIONAL_REGISTRY.md) |
| Backend | Router FastAPI modułu pod proponowanym `/api/v1/loona` korzysta z usługi Loony przez jej lokalny kontrakt. Zachowuje reguły dostępu i zapisu Venoma. Adres usługi konfiguruje się po stronie serwera. W pierwszej integracji transport robota działa na sprawdzonym hoście Windows, z połączeniem z backendu Venoma w Ubuntu-WSL. [Router Rider-Pi](https://github.com/mpieniak01/venom-module-rider/blob/main/venom_module_rider/api/routes.py) |
| Frontend | Ekran Next.js w repo modułu, we wspólnym motywie i nawigacji Venoma, z tłumaczeniami modułu. Panel używa tego samego kontraktu i współdzieli logikę lub typy klienta tam, gdzie można je podpiąć do komponentów Venoma. Interfejs obejmuje stan, ruch, STOP, akcje, pokazy, obraz i audio. [Ekran Rider-Pi](https://github.com/mpieniak01/venom-module-rider/blob/main/web-next/page.tsx) |
| Analiza | Moduł podaje do analizy Venoma świeże klatki z usługi Loony. Po utracie obrazu analiza zgłasza przerwę. Pierwsza świeża klatka po wznowieniu przywraca analizę. Dotychczasowa próba z Venomem (archiwum lokalne) |
| Smart Life | Opcjonalny kafel stanu i skrót do ekranu modułu Loony. |

Odbiór obejmuje włączanie i wyłączanie modułu w istniejącym rejestrze, pokazanie stanu w natywnym ekranie, obsługę zajętej sesji przez oba panele oraz próbę sterowania, mediów i wznowienia analizy w rzeczywistym połączeniu Windows–Venom. Sesję LAN, priorytet STOP i odzyskiwanie łączności utrzymuje jedna instancja usługi Loony.

Identyfikacja nazw i przebiegu poszczególnych pokazów oraz mapowanie ładowania mogą być kontynuowane na podstawie bieżącego katalogu i dziennika prób. Panel pierwszego wydania zachowuje numery pokazów i wyraźnie oznacza dostępne dane stanu. Mapa protokołu (archiwum lokalne)

### Weryfikacja źródła TLS 2026-12-07

Lokalna instalacja project_loona 8539e662 zawiera pliki certyfikatu klienta, klucza prywatnego i głównego CA w katalogu certs. Metoda LoonaClient._ssl_context ładuje tę parę z dysku. Pusty katalog LoonaRobot/tls dotyczy wyłącznie osobnej konfiguracji natywnej. Profil konta służy do późniejszej autoryzacji w protokole robota.

Panele 8771 i 8772 odpowiedziały HTTP 200 na capabilities oraz setup, czyli działają w trybie zgodności. W wydaniu 46da549 przeszło 51 testów offline z niedostępnym katalogiem SDK. Automatyczna kontrola uprawnień zablokowała walidację współdzielonej pary producenta w kliencie natywnym przed uruchomieniem polecenia. Nie ma wyniku sprawdzenia tej pary w nowym kliencie ani próby sprzętowej w tym trybie. Konfiguracja pozostała bez zmian.

Po wyraźnej zgodzie właściciela ponowna walidacja offline powiodła się. Dla tej Loony zapisano lokalną kopię dotychczasowej pary klienta i głównego CA poza repozytorium, z dostępem dla użytkownika i SYSTEM. Ignorowany plik loona.local.toml w .release/loona-robot zawiera sekcję [tls]. Panel na 127.0.0.1:8773 działa z zablokowanymi importami SDK. Strona, capabilities i status zwróciły HTTP 200, a setup zwrócił 404 zgodnie z trybem natywnym. Test potwierdza start usługi. Odczyt z fizycznej Loony i ruch pozostawiono użytkownikowi do testów. Poświadczenie pozostaje współdzielone i nie wchodzi do dystrybucji.

### Pierwszy potwierdzony natywny odczyt sprzętowy 2026-12-07

Python 3.13.6 z OpenSSL 3.0.16 odrzucił łańcuch robota z błędem „Path length given without key usage keyCertSign”. W kontekście TLS Loony wyłączono dodatkową flagę VERIFY_X509_STRICT. Obowiązują nadal TLS 1.3, weryfikacja względem lokalnego CA, sprawdzenie odcisku SHA-256 urządzenia przed pierwszą ramką i autoryzacja konta.

Panel 8773 z blokadą importów SDK odczytał przez POST /api/v1/status/refresh o 12:43:10 baterię 64%, firmware 1.5.22, głośność 23 i tryb 1. Po odczycie zamknął połączenie. Przeszły 52 testy offline. Ta próba nie obejmowała ruchu, kamery ani audio.

### Stan po odbiorze i diagnostyka TLS

Użytkownik potwierdził ruch, kamerę i audio w panelu natywnym na porcie 8773. Po odbiorze samodzielny kod pozostawia jeden klient LAN. `project_loona` jest w README tylko jako źródło inspiracji.

- Bieżące ustawienia panelu są w `.release/loona-robot/loona.local.toml`, ignorowanym przez Git. Podsekcja `[tls]` wskazuje `%LOCALAPPDATA%/LoonaRobot/tls/{ca.pem,client.pem,client.key}`. Te pliki zostały już skonfigurowane i sprawdzone na robocie w profilu Windows użytkownika. Profil konta jest w `%LOCALAPPDATA%/LoonaRobot/account.json`. To dwa odrębne etapy autoryzacji.
- Przy kolejnym błędzie zacznij w katalogu wydania od `py -3.13 -m loona_status --check-config` w rzeczywistym profilu Windows. Sandbox Codex może podstawiać własne `LOCALAPPDATA`. Jeśli katalog wygląda na pusty, najpierw sprawdź, jaki katalog wskazuje zmienna i którego pliku konfiguracyjnego używa dany proces.
- Jeżeli test offline przechodzi, użyj odczytu stanu. Błąd weryfikacji łańcucha, zmieniony odcisk, odrzucony profil i brak odpowiedzi robota to odrębne przypadki. Sam start panelu i HTTP 200 na lokalnym API nie potwierdzają połączenia z robotem. W logach i Git zapisuj wynik diagnozy bez zawartości poświadczeń.

### Przywracanie profilu konta

Stary formularz logowania z trybu zgodności używał tożsamości aplikacji producenta także wobec chmury KEYi. Nie potwierdzono udokumentowanego interfejsu logowania dla klienta Windows. Lokalna konfiguracja TLS dotyczy połączenia z własnym robotem.

2026-12-07 potwierdzono na regionalnym serwerze KEYi dla EU, że bez certyfikatu klienta zwraca HTTP 400 z komunikatem o wymaganym certyfikacie. Żądanie odczytu strony zweryfikowało CA i nazwę serwera. Nie użyto klucza klienta ani danych użytkownika. Sam e-mail i hasło nie wystarczą do logowania tą drogą. Do wdrożenia niezależnego logowania od zera potrzebny jest wspierany interfejs KEYi dla zewnętrznych aplikacji albo poświadczenie klienta przeznaczone do tej integracji.

Panel 8771 z trybu zgodności przekazywał e-mail, hasło i region do swojego backendu, a ten używał modułu logowania SDK. Żądanie do KEYi zawierało także poświadczenie TLS klienta Hello Loona i podpis żądania aplikacji. Z odpowiedzi pobierano metadane `user_id`, `host` i `guide`. Przy włączonym zapisie stary formularz umieszczał profil w sekcji `[account]` pliku TOML. Polecenie terminalowe zapisywało te trzy pola w `account.json`. Ten format oraz lokalny odczyt stanu przed zapisem można współdzielić w natywnym WWW i CLI po uzyskaniu wspieranej metody logowania.

W natywnym ekranie Konfiguracja Loony wróciły sprawdzenie urządzenia i opcja użycia zapisanego profilu. Formularz i polecenie restore-profile pozwalają odtworzyć account.json z kopii zaakceptowanej przez robota. Zapis następuje dopiero po odczycie stanu. Jeśli po zmianie konta robot odrzuca także kopię, potrzebny jest aktualny profil. Import nie realizuje logowania do chmury ani wydawania nowych poświadczeń.

### Zachowanie funkcji project_loona

Samodzielny klient pozostaje domyślną podstawą panelu i integracji z Venomem. Lokalną kopię `project_loona`, starszy panel i jego migawkę (archiwum lokalne) zachowujemy jako punkt odniesienia do porównania funkcji i zachowania fizycznego robota. Wycofanie starszego wariantu wymaga ponownego odbioru funkcji, które użytkownik chce zachować. Poświadczenia i ustawienia robota pozostają lokalne.

| Funkcja | Stan natywnego klienta |
| --- | --- |
| Stan, jazda, STOP, kamera i dwukierunkowe audio | Potwierdzone na fizycznej Loonie. |
| Gotowe akcje i pokazy | Panel udostępnia wybrany zestaw. Pełny katalog wymaga osobnego porównania. |
| Wykrywanie robota w LAN i wybór według numeru seryjnego | Panel korzysta z adresu zapisanego w TOML. Automatyczne wykrywanie pozostaje do wdrożenia. |
| IMU, dodatkowe pozy, komendy głosowe, gry i ustawienia | Brak odpowiedników w publicznym API natywnym. |
| Zatrzymywanie przed krawędzią lub przeszkodą | Panel ma STOP i wymaga potwierdzenia wolnej przestrzeni przed jazdą. Automatyczny mechanizm opisany w projekcie źródłowym wymaga osobnej oceny i testów. |
| Odtworzenie profilu od zera | Nadal otwarte. Import sprawdza istniejący profil i nie pobiera aktualnego z KEYi. |

Najpierw rozpoznać automatyczne wykrywanie, odczyt IMU i zakres akcji. Przed rozbudową automatycznego sterowania w Venomie sprawdzić zatrzymywanie i zachowanie pilota po utracie sesji. Zakres drugiego projektu pochodzi z [README project_loona](https://github.com/EldoonNemar/project_loona). Równoważność jego funkcji na naszej Loonie wymaga osobnych prób.

7 grudnia 2026 potwierdzono w GitHub API, że repozytorium project_loona powstało 25 listopada 2026. Aktualny commit `8539e662` jest zgodny z rewizją lokalnej kopii. [Opis protokołu](https://github.com/EldoonNemar/project_loona/blob/master/docs/PROTOCOL.md) rozróżnia wykrywanie urządzenia, lokalne komendy oraz funkcje chmurowe. Obecny klient Loona-Robot implementuje lokalny transport komend i sygnalizację WebRTC. Do porównania w pierwszej kolejności zostają wykrywanie urządzeń i odczyty czujników.

Panel natywny na 8773 przeszedł sprawdzanie lokalnego TLS i o 14:00:55 odczytał fizyczną Loonę z obecnym profilem. Robot podał baterię 41%, firmware 1.5.22, głośność 23 i tryb 1. Stary panel 8771 był bezczynny. Próba nie otwierała pilota i nie zmieniała profilu.

## Wymaganie do kolejnego PR · własny JPG lub MP4 na ekranie Loony

**Status: do realizacji lokalnej.** Na firmware `1.5.22` wspólny sterownik wyświetlił własny JPG i odtworzył własny trzysekundowy MP4. Sprawdzony klip miał 320 × 256 px, 24 kl./s, H.264 Main i `yuv420p`. [Próba na robocie](mapa-blokow-loony.md#sterowanie-treścią-ekranu)

- Panel Loona-Robot i natywny ekran Loony w Venomie pozwalają wybrać jeden lokalny plik JPG lub MP4 i wysłać go na ekran robota. Oba pokazują wynik tej samej operacji sterownika oraz czytelny błąd, jeśli plik zostanie odrzucony lub robot przerwie wykonanie.
- Sterownik Loona-Robot weryfikuje plik i sam pakuje go z `graphical.py`. Dla JPG uruchamia wyświetlenie na określony czas, dla MP4 czeka na zakończenie odtwarzania. Moduł Venom wywołuje tę samą operację biblioteki w swoim backendzie. Z lokalnego panelu Loona-Robot i Venoma korzysta się niezależnie, a uruchomiona aplikacja utrzymuje jedną sesję z robotem.
- Przy aktywnym pilocie sterownik przechodzi do Blockly `3000` na tym samym TLS i wykonuje program wyłącznie na ekranie. Po zakończeniu, błędzie lub przerwaniu próbuje przywrócić pilot `1000`. Jeżeli kamera była aktywna, panel automatycznie zestawia nową sesję WebRTC i potwierdza świeżą klatkę. W razie niepowodzenia pokazuje, którego stanu nie udało się przywrócić.

**Odbiór lokalny.** W każdym z dwóch paneli zacząć z aktywnym pilotem i kamerą. Wysłać kolejno rozpoznawalny JPG i krótki MP4, potwierdzić ich wyświetlenie bez ruchu robota, powrót pilota na tym samym TLS oraz świeże klatki po każdej próbie. Sprawdzić również odrzucenie uszkodzonego pliku i odzyskanie aktywnej sesji po błędzie odtwarzania.

## Scenariusz do kolejnego PR · rozmowa i reakcje Loony w Venomie

**Status · do realizacji lokalnej.** Venom rozpoznaje obecność osoby, reaguje głową lub uszami i prowadzi krótką rozmowę przez mikrofon i głośnik Loony. Podwozie pozostaje nieruchome. Kontrakt sterowania modułu (archiwum lokalne)

1. Operator włącza scenariusz w natywnym module Loony. Moduł korzysta z kontrolera Loona-Robot używanego także przez ręczny pilot. Odbiornik WebRTC po stronie modułu zasila analizę obrazu i rozpoznawanie mowy, aby scenariusz działał po zamknięciu karty panelu.
2. Venom wykrywa osobę na świeżej klatce RGB. Odczytuje stan połączenia, tryb, postawę, baterię i wiek klatki przed zleceniem reakcji. Na wykrycie osoby reaguje pochyleniem głowy lub ruchem uszu. Z mikrofonu Loony rozpoznaje pytanie i odtwarza odpowiedź z syntezy mowy przez jej głośnik. Decyzje i rozmowę prowadzi Venom, a wspólna biblioteka obsługuje sesję i polecenia robota.
3. Ręczny STOP ma pierwszeństwo i wstrzymuje kolejne automatyczne reakcje do jawnego wznowienia. Utrata połączenia lub brak świeżego obrazu wstrzymują reakcje automatyczne, a moduł pokazuje przyczynę.

**Odbiór lokalny.** Na fizycznej Loonie uruchomić scenariusz w Venomie, zamknąć kartę panelu i stanąć w kadrze. Potwierdzić ruch głowy lub uszu, zadać pytanie do mikrofonu Loony i usłyszeć odpowiedź z jej głośnika. Przez cały przebieg koła pozostają nieruchome. Sprawdzić reakcję na utratę obrazu i pierwszeństwo ręcznego STOP po ponownym otwarciu panelu.

Zakres kolejnych prób obejmuje ciągły odczyt dotyku, ToF, IMU i odometrii przed pracami nad jazdą autonomiczną. [Mapa czujników i stanu API](mapa-funkcji-loony.md#pozycja-ruch-i-czujniki)

## Kontrakt do kolejnego PR · odczyty czujników i programy

- **Odczyty.** Rozszerzyć istniejące `GET /status` i `GET /capabilities` oraz widoki stanu Loona-Robot i Venoma. Zweryfikowany odczyt ma pokazywać wartość, jednostkę, moment pomiaru i dostępność w bieżącym trybie. Brak danych, odczyt nieaktualny i zmierzona wartość zero muszą być rozróżnialne. W pierwszej kolejności potwierdzić na robocie lewą i prawą prędkość koła. Blok `percept_wheel_speed` deklaruje m/s w Blockly, a odczyt w pilocie pozostaje niepotwierdzony. ToF i dotyk podpiąć po potwierdzeniu źródła i formatu danych. Nastawy aktuatorów pozostają osobne od ich pomiarów.
- **Własny JPG lub MP4.** Dodać do wspólnego routera `POST /blockly/display` z jednym przesłanym plikiem. Sterownik sprawdza format i generuje pakiet. Klient otrzymuje `202` oraz identyfikator z istniejącego `/operations/{id}`. Oba panele stosują opisane wyżej kryteria powrotu pilota i podglądu.
- **Programy z bloków.** Gdy pojawi się edytor lub scenariusz Venoma wymagający ich wysyłki, dodać `POST /blockly/programs` przyjmujący listę obsługiwanych bloków z parametrami. Wspólny sterownik generuje z nich kod i ZIP oraz używa tej samej kolejki, sesji i obsługi wyniku co odtwarzanie pliku. Lokalna trasa `/blockly/ear-lights` pozostaje punktem odniesienia do testu.
- **Podział pracy.** Loona-Robot utrzymuje sterownik, kontrakt API i prosty panel do ręcznego uruchomienia oraz diagnostyki. Venom korzysta z tej samej biblioteki i routera w swoim backendzie. W Venomie rozwijamy decyzje, rozmowę i scenariusze łączące czujniki z reakcjami.

## Kolejność wdrożenia

1. **Pierwszy PR · własny obraz i klip.** Przenieść z lokalnej gałęzi sprawdzoną obsługę pobierania ZIP-a i wykorzystać ją do wspólnego POST /blockly/display. W obu panelach dodać wybór JPG lub MP4, przycisk wysyłki, stan operacji i potwierdzenie powrotu kamery. Odbiór obejmuje oba pliki na ekranie fizycznej Loony, powrót pilota na tym samym TLS i świeże klatki po przywróceniu WebRTC.
2. **Osobna próba · odczyty kół, ToF i dotyku.** Najpierw potwierdzić wartości oraz tryb, w którym robot je udostępnia. Dopiero sprawdzone dane pokazać w API i panelach z jednostką i wiekiem pomiaru.
3. **Kolejny etap Venoma · rozmowa i reakcje.** Zacząć od samodzielnego odbioru obrazu i audio oraz reakcji bez jazdy. Ogólną trasę do programów Blockly dodać, gdy będzie z niej korzystał konkretny scenariusz lub edytor.
