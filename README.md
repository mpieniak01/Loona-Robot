# Loona-Robot

The project uses its own LAN client and WebRTC signaling. Device status, steering, camera and two-way audio were verified on a physical Loona running firmware `1.5.22`.

[![Windows CI](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](requirements.txt)
[![OpenAPI 3.1](https://img.shields.io/badge/OpenAPI-3.1-6BA539?logo=openapiinitiative&logoColor=white)](#use-the-api)
[![MIT License](https://img.shields.io/badge/License-MIT-blue)](LICENSE)

[Polska instrukcja](README_PL.md) · [Download ZIP](https://github.com/mpieniak01/Loona-Robot/archive/refs/heads/main.zip)

Loona-Robot is an independent, unofficial project for the KEYi Loona robot. Its local API and web panel let you check your robot's status, drive it, use its camera and two-way audio, and start preset actions from Windows.

![Loona web panel in dark mode with robot status, camera controls, directional controls, and STOP](docs/panel.png)

*The Windows panel shown with example device readings.*

Tested with Loona firmware `1.5.22`. [MIT license](LICENSE)

Thanks to EldoonNemar for the protocol notes that informed our own research and implementation. [project_loona](https://github.com/EldoonNemar/project_loona)

## 1. Get the code

On the repository's GitHub page, select **Code → Download ZIP**. Extract the archive and open PowerShell in the folder containing `start.ps1`.

You can also clone it with Git.

```powershell
git clone https://github.com/mpieniak01/Loona-Robot.git
Set-Location Loona-Robot
```

## 2. Prepare the prerequisites

| Requirement | How to prepare it |
| --- | --- |
| Windows and Python 3.13 | Install Python with the `py` launcher and pip. In a new PowerShell window, check `py -3.13 --version`. [Python on Windows](https://docs.python.org/3.13/using/windows.html) |
| Python packages | The launcher creates a local `.venv` and installs **FastAPI** and **Uvicorn** from [requirements.txt](requirements.txt). Pip installs their dependencies automatically. |
| Browser | Use Chrome or Edge for video and audio. Allow access to the Windows microphone the first time you want to talk through Loona. |

Internet access is needed to download packages. Node.js is used only for the JavaScript syntax check in CI.

## 3. Configure your Loona

1. Pair the robot with your account in Hello Loona. Connect the robot and computer to the same local network. Find the robot's private IP address in your router's device list.
2. Copy the example and edit the local configuration.

   ```powershell
   Copy-Item loona.example.toml loona.local.toml
   ```

3. Set `host` and the verified SHA-256 fingerprint of the robot's **server certificate** in `certificate_sha256`.
4. In `[tls]`, set the paths to the trusted CA (`ca`), a client certificate accepted by your robot (`client_cert`) and its matching private key (`client_key`). Keep these files outside the repository. The example uses `%LOCALAPPDATA%/LoonaRobot/tls`.
5. Reuse the local profile for the linked account. The default is `%LOCALAPPDATA%/LoonaRobot/account.json`. To use another file, set the top-level `profile` path. You can also supply an `[account]` table with the existing `user_id`, `host` and `guide` values.

The repository ships sample settings. You provide the TLS files, verified fingerprint and existing account profile. Pairing in Hello Loona is a separate step. The panel and terminal consume the saved profile and have no KEYi sign-in form. The third-party SDK is no longer required. [Example configuration](loona.example.toml)

### Windows file locations

| File | Used for |
| --- | --- |
| `loona.local.toml` next to `start.ps1` | Robot address and fingerprint, plus paths to the files below. |
| `%LOCALAPPDATA%\LoonaRobot\account.json` | Account authorization after TLS. Contains `user_id`, `host` and `guide`. |
| `%LOCALAPPDATA%\LoonaRobot\tls\ca.pem` | CA used to verify the robot's certificate. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.pem` | Client certificate presented to the robot. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.key` | Matching private key. Keep it local and restrict access to your Windows account. |

Open the Windows user directory by entering `%LOCALAPPDATA%\LoonaRobot` in File Explorer. The TLS filenames above are defaults from the example. Your `[tls]` settings determine which files the app actually loads. If you already have a working profile, keep it when upgrading. Pairing the robot in Hello Loona does not create a Windows profile. A fresh setup needs the existing account metadata and an accepted client credential before it can connect.

## 4. Start the panel

```powershell
.\start.ps1
```

The launcher opens the panel at `http://127.0.0.1:8771/`. Use `-NoBrowser` to run the service alone, `-Port 8780` for another port, or `-Config PATH` for another local TOML file. With `-InstallOnly`, the launcher prepares the Python environment. Select **English** in the header to change the interface language. Press Ctrl+C in the terminal to stop the service.

If Windows policy blocks the PowerShell script, run these commands from the same folder.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m loona_api serve --open-browser
```

## 5. Verify the connection

Choose **Read status** before opening the pilot. The panel shows battery, firmware, volume and operating mode when reported by the robot. To check the files offline or perform a read-only hardware check in the terminal, run:

```powershell
py -3.13 -m loona_status --check-config
py -3.13 -m loona_status
```

Both commands accept `--config PATH`. The offline check verifies the paths, CA, client certificate and matching key. The live read additionally checks the robot's certificate and account authorization. If a file is missing, check the TOML setting named in the error. If the robot does not respond, check that it is awake, that its address is current and that another pilot session is closed. If the fingerprint differs, verify the device before updating the configuration.

Open a pilot session to drive the robot or start the camera. Confirm there is clear space before driving. **STOP** cancels the current command. Closing the pilot session can return Loona to autonomous operation. Hold the talk button to use the microphone. Talent shows use their own session and can be started from the disconnected pilot screen.

## Use the API

The panel provides a local API reference at `/docs` and its OpenAPI 3.1 schema at `/openapi.json`. Commands under `/api/v1` return `202 Accepted` and a `Location` header for the operation status. A successful send describes the protocol operation. The operator verifies physical movement.

```powershell
$loonaApi = 'http://127.0.0.1:8771/api/v1'
Invoke-RestMethod "$loonaApi/capabilities"
$read = Invoke-RestMethod -Method Post "$loonaApi/status/refresh"
Invoke-RestMethod "$loonaApi/operations/$($read.id)"
Invoke-RestMethod "$loonaApi/status"
```

## Pre-release checks

```powershell
.\check.ps1 -Audit
```

This checks package consistency, the API and local configuration tests, the OpenAPI contract, JavaScript syntax when Node.js is available, and Git for private files and PEM certificate and key markers. `-Audit` also checks the installed packages against known vulnerabilities with `pip-audit`. The audit tool runs in a separate `.venv-audit` environment.

Windows CI runs the same checks as **Windows tests and dependency audit**. Robot and media protocol tests use simulated peers. [CI workflow](.github/workflows/ci.yml) · [pip-audit scope](https://github.com/pypa/pip-audit)
