# Loona-Robot

**Połączenie z Looną:** Tryb natywny do odczytu stanu, sterowania, kamery i dwukierunkowego audio używa naszego klienta LAN, kodeka ramek i własnej sygnalizacji WebRTC. Działa bez `project_loona` i przeszedł testy na symulatorach. Próba na fizycznej Loonie nadal wymaga certyfikatu klienta akceptowanego przez robota. Domyślny tryb zgodności korzysta z `project_loona` i został sprawdzony na sprzęcie. [Natywne połączenie LAN](#natywne-połączenie-lan)

[![CI na Windows](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](requirements.txt)
[![OpenAPI 3.1](https://img.shields.io/badge/OpenAPI-3.1-6BA539?logo=openapiinitiative&logoColor=white)](#api-v1)
[![Licencja MIT](https://img.shields.io/badge/License-MIT-blue)](LICENSE)

[English instructions](README.md) · [Pobierz ZIP](https://github.com/mpieniak01/Loona-Robot/archive/refs/heads/main.zip)

Loona-Robot to niezależny, nieoficjalny projekt dla robota KEYi Loona. Lokalne API i panel WWW umożliwiają odczyt stanu, jazdę, podgląd z kamery, dwukierunkowe audio i uruchamianie gotowych akcji z Windowsa.

![Panel Loony w ciemnym motywie ze stanem robota, podglądem, strzałkami i przyciskiem STOP](docs/panel.png)

*Panel na Windowsie z przykładowym odczytem stanu robota.*

Sprawdzone z firmware Loony `1.5.22`. [Licencja MIT](LICENSE)

Dziękujemy EldoonNemar za notatki o protokole, które pomogły nam we własnej analizie i implementacji. [project_loona](https://github.com/EldoonNemar/project_loona)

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
| Klient LAN | Tryb sprawdzony na fizycznym robocie korzysta z rewizji `8539e662` biblioteki `project_loona`. Umieść ją w `%LOCALAPPDATA%\LoonaRobot\project_loona-8539e662` albo przed uruchomieniem ustaw `$env:LOONA_SDK_DIR = 'C:\ścieżka\do\project_loona'`. Katalog powinien zawierać `loona\client.py` i `tools\loona_login.py`. |
| Własna Loona | Skonfiguruj robota w Hello Loona i powiąż z własnym kontem. Wybudź go i połącz z tą samą siecią lokalną co komputer. Adres IP odczytasz z listy urządzeń routera. Skorzystaj z istniejącego profilu albo przygotuj region i dane logowania KEYi. |

Internet jest potrzebny przy pobieraniu pakietów i przy logowaniu do KEYi. Node.js służy wyłącznie do sprawdzenia składni JavaScript w CI.

Panel można otworzyć jeszcze przed dodaniem biblioteki. Kreator zgłosi jej brak przy próbie sprawdzenia urządzenia.

## 3. Uruchom panel

W PowerShellu, w katalogu z `start.ps1`, uruchom:

```powershell
.\start.ps1
```

Skrypt otwiera panel pod `http://127.0.0.1:8771/`. Użyj `.\start.ps1 -NoBrowser`, aby uruchomić sam serwer, albo `.\start.ps1 -Port 8780`, jeśli port jest zajęty. Zatrzymasz usługę klawiszami Ctrl+C w jej terminalu.

Samą instalację pakietów wykonasz poleceniem `.\start.ps1 -InstallOnly`. Launcher instaluje dystrybucje binarne z wersjami zadeklarowanymi w `requirements.txt`.

Jeśli zasady Windows blokują skrypt PowerShell, uruchom te polecenia w tym samym katalogu:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m loona_api serve --open-browser
```

W nagłówku panelu wybierz motyw jasny, ciemny albo systemowy. Motyw systemowy podąża za ustawieniem wyglądu urządzenia przekazywanym przez przeglądarkę.
W tym samym miejscu możesz wybrać język polski albo angielski.

## 4. Połącz własną Loonę

### Konfiguracja w przeglądarce

1. W sekcji **Konfiguracja Loony** wpisz adres robota i wybierz **Sprawdź urządzenie**. Porównaj odcisk i potwierdź wybrany egzemplarz.
2. Wybierz istniejący profil albo zaloguj się na konto Hello Loona przypisane do urządzenia. Przy wyborze nowego konta podaj region, e-mail i hasło. Jeśli wolisz ominąć formularz przeglądarki, skorzystaj z terminala.
3. Wybierz **Sprawdź konto i połącz**. Panel sprawdzi autoryzację i odczyta stan bez uruchamiania pilota. Gdy zechcesz zachować ustawienia, zaznacz **Zapisz profil, adres i odcisk na tym komputerze** przed sprawdzeniem.

Przy zaznaczonej zgodzie profil i konfiguracja trafią do `loona.local.toml` na komputerze uruchamiającym usługę. Bez zgody działają w pamięci do zamknięcia usługi, a wcześniej zapisany plik zachowuje poprzednią konfigurację. Aplikacja używa hasła jednorazowo do zalogowania w KEYi. Opcję zapamiętywania haseł przez przeglądarkę kontrolujesz w ustawieniach przeglądarki.

### Konfiguracja w terminalu

```powershell
.\start.ps1 -Setup -Language pl
```

Kreator pyta o adres, potwierdzenie odcisku, konto i zgodę na zapis. Hasło jest wpisywane z ukrytym echem. Po weryfikacji terminal uruchamia tę samą usługę i otwiera panel. Opcja `-NoBrowser` pozostawia uruchomioną samą usługę, również przy konfiguracji w pamięci.

### Ręczna konfiguracja innego egzemplarza

Skopiuj `loona.example.toml` do `loona.local.toml`. Wpisz adres swojej Loony i sprawdzony odcisk SHA-256 certyfikatu tego egzemplarza. Przy własnym urządzeniu można odczytać odcisk po zestawieniu połączenia TLS. Polecenie nie zapisuje go automatycznie.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m loona_api fingerprint --host ADRES_LOONY
.\.venv\Scripts\python.exe -m loona_api login
```

Logowanie zapisuje profil konta w katalogu użytkownika. Jeśli profil już działa, można go wykorzystać. Parametr `--sdk-dir` wskazuje inną lokalną kopię biblioteki w poleceniach `fingerprint` i `login`. Przy uruchomieniu panelu odpowiednikiem parametru jest `sdk_dir` w pliku TOML. Zamknij wcześniejszą sesję pilota na tym robocie przed otwarciem nowej.

## 5. Sprawdź odczyt stanu

Wybierz **Odczytaj stan**. Jeśli panel pokazuje odczytane dane urządzenia, na przykład wersję oprogramowania, konfiguracja jest gotowa. Ten test działa przy zamkniętej sesji pilota.

Jeśli panel zgłasza brak biblioteki, sprawdź układ katalogu `project_loona` z kroku 2. Przy braku odpowiedzi robota sprawdź, czy jest wybudzony, ma aktualny adres i czy wcześniejsza sesja Hello Loona lub innego panelu została zamknięta. Gdy robot odrzuca profil, sprawdź przypisanie do konta i region logowania. Przy zmianie odcisku zweryfikuj urządzenie ponownie.

Po sprawdzeniu połączenia możesz otworzyć sesję pilota, uruchomić kamerę i odsłuch oraz przytrzymać kontrolkę mówienia, aby przekazać dźwięk do Loony. Przed jazdą potwierdź wolne miejsce. **STOP** przerywa bieżący ruch, a **Zamknij sesję** zwalnia pilota i może przywrócić autonomię robota. Pokaz talentów uruchom po zamknięciu sesji pilota.

## API v1

Lokalna dokumentacja jest pod `/docs`, a specyfikacja OpenAPI 3.1 pod `/openapi.json`. Błędy mają format `application/problem+json`. Polecenia asynchroniczne zwracają `202 Accepted` oraz nagłówek `Location` prowadzący do stanu operacji. [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#name-202-accepted) · [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457.html)

```powershell
$loonaApi = 'http://127.0.0.1:8771/api/v1'
Invoke-RestMethod "$loonaApi/capabilities"
$read = Invoke-RestMethod -Method Post "$loonaApi/status/refresh"
Invoke-RestMethod "$loonaApi/operations/$($read.id)"
Invoke-RestMethod "$loonaApi/status"
```

Odczyt stanu odpytywany poza sesją pilota nie przełącza robota na sterowanie. Przy ruchu pole `operator_ready` wymaga jawnego potwierdzenia. STOP zachowuje aktywną sesję. Zwolnienie pilota to oddzielne polecenie i może przywrócić autonomię robota. Wartości `moving` i `stop_sent` w polu `drive_state` opisują wysłane komendy. Fizyczny efekt ocenia operator.

### Natywne połączenie LAN

Aby użyć własnego klienta w panelu WWW, dodaj do `loona.local.toml` sekcję `[tls]` z lokalnymi ścieżkami `ca`, `client_cert` i `client_key`. Użyj zapisanego profilu konta i sprawdzonego odcisku robota. Uruchom panel i wybierz **Odczytaj stan** przed otwarciem pilota. Stan, sterowanie i media są pod tymi samymi ścieżkami `/api/v1`.

W [przykładowej konfiguracji](loona.example.toml) pliki TLS są w `%LOCALAPPDATA%/LoonaRobot/tls`, a `loona.local.toml` zawiera ich ścieżki. `ca` wskazuje zaufany CA robota, `client_cert` publiczny certyfikat klienta, a `client_key` odpowiadający mu klucz prywatny dopuszczony do użycia w danej instalacji. `certificate_sha256` to odcisk certyfikatu serwera robota.

```powershell
py -3.13 -m loona_status --check-config
py -3.13 -m loona_status
```

Oba polecenia korzystają z tej samej konfiguracji co panel. Pierwsze sprawdza profil i pliki TLS bez połączenia. Drugie odczytuje baterię, firmware i tryb bez uruchamiania pilota. Akceptację certyfikatu klienta potwierdza dopiero połączenie z Looną.

## Kontrola przed wydaniem

```powershell
.\check.ps1 -Audit
```

Polecenie sprawdza pakiety, testy API i konfiguracji, kontrakt OpenAPI, składnię JavaScript, jeśli jest dostępny Node.js, oraz obecność prywatnych plików i nagłówków kluczy PEM w Git. `-Audit` dodatkowo sprawdza zainstalowane pakiety w bazie znanych podatności przez `pip-audit`. Narzędzie audytu trafia do osobnego środowiska `.venv-audit`.

Windows CI uruchamia te same kontrole jako **Windows tests and dependency audit**. Testy robota i protokołu mediów używają symulatorów i działają bez `project_loona`. [Workflow CI](.github/workflows/ci.yml) · [Zakres audytu pip-audit](https://github.com/pypa/pip-audit)
