# Loona-Robot

Projekt korzysta z własnego klienta LAN i własnej sygnalizacji WebRTC. Odczyt stanu, sterowanie, kamerę i dwukierunkowe audio sprawdzono na fizycznej Loonie z firmware `1.5.22`.

[![CI na Windows](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](requirements.txt)
[![OpenAPI 3.1](https://img.shields.io/badge/OpenAPI-3.1-6BA539?logo=openapiinitiative&logoColor=white)](#api-v1)
[![Licencja MIT](https://img.shields.io/badge/License-MIT-blue)](LICENSE)

[English instructions](README.md) · [Pobierz ZIP](https://github.com/mpieniak01/Loona-Robot/archive/refs/heads/main.zip)

Loona-Robot to niezależny, nieoficjalny projekt dla robota KEYi Loona. Lokalne API i panel WWW umożliwiają odczyt stanu, jazdę, podgląd z kamery, dwukierunkowe audio i uruchamianie gotowych akcji z Windowsa.

![Panel Loony w ciemnym motywie ze stanem robota, podglądem, strzałkami i przyciskiem STOP](docs/panel.png)

*Zakładka Pilot w ciemnym motywie z przykładowym odczytem stanu robota.*

Panel ma dwa widoki, które na komputerze wykorzystują responsywny układ dwóch kolumn:

- **Pilot** – kamera i dwukierunkowe audio, stan robota, kierunki jazdy, gotowe akcje, położenie głowy i uszu oraz jasność ekranu.
- **Ustawienia i dziennik** – konfiguracja połączenia, przełączniki prywatności, odczyt funkcji AI, automatyczne ładowanie i wyjazd, wyświetlanie plików, pokazy oraz historia zdarzeń.

![Ustawienia Loony z przełącznikami prywatności i opcjami ładowania](docs/panel-settings.png)

*Zakładka ustawień z przykładowymi danymi. Oba widoki mają wspólne sterowanie sesją oraz STOP (Esc). Przełączanie zakładek zachowuje aktywny podgląd i treść rozpoczętych formularzy. Przewijana jest cała strona, a dziennik można rozwinąć do wszystkich zachowanych zdarzeń.*

W aktywnej sesji pilota można ustawić pochylenie głowy i każde ucho osobno. Suwak jasności ekranu obsługuje `10–100` i odczytuje wartość ustawioną przez Loonę. Przy próbie z `0` firmware `1.5.22` zwrócił `10`. Suwaki pozycji używają jednostek protokołu.

Sprawdzone z firmware Loony `1.5.22`. [Licencja MIT](LICENSE)

## Panel, logowanie i zależności

Formularz **Konto Hello Loona** z polami regionu, e-maila i hasła pochodzi z pierwotnego panelu Loona-Robot. Lokalne API przekazuje te dane do [klienta KEYi w tym repozytorium](loona_keyi.py), który loguje się bezpośrednio do regionalnej usługi KEYi i tworzy profil zawierający `user_id`, `host` i `guide`. Jeśli wybierzesz zapisany profil, panel użyje go do autoryzacji na robocie bez ponownego logowania do KEYi.

Loona-Robot działa bez instalowania `project_loona`. To repozytorium zawiera implementację logowania, komunikacji przez LAN i sygnalizacji WebRTC. Jako źródło wiedzy o protokole wykorzystaliśmy notatki EldoonNemar. [project_loona](https://github.com/EldoonNemar/project_loona)

Połączenie z robotem i logowanie do KEYi wymagają lokalnie skonfigurowanych plików TLS. Nowe logowanie do KEYi wymaga też wartości podpisującej żądanie. Zapisz ją w jednej linii pliku tekstowego `keyi-signing.key` obok skonfigurowanego klucza klienta TLS. Trzymaj plik poza repozytorium. Zapisany profil konta i zgodne pliki TLS z poprzedniej instalacji działają bez tego pliku. Zobacz [Gdzie Windows przechowuje pliki](#gdzie-windows-przechowuje-pliki).

## 1. Pobierz kod

Na stronie repozytorium na GitHubie wybierz **Code → Download ZIP**. Rozpakuj archiwum i otwórz PowerShell w katalogu zawierającym `start.ps1`.

Repozytorium możesz też sklonować przez Git.

```powershell
git clone https://github.com/mpieniak01/Loona-Robot.git
Set-Location Loona-Robot
```

## 2. Przygotuj wymagania

| Wymaganie | Jak je przygotować |
| --- | --- |
| Windows i Python 3.13 | Zainstaluj Python z launcherem `py` i pipem. W nowym oknie PowerShell sprawdź `py -3.13 --version`. [Instrukcja Pythona dla Windows](https://docs.python.org/3.13/using/windows.html) |
| Pakiety Pythona | Launcher tworzy lokalne `.venv` i instaluje **FastAPI** oraz **Uvicorn** z [requirements.txt](requirements.txt). Pip pobiera ich zależności automatycznie. |
| Przeglądarka | Do panelu z kamerą i dźwiękiem użyj Chrome lub Edge. Na nadawanie z mikrofonu Windows zezwalasz w przeglądarce przy pierwszej próbie. |
| Własna Loona | Skonfiguruj robota w Hello Loona i powiąż z własnym kontem. Wybudź go i połącz z tą samą siecią lokalną co komputer. Adres IP odczytasz z listy urządzeń routera. Skorzystaj z istniejącego profilu albo przygotuj region i dane logowania KEYi. |

Internet jest potrzebny do pobrania pakietów. Node.js służy wyłącznie do sprawdzenia składni JavaScript w CI.

## 3. Skonfiguruj Loonę

1. Powiąż robota ze swoim kontem w Hello Loona. Podłącz robota i komputer do tej samej sieci. Adres robota znajdziesz na liście urządzeń routera.
2. Przygotuj lokalne pliki TLS: zaufany CA, certyfikat klienta akceptowany przez Loonę i pasujący klucz prywatny. Domyślne ścieżki podano w tabeli poniżej. Jeśli używasz innych plików, wpisz ich ścieżki w sekcji `[tls]` pliku `loona.local.toml`. [Przykładowa konfiguracja](loona.example.toml)
3. Uruchom panel i otwórz **Ustawienia i dziennik → Konfiguracja Loony**. Przy pierwszym uruchomieniu widok konfiguracji otwiera się automatycznie. Wpisz adres, wybierz **Sprawdź urządzenie** i potwierdź wyświetlony odcisk.
4. Wybierz zapisane konto albo podaj region, e-mail i hasło do Hello Loona. Jeżeli chcesz zapamiętać ustawienia, zaznacz odpowiednią opcję przed wybraniem **Sprawdź konto i połącz**. Panel weryfikuje profil na robocie przed zapisaniem adresu, odcisku i profilu do TOML.

Konfigurację można też przejść w terminalu za pomocą `.\start.ps1 -Setup`. Przed użyciem poniższych poleceń uruchom `.\start.ps1 -InstallOnly`. Polecenie `.\.venv\Scripts\python.exe -m loona_api login` loguje do KEYi i zapisuje osobny profil konta, a `.\.venv\Scripts\python.exe -m loona_api fingerprint --host ADRES` odczytuje odcisk robota. Logowanie nowego konta wymaga dostępu do usługi KEYi. Hasło jest używane do żądania logowania i nie jest zapisywane lokalnie.

### Gdzie Windows przechowuje pliki

| Plik | Przeznaczenie |
| --- | --- |
| `loona.local.toml` obok `start.ps1` | Adres i odcisk robota oraz ścieżki do poniższych plików. |
| `%LOCALAPPDATA%\LoonaRobot\account.json` | Autoryzacja konta po zestawieniu TLS. Zawiera `user_id`, `host` i `guide`. |
| `%LOCALAPPDATA%\LoonaRobot\tls\ca.pem` | CA używane przy połączeniu TLS z robotem i KEYi. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.pem` | Certyfikat klienta przedstawiany robotowi. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.key` | Pasujący klucz prywatny. Przechowuj go lokalnie i ogranicz dostęp do swojego konta Windows. |
| `%LOCALAPPDATA%\LoonaRobot\tls\keyi-signing.key` | Wartość podpisująca żądanie nowego logowania do KEYi. Trzymaj ją prywatnie obok klucza klienta TLS. |

Wpisz `%LOCALAPPDATA%\LoonaRobot` w pasku adresu Eksploratora plików. Domyślną ścieżkę profilu JSON możesz zmienić ustawieniem `profile` w TOML. Zapisana w TOML sekcja `[account]` ma pierwszeństwo przed plikiem JSON.

## 4. Uruchom panel

```powershell
.\start.ps1
```

Skrypt otwiera panel pod adresem [http://127.0.0.1:8780/](http://127.0.0.1:8780/). Panel i API działają na tym samym porcie `8780`. Użyj `-NoBrowser`, aby uruchomić usługę bez otwierania przeglądarki, lub `-Config ŚCIEŻKA`, aby wskazać inny plik TOML. Opcja `-InstallOnly` przygotowuje środowisko Pythona. Język wybierzesz w nagłówku panelu. Usługę zatrzymasz przez Ctrl+C w terminalu.

Jeśli zasady Windows blokują skrypt PowerShell, wykonaj te polecenia z tego samego katalogu.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m loona_api serve --open-browser
```

## 5. Sprawdź połączenie

Wybierz **Odczytaj stan** przed otwarciem pilota. Panel pokazuje baterię, wersję oprogramowania, głośność i tryb, jeśli robot je zgłasza. Pliki lokalne i odczyt sprzętowy możesz sprawdzić w terminalu.

```powershell
py -3.13 -m loona_status --check-config
py -3.13 -m loona_status
```

Oba polecenia przyjmują `--config ŚCIEŻKA`. Pierwsze sprawdza lokalne ścieżki, CA, certyfikat klienta i pasujący klucz. Drugie dodatkowo weryfikuje certyfikat robota i autoryzację konta. Gdy brakuje pliku, sprawdź ustawienie TOML wskazane w błędzie. Gdy robot nie odpowiada, sprawdź, czy jest wybudzony, czy adres jest aktualny i czy wcześniejsza sesja pilota została zamknięta. Gdy odcisk się różni, zweryfikuj urządzenie przed zmianą ustawień.

Otwórz sesję pilota, aby sterować robotem lub uruchomić kamerę. Przed jazdą potwierdź wolne miejsce wokół robota. **STOP** przerywa bieżące polecenie. Zamknięcie pilota może przywrócić autonomię Loony. Aby użyć mikrofonu, przytrzymaj przycisk mówienia. Pokazy używają osobnej sesji i są dostępne w sekcji **Ustawienia i dziennik → Ekran i pokazy** po zamknięciu pilota.

Przed wyświetleniem JPG lub MP4 ustaw Loonę na podłodze i zostaw wokół niej
wolne miejsce. Wyświetlanie wymaga zatrzymanego napędu i chwilowego przejścia
z pilota do Blockly. Przejście w docelowym panelu wymaga odbioru na robocie.

## Ładowanie i automatyczny powrót pilota

W sekcji **Ustawienia i dziennik → Autonomia i ładowanie** można zmienić automatyczne ładowanie, ładowanie przy braku
interakcji, progi baterii, priorytet, automatyczny wyjazd i wyjazd po przywitaniu
oraz godziny ciszy. Zapis jest potwierdzany przez ponowny odczyt urządzenia.

Włącz automatyczny wyjazd i ustaw próg baterii. Zatrzymaj pilota, zamknij
podgląd i rozpocznij cykl ładowania, potwierdzając gotową stację oraz bezpieczny
przejazd pod nadzorem. Powiedz „Hello Loona, go to charging” lub poczekaj na
automatyczne dokowanie. Backend obserwuje tryb ładowania (18000), toleruje
utratę sieci i po dwóch świeżych odczytach wyjazdu z osiągniętym progiem
odzyskuje pilota oraz wysyła STOP. Cykl działa po zamknięciu strony, gdy backend
pozostaje uruchomiony. Panel pokazuje ostatnią potwierdzoną baterię. Można
przerwać cykl i zlecić wcześniejsze odzyskanie sesji. Nagłówek pilota pokazuje postęp ładowania i umożliwia przejście do ustawień ładowania.

Trasy API pod `/api/v1`: `POST /settings/recharge`, `POST /charging/start`
z `operator_ready: true`, `POST /charging/cancel` oraz `GET /status`.

## API v1

Lokalna dokumentacja jest pod `/docs`, a specyfikacja OpenAPI 3.1 pod `/openapi.json`. Błędy mają format `application/problem+json`. Polecenia asynchroniczne zwracają `202 Accepted` oraz nagłówek `Location` prowadzący do stanu operacji. [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#name-202-accepted) · [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html)

```powershell
$loonaApi = 'http://127.0.0.1:8780/api/v1'
Invoke-RestMethod "$loonaApi/capabilities"
$read = Invoke-RestMethod -Method Post "$loonaApi/status/refresh"
Invoke-RestMethod "$loonaApi/operations/$($read.id)"
Invoke-RestMethod "$loonaApi/status"
```

Odczyt stanu odpytywany poza sesją pilota nie przełącza robota na sterowanie. Przy ruchu pole `operator_ready` wymaga jawnego potwierdzenia. STOP zachowuje aktywną sesję. Zwolnienie pilota to oddzielne polecenie i może przywrócić autonomię robota. Wartości `moving` i `stop_sent` w polu `drive_state` opisują wysłane komendy. Fizyczny efekt ocenia operator.

Dla impulsu kół przekaż ostatni dostępny `movement_token` z `GET /api/v1/status` w `POST /api/v1/movements` razem z `direction` i `operator_ready: true`. Token jest ważny do 1,5 s w bieżącej sesji. Przyjęcie ruchu, STOP lub zamknięcie unieważniają wszystkie dotychczasowe tokeny. Pierwsza próbka musi też wystartować w ciągu 350 ms od zgłoszenia do pilota. Nie ponawiaj ruchu automatycznie. Osobny wątek próbuje wysłać STOP przez istniejące połączenie po zakończeniu impulsu. Awaria procesu, utrata łączności lub zablokowany zapis mogą uniemożliwić dostarczenie STOP.

## Użycie w Venomie

To repozytorium udostępnia pakiet Pythona `loona-robot`. Dodatek `http` dostarcza wspólny router API i pliki Web Pilota. Venom ładuje pakiet do swojego backendu i tworzy jeden `LoonaController` dla robota. Kontroler wczytuje lokalną konfigurację, a sesję robota otwiera dopiero na żądanie.

SDK 0.3.0 pozwala podczas nadzorowanej jazdy w Venom XR wysłać pozycję głowy (300–550 jednostek protokołu) razem z poleceniem dla kół. Przed każdą wysyłką pętla sesji sprawdza aktualny termin ważności ruchu. STOP zachowuje ostatnią wysłaną pozycję głowy i odrzuca oczekujące zmiany. Samodzielny panel zachowuje dotychczasowe krótkie ruchy. Jednoczesne sterowanie kołami i kamerą sprawdzono wyłącznie w symulacji.

Wspólny router odrzuca zmianę stanu z obcej strony. Host nadal odpowiada za uprawnienia operatora i zachowanie pierwotnego adresu widocznego dla przeglądarki przy przekazywaniu żądań. Klienci terminalowi mogą pominąć nagłówek Origin.

Samodzielny launcher używa tego samego kontrolera i Web Pilota na porcie `8780`. Służy do demonstracji albo niezależnej diagnostyki. Zakończ samodzielną usługę przed podłączeniem tego samego robota przez Venoma.

## Kontrola przed wydaniem

```powershell
.\check.ps1 -Audit
```

Polecenie sprawdza pakiety, testy API i konfiguracji lokalnej, kontrakt OpenAPI, składnię JavaScript, jeśli jest dostępny Node.js, oraz obecność prywatnych plików i nagłówków kluczy PEM w Git. `-Audit` dodatkowo sprawdza zainstalowane pakiety w bazie znanych podatności przez `pip-audit`. Narzędzie audytu trafia do osobnego środowiska `.venv-audit`.

Windows CI uruchamia te same kontrole jako **Windows tests and dependency audit**. Testy robota i protokołu mediów używają symulatorów. [Workflow CI](.github/workflows/ci.yml) · [Zakres audytu pip-audit](https://github.com/pypa/pip-audit)

Ręczny STOP również zachowuje ostatnie pozycje głowy i uszu. Do ich zmiany służy panel pozycji.
