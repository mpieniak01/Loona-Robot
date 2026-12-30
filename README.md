# Loona-Robot

The project uses its own LAN client and WebRTC signaling. Device status, steering, camera and two-way audio were verified on a physical Loona running firmware `1.5.22`.

[![Windows CI](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mpieniak01/Loona-Robot/actions/workflows/ci.yml)
[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](requirements.txt)
[![OpenAPI 3.1](https://img.shields.io/badge/OpenAPI-3.1-6BA539?logo=openapiinitiative&logoColor=white)](#use-the-api)
[![MIT License](https://img.shields.io/badge/License-MIT-blue)](LICENSE)

[Polska instrukcja](README_PL.md) · [Download ZIP](https://github.com/mpieniak01/Loona-Robot/archive/refs/heads/main.zip)

Loona-Robot is an independent, unofficial project for the KEYi Loona robot. Its local API and web panel let you check your robot's status, drive it, use its camera and two-way audio, and start preset actions from Windows.

![Loona web panel in dark mode with robot status, camera controls, directional controls, and STOP](docs/panel-en.png)

*Pilot view in the dark theme with example device readings.*

The panel has two views, each with a responsive two-column layout on desktop:

- **Pilot** – camera and two-way audio, live status, directional controls, quick actions, head and ear position, and screen brightness.
- **Settings and activity** – local device setup, privacy switches, read-only AI settings, automatic charging and departure, screen playback, shows, and the activity journal.

![Loona settings and activity view with privacy and charging controls](docs/panel-settings-en.png)

*Settings and activity view with example device readings. Both views share the same session controls and STOP (Esc). Switching views preserves the active camera and form drafts. The page scrolls as a whole; the journal can be expanded to show all retained events.*

In an active pilot session, set head pitch and each ear independently. The screen brightness control supports `10–100` and checks the value reported by Loona. On firmware `1.5.22`, writing `0` returned `10`. The position sliders use protocol units.

Tested with Loona firmware `1.5.22`. [MIT license](LICENSE)

## Panel, sign-in, and dependencies

The **Hello Loona account** form, including the region, email, and password fields, comes from Loona-Robot's original web panel. The local API passes those details to this repository's [KEYi client](loona_keyi.py), which signs in directly to the regional KEYi service and creates a profile containing `user_id`, `host`, and `guide`. If you select a saved profile, the panel uses it to authorize with the robot without signing in to KEYi again.

Loona-Robot runs without installing `project_loona`. This repository implements account sign-in, LAN communication, and WebRTC signaling. We credit EldoonNemar's protocol notes as a reference. [project_loona](https://github.com/EldoonNemar/project_loona)

Both the robot connection and KEYi sign-in require locally configured TLS files. A new KEYi sign-in also requires the app-token signing value in a plain-text file named `keyi-signing.key` beside the configured TLS client key. Store one line containing the signing value and keep the file outside the repository. An existing account profile and compatible TLS files from a previous installation can be reused without the signing file. See [Windows file locations](#windows-file-locations).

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

1. Pair the robot with your account in Hello Loona. Connect the robot and computer to the same network. Find the robot's address in the router's device list.
2. Prepare the local TLS files: a trusted CA, a client certificate accepted by Loona, and the matching private key. The table below lists the default paths. To use other paths, set them in the `[tls]` section of `loona.local.toml`. [Example configuration](loona.example.toml)
3. Start the panel and open **Settings and activity → Loona setup**. On a first launch the setup view opens automatically. Enter the address, select **Inspect device**, and confirm the displayed fingerprint.
4. Select a saved account or enter your Hello Loona region, email address, and password. To keep the settings between runs, select the option to save them before connecting. The panel verifies the account on the robot before saving its address, fingerprint, and profile to TOML.

Use `.\start.ps1 -Setup` to complete setup in the terminal. For the individual commands below, first run `.\start.ps1 -InstallOnly`. The command `.\.venv\Scripts\python.exe -m loona_api login` signs in to KEYi and saves a separate account profile. Use `.\.venv\Scripts\python.exe -m loona_api fingerprint --host ADDRESS` to read the robot's fingerprint. Signing in to a new account requires access to the KEYi service. The password is only used for the sign-in request.

### Windows file locations

| File | Used for |
| --- | --- |
| `loona.local.toml` next to `start.ps1` | Robot address and fingerprint, plus paths to the files below. |
| `%LOCALAPPDATA%\LoonaRobot\account.json` | Account authorization after TLS. Contains `user_id`, `host` and `guide`. |
| `%LOCALAPPDATA%\LoonaRobot\tls\ca.pem` | CA used for TLS connections to Loona and KEYi. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.pem` | Client certificate presented to the robot. |
| `%LOCALAPPDATA%\LoonaRobot\tls\client.key` | Matching private key. Keep it local and restrict access to your Windows account. |
| `%LOCALAPPDATA%\LoonaRobot\tls\keyi-signing.key` | App-token signing value for a new KEYi sign-in. Keep it private alongside the TLS client key. |

Open the Windows user directory by entering `%LOCALAPPDATA%\LoonaRobot` in File Explorer. To use a different JSON profile, set `profile` in TOML. An `[account]` section in TOML takes precedence over the JSON profile.

## 4. Start the panel

```powershell
.\start.ps1
```

The launcher opens the panel at [http://127.0.0.1:8780/](http://127.0.0.1:8780/). The panel and API share port `8780`. Use `-NoBrowser` to start the service without opening a browser, or `-Config PATH` for a different local TOML file. With `-InstallOnly`, the launcher prepares the Python environment. Select **English** in the header to change the interface language. Press Ctrl+C in the terminal to stop the service.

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

Open a pilot session to drive the robot or start the camera. Confirm there is clear space before driving. **STOP** cancels the current command. Closing the pilot session can return Loona to autonomous operation. Hold the talk button to use the microphone. Talent shows use their own session and can be started under **Settings and activity → Screen and shows** after closing the pilot.

For JPG or MP4 playback, keep Loona on the floor with space around it. Playback
requires an idle drive and briefly leaves pilot mode to enter Blockly. The final
panel's mode transition still needs acceptance on the physical robot.

## Charging and automatic pilot recovery

Under **Settings and activity → Autonomy and charging**, the operator can configure automatic or idle charging,
battery thresholds, charging priority, automatic departure, greeting departure,
and quiet hours. Updated settings are read back from the robot.

Enable automatic departure and set its battery threshold to start a charging
cycle from a stopped pilot with audio/video closed. Confirm that the station
is ready, the path is clear and the robot is supervised. The cycle releases
the pilot for firmware-controlled docking. Say “Hello Loona, go to charging”
or wait for automatic docking. The backend checks the charging mode (18000),
tolerates network loss during charging, and waits for two fresh observations
of departure at or above the configured threshold. It then opens the pilot
and sends STOP. The cycle keeps running if the web page is closed, provided
the backend remains running. The panel displays the last confirmed battery.
The pilot header shows charging progress and links to the charging view. Use **Cancel and recover pilot** to request early recovery.

The corresponding endpoints are `POST /api/v1/settings/recharge`,
`POST /api/v1/charging/start` (with `operator_ready: true`),
`POST /api/v1/charging/cancel` and `GET /api/v1/status`.

## Use the API

The panel provides a local API reference at `/docs` and its OpenAPI 3.1 schema at `/openapi.json`. Commands under `/api/v1` return `202 Accepted` and a `Location` header for the operation status. A successful send describes the protocol operation. The operator verifies physical movement.

For a wheel pulse, include the latest non-null `movement_token` from `GET /api/v1/status` in `POST /api/v1/movements` with `direction` and `operator_ready: true`. The current session issues the token for up to 1.5 seconds. The first accepted pulse, STOP or close invalidates every outstanding token. The first wheel command must also start within 350 ms of submission to the pilot. Never retry a movement automatically. A separate thread attempts STOP on the same connection at the end of the pulse. Process failure, transport loss or a blocked write can prevent delivery.

```powershell
$loonaApi = 'http://127.0.0.1:8780/api/v1'
Invoke-RestMethod "$loonaApi/capabilities"
$read = Invoke-RestMethod -Method Post "$loonaApi/status/refresh"
Invoke-RestMethod "$loonaApi/operations/$($read.id)"
Invoke-RestMethod "$loonaApi/status"
```

## Reuse in Venom

This repository publishes the `loona-robot` Python package. Use the `http` extra for the shared API router and Web Pilot assets. Venom loads the package in its own backend process and supplies one `LoonaController` for the robot. The controller reads the local configuration without opening a robot session at startup.

SDK 0.3.0 supports sending a head target (300–550 protocol units) together with wheel commands during supervised Venom XR driving. The session loop checks the current deadline before each send. STOP keeps the last transmitted head position and discards queued changes. The standalone panel retains its existing short movements. Combined driving and camera control have been tested with a simulated transport only.

The shared router rejects cross-origin state changes. Hosts must still restrict access to authorized operators and preserve the original browser origin when proxying requests. Requests from CLI clients may omit the Origin header.

The standalone launcher serves the same controller and Web Pilot on port `8780`. Use it for a demo or independent troubleshooting. Close the standalone service before connecting the same robot through Venom.

## Pre-release checks

```powershell
.\check.ps1 -Audit
```

This checks package consistency, the API and local configuration tests, the OpenAPI contract, JavaScript syntax when Node.js is available, and Git for private files and PEM certificate and key markers. `-Audit` also checks the installed packages against known vulnerabilities with `pip-audit`. The audit tool runs in a separate `.venv-audit` environment.

Windows CI runs the same checks as **Windows tests and dependency audit**. Robot and media protocol tests use simulated peers. [CI workflow](.github/workflows/ci.yml) · [pip-audit scope](https://github.com/pypa/pip-audit)

A manual STOP also preserves the last head and ear positions. Use the pose controls to reset them.
