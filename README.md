# Loona-Robot

**Connection options:** The native mode uses our own LAN client, frame codec and WebRTC signaling for status, steering, camera and two-way audio. It runs without `project_loona` and has passed simulator tests. Testing it on a physical Loona still requires a client certificate accepted by the robot. The default compatibility mode uses `project_loona` and has been tested on hardware. [Native LAN connection](#native-lan-connection)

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
| LAN client | For the hardware-tested connection, use revision `8539e662` of `project_loona`. Place it in `%LOCALAPPDATA%\LoonaRobot\project_loona-8539e662` or set `$env:LOONA_SDK_DIR = 'C:\path\to\project_loona'` before launching. The folder should contain `loona\client.py` and `tools\loona_login.py`. |
| Your Loona | Set up the robot in Hello Loona and link it to your own account. Wake the robot and connect it to the same local network as your computer. Find the address in your router's device list. Use an existing local profile or have your KEYi region and sign-in details ready. |

Internet access is needed to download packages and sign in to KEYi. Node.js is used only for the JavaScript syntax check in CI.

You can open the panel before adding the library. Setup reports the missing library when you inspect a device.

## 3. Start the panel

In PowerShell, from the folder containing `start.ps1`, run:

```powershell
.\start.ps1
```

The launcher opens the panel at `http://127.0.0.1:8771/`. Use `.\start.ps1 -NoBrowser` to start the service alone, or `.\start.ps1 -Port 8780` if the default port is busy. Press Ctrl+C in the terminal to stop it. Pick **English** in the header to change the interface language.

Use `.\start.ps1 -InstallOnly` to install dependencies without starting the service. The launcher installs wheels using the versions declared in `requirements.txt`.

If Windows policy blocks the PowerShell script, run these commands from the same folder:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m loona_api serve --open-browser
```

## 4. Connect your Loona

### Set up in the web panel

1. Open **Loona setup**, enter the robot address, then choose **Inspect device**. Verify the displayed certificate fingerprint and confirm the device.
2. Choose **Use existing profile** or sign in to a Hello Loona account linked to the robot. New sign-in asks for the account region, email address and password.
3. Choose **Verify account and connect**. The service verifies the owner profile and reads device status without starting the pilot. For persistent setup, check **Save the profile, address and fingerprint on this computer** before applying.

The application uses the password once to sign in to KEYi. It keeps passwords out of saved profiles and browser storage. Browser password managers have their own settings. The terminal option avoids entering passwords in a web form.

With saving enabled, `loona.local.toml` contains the robot address, fingerprint and account metadata on the computer running the service. Without saving, the selected configuration stays in service memory until shutdown. Any previously saved configuration remains available for the next launch.

### Set up from the terminal

```powershell
.\start.ps1 -Setup -Language en
```

The terminal asks you to verify the robot fingerprint, choose an existing profile or sign in, and decide whether to save. Password entry is hidden. After verification, the same service starts. Add `-NoBrowser` to keep it running without opening a browser window. To change only the robot, reuse the existing account and choose the other device.

### Set up another robot manually

Copy `loona.example.toml` to `loona.local.toml` and enter your robot's address and verified SHA-256 certificate fingerprint. You can read the fingerprint over TLS. The fingerprint command displays it for you to verify and save manually.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m loona_api fingerprint --host YOUR_LOONA_ADDRESS
.\.venv\Scripts\python.exe -m loona_api login
```

Sign-in saves an account profile in your user directory. You can reuse an existing profile for the linked account. Pass `--sdk-dir` to either command to select another local copy of the library, or set `sdk_dir` in the TOML file for the panel.

## 5. Verify the status read

Choose **Read status**. Setup is complete when the panel shows a reading from the robot, such as its firmware version. This check works with the pilot session closed.

If the library is missing, check the `project_loona` folder layout in step 2. If the robot does not respond, check that it is awake and still has the same address, and close earlier pilot sessions in Hello Loona or another panel. If Loona rejects your profile, check its account and your sign-in region. Verify the device again if the fingerprint changes.

After verifying the connection, open a pilot session to use the camera or send commands. Confirm the robot has clear space before driving. **STOP** cancels the current command. Closing the pilot session can return Loona to autonomous operation. For microphone audio, hold the talk button and release it to stop. Talent shows use their own robot session and can be started from the disconnected pilot screen.

## Use the API

The panel provides a local API reference at `/docs` and its OpenAPI 3.1 schema at `/openapi.json`. Commands under `/api/v1` return `202 Accepted` and a `Location` header for the operation status. A successful send describes the protocol operation. The operator verifies physical movement.

```powershell
$loonaApi = 'http://127.0.0.1:8771/api/v1'
Invoke-RestMethod "$loonaApi/capabilities"
$read = Invoke-RestMethod -Method Post "$loonaApi/status/refresh"
Invoke-RestMethod "$loonaApi/operations/$($read.id)"
Invoke-RestMethod "$loonaApi/status"
```

### Native LAN connection

To use the native connection in the web panel, add a `[tls]` section to `loona.local.toml` with local file paths for `ca`, `client_cert` and `client_key`. Use the saved account profile and verified robot fingerprint. Start the panel normally and select **Read status** before opening the pilot. The same `/api/v1` endpoints serve status, controls and media.

Use the [example configuration](loona.example.toml) to keep TLS files in `%LOCALAPPDATA%/LoonaRobot/tls` and reference them from `loona.local.toml`. `ca` is the trusted device CA, `client_cert` is the public client certificate, and `client_key` is its matching private key, authorized for the installation. `certificate_sha256` identifies the robot's server certificate.

```powershell
py -3.13 -m loona_status --check-config
py -3.13 -m loona_status
```

Both commands use the same local configuration as the web panel. The first checks the profile and TLS files offline. The second reads battery, firmware and mode without opening the pilot. Acceptance of the client certificate is verified only during a live connection.

## Pre-release checks

```powershell
.\check.ps1 -Audit
```

This checks package consistency, the API and setup tests, the OpenAPI contract, JavaScript syntax when Node.js is available, and Git for private files and PEM private key markers. `-Audit` also checks the installed packages against known vulnerabilities with `pip-audit`. The audit tool runs in a separate `.venv-audit` environment.

Windows CI runs the same checks as **Windows tests and dependency audit**. Robot and media protocol tests use simulated peers and run without `project_loona`. [CI workflow](.github/workflows/ci.yml) · [pip-audit scope](https://github.com/pypa/pip-audit)
