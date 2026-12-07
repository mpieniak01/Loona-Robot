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
| Własna Loona | Skonfiguruj robota w Hello Loona i powiąż z własnym kontem. Wybudź go i połącz z tą samą siecią lokalną co komputer. Adres IP odczytasz z listy urządzeń routera. Skorzystaj z istniejącego profilu albo przygotuj region i dane logowania KEYi. |

Internet jest potrzebny do pobrania pakietów. Node.js służy wyłącznie do sprawdzenia składni JavaScript w CI.

## 3. Skonfiguruj Loonę

1. Powiąż robota ze swoim kontem w Hello Loona. Podłącz robota i komputer do tej samej sieci. Prywatny adres IP robota znajdziesz na liście urządzeń routera.
2. Skopiuj przykład i uzupełnij lokalną konfigurację.

   ```powershell
   Copy-Item loona.example.toml loona.local.toml
   ```

3. Wpisz adres w `host` i zweryfikowany odcisk SHA-256 **certyfikatu serwera robota** w `certificate_sha256`.
4. W sekcji `[tls]` podaj ścieżki do zaufanego CA (`ca`), certyfikatu klienta akceptowanego przez robota (`client_cert`) i pasującego klucza prywatnego (`client_key`). Przechowuj je poza repozytorium. Przykład używa katalogu `%LOCALAPPDATA%/LoonaRobot/tls`.
5. Użyj zapisanego profilu konta powiązanego z robotem. Domyślna ścieżka to `%LOCALAPPDATA%/LoonaRobot/account.json`. Inny plik wskaż w polu `profile` na głównym poziomie TOML. Możesz też podać posiadane wartości `user_id`, `host` i `guide` w sekcji `[account]`.

Repozytorium zawiera przykładową konfigurację. Pliki TLS, zweryfikowany odcisk i istniejący profil konta zapewniasz lokalnie. Parowanie wykonujesz w Hello Loona. Panel i terminal korzystają z zapisanego profilu i nie mają formularza logowania KEYi. Zewnętrzna biblioteka nie jest wymagana. [Przykładowa konfiguracja](loona.example.toml)

### Gdzie Windows przechowuje pliki

| Plik | Przeznaczenie |
| --- | --- |
| `loona.local.toml` obok `start.ps1` | Adres i odcisk robota oraz ścieżki do poniższych plików. |
| `%LOCALAPPDATA%\LoonaRobot\account.json` | Autoryzacja konta po zestawieniu TLS. Zawiera `user_id`, `host` i `guide`. |
| `%LOCALAPPDATA%\LoonaRobot\tls\ca.pem` | CA używane do weryfikacji certyfikatu robota. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.pem` | Certyfikat klienta przedstawiany robotowi. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.key` | Pasujący klucz prywatny. Przechowuj go lokalnie i ogranicz dostęp do swojego konta Windows. |

Wpisz `%LOCALAPPDATA%\LoonaRobot` w pasku adresu Eksploratora plików. Nazwy plików TLS pochodzą z przykładu. Aplikacja ładuje ścieżki wskazane w Twojej sekcji `[tls]`. Przy aktualizacji zachowaj działający profil. Sparowanie robota w Hello Loona nie tworzy profilu na Windowsie. Nowa instalacja potrzebuje posiadanych danych profilu i akceptowanego poświadczenia klienta, aby się połączyć.

## 4. Uruchom panel

```powershell
.\start.ps1
```

Skrypt otwiera panel pod adresem `http://127.0.0.1:8771/`. Użyj `-NoBrowser`, aby uruchomić samą usługę, `-Port 8780` dla innego portu lub `-Config ŚCIEŻKA` dla innego lokalnego pliku TOML. Opcja `-InstallOnly` przygotowuje środowisko Pythona. Język wybierzesz w nagłówku panelu. Usługę zatrzymasz przez Ctrl+C w terminalu.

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

Otwórz sesję pilota, aby sterować robotem lub uruchomić kamerę. Przed jazdą potwierdź wolne miejsce wokół robota. **STOP** przerywa bieżące polecenie. Zamknięcie pilota może przywrócić autonomię Loony. Aby użyć mikrofonu, przytrzymaj przycisk mówienia. Pokazy używają osobnej sesji i są dostępne po zamknięciu pilota.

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

## Kontrola przed wydaniem

```powershell
.\check.ps1 -Audit
```

Polecenie sprawdza pakiety, testy API i konfiguracji lokalnej, kontrakt OpenAPI, składnię JavaScript, jeśli jest dostępny Node.js, oraz obecność prywatnych plików i nagłówków kluczy PEM w Git. `-Audit` dodatkowo sprawdza zainstalowane pakiety w bazie znanych podatności przez `pip-audit`. Narzędzie audytu trafia do osobnego środowiska `.venv-audit`.

Windows CI uruchamia te same kontrole jako **Windows tests and dependency audit**. Testy robota i protokołu mediów używają symulatorów. [Workflow CI](.github/workflows/ci.yml) · [Zakres audytu pip-audit](https://github.com/pypa/pip-audit)
