"use strict";

const byId = id => document.getElementById(id);
const setting = name => document.querySelector('meta[name="loona-' + name + '"]').content;
const apiPrefix = setting("api-prefix");
const passiveStatus = setting("passive-status") === "true";
const standaloneSetup = setting("standalone-setup") === "true";
const language = byId("language");
language.value = loonaLanguage;
byId("api-doc-link").href = "./docs?lang=" + loonaLanguage;
language.addEventListener("change", () => {
  try { localStorage.setItem("loona.language", language.value); } catch {}
  const url = new URL(location.href);
  url.searchParams.set("lang", language.value);
  location.replace(url);
});
const theme = byId("theme");
theme.value = document.documentElement.dataset.theme || "system";
theme.addEventListener("change", () => {
  const choice = theme.value;
  if (choice === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = choice;
  try { localStorage.setItem("loona.theme", choice); } catch {}
});

const tabs = [byId("pilot-tab"), byId("settings-tab")];
function selectTab(selected, focus = false) {
  for (const tab of tabs) {
    const active = tab === selected;
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    byId(tab.getAttribute("aria-controls")).hidden = !active;
  }
  if (focus) selected.focus();
}
for (const tab of tabs) {
  tab.onclick = () => selectTab(tab);
  tab.addEventListener("keydown", event => {
    const targets = {ArrowLeft: tabs[1 - tabs.indexOf(tab)], ArrowRight: tabs[1 - tabs.indexOf(tab)], Home: tabs[0], End: tabs[1]};
    if (!targets[event.key]) return;
    event.preventDefault();
    selectTab(targets[event.key], true);
  });
}
byId("charge-overview").onclick = () => selectTab(tabs[1], true);

const ready = byId("operator-ready");
const poseControls = byId("pose-controls");
const brightness = byId("brightness");
const brightnessOutput = byId("brightness-control").querySelector("output");
const poseInputs = [...poseControls.querySelectorAll("input")];
const player = byId("media-player");
const note = byId("note");
const displayFile = byId("display-file");
const displayForm = byId("display-form");
const displayStatus = byId("display-status");
const DISPLAY_MAX_BYTES = 8 * 1024 * 1024;
const delay = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const axes = [...document.querySelectorAll("[data-direction]")];
const waiting = new Set();
const phaseLabel = {
  idle: tr("Loona rozłączona"),
  reading: tr("Odczyt stanu"),
  connecting: tr("Łączenie z Looną"),
  active: tr("Pilot połączony"),
  "dance-starting": tr("Otwieranie pokazu"),
  dancing: tr("Tryb pokazu"),
};
const clock = new Intl.DateTimeFormat(loonaLanguage === "en" ? "en-GB" : "pl-PL",
  { hour: "2-digit", minute: "2-digit", second: "2-digit" });
let state;
let capabilities;
let connected = false;
let statusChecked = false;
let statusRequest;
let journalKey = "";
let journalExpanded = false;
let wantsMediaUntil = 0;
let ownedMediaId;
let mountedMediaId;
let configuration;
let setupRequest = 0;
let ownedSessionId;
let nextHeartbeatAt = 0;
let inspectedHost;
let inspecting = false;
let applyingSetup = false;
let displayRun;

function writeText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

function feedback(message, level = "error") {
  const element = byId("feedback");
  element.textContent = message;
  element.dataset.level = level;
  element.hidden = !message;
}

function timeText(value) {
  const date = new Date(value);
  return value && Number.isFinite(date.getTime()) ? clock.format(date) : "—";
}

async function request(path, method = "GET", data, timeout = 4000, contentType = "application/json") {
  const options = { method, cache: "no-store", signal: AbortSignal.timeout(timeout) };
  if (data !== undefined) {
    options.headers = { "Content-Type": contentType };
    if (path.startsWith("/setup/")) options.headers["X-Loona-Setup"] = "1";
    options.body = contentType === "application/json" ? JSON.stringify(data) : data;
  }
  const response = await fetch(apiPrefix + path, options);
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : body?.title;
    const error = new Error(robotText(detail) || tr("Panel odrzucił polecenie."));
    error.code = body?.code;
    error.status = response.status;
    throw error;
  }
  return body;
}

function renderTelemetry() {
  const detail = state?.readings;
  const posture = (connected ? state?.posture : null) ?? detail?.posture;
  const mode = (connected ? state?.mode : null) ?? detail?.mode;
  const time = timeText(detail?.time);
  writeText(byId("battery"), Number.isFinite(detail?.battery) ? `${detail.battery}%` : "—");
  writeText(byId("mode"), mode === 1000 ? "Pilot" : mode === 100000 ? tr("Pokaz") : String(mode ?? "—"));
  writeText(byId("posture"), ({ 40000: tr("Złożona"), 50000: tr("Gotowa") })[posture] ?? "—");
  writeText(byId("firmware"), detail?.firmware ?? "—");
  writeText(byId("volume"), String(detail?.volume ?? "—"));
  const fresh = time !== "—" && connected && state?.phase === "active" &&
    Number.isFinite(detail?.age_seconds) && detail.age_seconds < 20;
  writeText(byId("sample-time"), time === "—" ? tr("Czeka na odczyt") : `${fresh ? tr("Aktualny") : tr("Ostatni")} · ${time}`);
}

const settingsGroups = [
  ["Prywatność", {
    camera: "Kamera", microphone: "Mikrofon", voice_interaction: "Interakcja głosowa producenta",
    ai_draw: "Rysowanie AI",
  }],
  ["Funkcje AI i interakcja", {
    ai_chat: "Czat AI", image_text: "Rozpoznawanie obrazu", image_text_chat: "Rozmowa o obrazie",
    auto_gpt: "Automatyczne GPT", listen_actively: "Aktywne słuchanie",
    face_recognition: "Rozpoznawanie twarzy", voice: "Głos",
  }],
  ["Autonomia i ładowanie", {
    is_auto_recharge: "Automatyczne ładowanie", is_no_inter_auto_recharge: "Ładowanie przy braku interakcji",
    is_auto_drive_out: "Automatyczne opuszczanie stacji", is_hello_auto_drive_out: "Wyjazd po przywitaniu",
    recharge_battery: "Próg baterii do ładowania", recharge_minutes: "Czas do ładowania (min)",
    recharge_priority: "Priorytet ładowania", auto_exit_charge_max_battery: "Próg baterii do automatycznego wyjazdu",
    hello_exit_charge_max_battery: "Próg wyjazdu po przywitaniu", not_disturb_start_time: "Nie przeszkadzać od",
    not_disturb_end_time: "Nie przeszkadzać do", recharge_failed_twice_paths: "Trasy z dwoma nieudanymi próbami ładowania",
  }],
];
const settingsRows = new Map();
for (const [heading, labels] of settingsGroups) {
  const group = document.createElement("section");
  group.className = "settings-group";
  const title = document.createElement("h3");
  title.textContent = tr(heading);
  const list = document.createElement("dl");
  for (const [key, label] of Object.entries(labels)) {
    const row = document.createElement("div");
    const term = document.createElement("dt");
    term.textContent = tr(label);
    const value = document.createElement("dd");
    const text = document.createElement("span");
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "setting-switch";
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-label", tr(label));
    toggle.hidden = toggle.disabled = true;
    toggle.onclick = () => {
      if (toggle.disabled) return;
      const enabled = state.readings.settings[key];
      if (!capabilities?.recharge_settings?.includes(key) && enabled && !window.confirm(tr("Wyłączyć funkcję? Może to ograniczyć podgląd, komunikację lub rozpoznawanie otoczenia przez Loonę."))) return;
      if (capabilities?.recharge_settings?.includes(key)) void setRecharge(key, !enabled);
      else void setPrivacy(key, !enabled);
    };
    const input = document.createElement(key === "recharge_priority" ? "select" : "input");
    if (input.tagName === "SELECT") input.append(new Option(tr("Zabawa"), "0"), new Option(tr("Ładowanie"), "1"));
    else input.type = key.startsWith("not_disturb_") ? "time" : "number";
    input.setAttribute("aria-label", tr(label));
    input.hidden = true;
    const save = document.createElement("button");
    save.type = "button";
    save.className = "button";
    save.textContent = tr("Zapisz");
    save.hidden = true;
    save.onclick = () => {
      if (save.disabled || !input.reportValidity() || !input.value) return;
      const parts = input.value.split(":").map(Number);
      void setRecharge(key, input.type === "time" ? parts[0] * 3600 + parts[1] * 60 : Number(input.value));
    };
    const updateSave = () => {
      save.disabled = input.disabled || !input.value || !input.checkValidity() || input.value === input.dataset.confirmedValue;
    };
    input.addEventListener("input", updateSave);
    input.addEventListener("change", updateSave);
    value.append(text, toggle, input, save);
    row.append(term, value);
    list.append(row);
    settingsRows.set(key, {text, toggle, input, save});
  }
  if (heading === "Autonomia i ładowanie") {
    group.append(list);
    byId("charging-settings").append(group);
  } else {
    group.append(title, list);
    byId("settings-groups").append(group);
  }
}

function renderSettings(actualPilot, busy) {
  const supported = Array.isArray(capabilities?.privacy_switches) && capabilities.privacy_switches.length > 0;
  const rechargeSupported = Array.isArray(capabilities?.recharge_settings) && capabilities.recharge_settings.length > 0;
  const settings = state?.readings?.settings;
  const stopped = actualPilot && state.drive_state === "stop_sent";
  const cycle = state?.charge_cycle;
  const chargingActive = cycle && ["releasing", "waiting_for_dock", "charging", "recovering"].includes(cycle.phase);
  byId("charging-cycle").hidden = !capabilities?.charging_cycle;
  byId("charging-start").hidden = !!chargingActive;
  byId("charging-start").disabled = !stopped || !!busy || !!state?.media || !!state?.media_stopping || settings?.is_auto_drive_out !== true;
  byId("charging-cancel").hidden = !chargingActive;
  byId("charging-cancel").disabled = !connected || waiting.has("charge");
  writeText(byId("charging-status"), cycle ? robotText(cycle.detail) + (cycle.battery == null ? "" : ` · ${tr("Ostatnio potwierdzona bateria")}: ${cycle.battery}% / ${cycle.target_battery}%`) : "");
  byId("settings-groups").hidden = !supported;
  byId("settings-hint").hidden = !supported;
  byId("settings-refresh").disabled = !supported || !stopped || !!busy;
  byId("charging-settings").hidden = !rechargeSupported;
  byId("charging-hint").hidden = !rechargeSupported;
  byId("charging-refresh").disabled = !rechargeSupported || !stopped || !!busy;
  writeText(byId("settings-status"), !capabilities ? tr("Oczekiwanie na ustawienia Loony.") :
    !supported ? tr("Odczyt ustawień wymaga zaktualizowanego API.") :
    !settings ? tr("Brak danych z urządzenia.") :
    !connected || !actualPilot ? tr("Ostatni odczyt ustawień.") :
    waiting.has("privacy") ? tr("Oczekiwanie na potwierdzenie Loony…") : "");
  for (const [key, {text, toggle, input, save}] of settingsRows) {
    const value = settings?.[key];
    const recharge = Array.isArray(capabilities?.recharge_settings) && capabilities.recharge_settings.includes(key);
    const editable = (capabilities?.privacy_switches?.includes(key) || recharge) && typeof value === "boolean";
    const limits = capabilities?.recharge_limits?.[key];
    const numeric = recharge && limits && (typeof value === "number" || typeof value === "string" && /^\d+$/.test(value));
    input.hidden = save.hidden = !numeric;
    input.disabled = !numeric || !stopped || !!busy;
    if (numeric && input.dataset.source !== String(value)) {
      input.dataset.source = String(value);
      if (input.tagName === "INPUT") {
        input.min = input.type === "number" ? limits.min : "00:00";
        input.max = input.type === "number" ? limits.max : "23:59";
      }
      input.value = input.type === "time" ? `${String(Math.floor(Number(value) / 3600) % 24).padStart(2,"0")}:${String(Math.floor(Number(value) / 60) % 60).padStart(2,"0")}` : String(value);
      input.dataset.confirmedValue = input.value;
    }
    save.disabled = input.disabled || !input.value || !input.checkValidity() || input.value === input.dataset.confirmedValue;
    const label = typeof value === "boolean" ? tr(value ? "Wł." : "Wył.") : String(value ?? "—");
    text.hidden = numeric;
    toggle.hidden = !editable;
    toggle.disabled = !editable || !stopped || !!busy;
    writeText(text, label);
    if (editable) {
      toggle.setAttribute("aria-checked", String(value));

    }
  }
}

async function setRecharge(key, value) {
  await setPrivacy(key, value, true);
}

async function setPrivacy(key, enabled, recharge = false) {
  if (waiting.has("privacy")) return;
  waiting.add("privacy");
  feedback("");
  render();
  try {
    let operation = await request(recharge ? "/settings/recharge" : "/settings/privacy", "POST", recharge ? {settings: {[key]: enabled}} : {key, enabled});
    const deadline = Date.now() + 8000;
    while (["queued", "sent"].includes(operation?.state) && Date.now() < deadline) {
      await delay(350);
      operation = await request("/operations/" + encodeURIComponent(operation.id));
    }
    if (statusRequest) await statusRequest;
    await loadStatus();
    if (operation?.state !== "confirmed") {
      const detail = ["failed", "cancelled"].includes(operation?.state) && robotText(operation.detail);
      throw new Error(detail || tr("Nie udało się potwierdzić polecenia."));
    }
    feedback(recharge ? tr("Loona potwierdziła ustawienia ładowania.") : tr("Loona potwierdziła ustawienie prywatności."), "info");
  } catch (error) {
    feedback(error.message || tr("Nie udało się potwierdzić polecenia."));
  } finally {
    waiting.delete("privacy");
    render();
  }
}

byId("settings-refresh").onclick = () => execute("refresh", () => request("/status/refresh", "POST"));
byId("charging-refresh").onclick = byId("settings-refresh").onclick;

function renderMedia(pilotReady) {
  const media = connected ? state?.media : null;
  if (media && !ownedMediaId && wantsMediaUntil > Date.now()) {
    ownedMediaId = media.id;
    wantsMediaUntil = 0;
  }
  if (connected && ownedMediaId !== media?.id) ownedMediaId = undefined;
  const own = !!media && media.id === ownedMediaId;
  const shown = own ? media.id : undefined;
  if (shown !== mountedMediaId) {
    if (shown) player.src = "./media/?peer=" + encodeURIComponent(shown) + "&api=v1&lang=" + loonaLanguage;
    else player.removeAttribute("src");
    mountedMediaId = shown;
  }
  player.hidden = !shown;
  byId("camera-empty").hidden = !!shown;

  const stale = own && media.frame_age_seconds >= 2.5;
  const starting = !media && wantsMediaUntil > Date.now();
  const mediaLabel = {
    connecting: tr("Łączenie z kamerą"),
    accepted: tr("Łączenie obrazu i dźwięku"),
    connected: Number.isFinite(media?.frame_age_seconds) ? tr("Połączone") : tr("Oczekiwanie na obraz"),
  };
  writeText(byId("media-state"), stale ? tr("Obraz utracony") :
    own ? mediaLabel[media.phase] ?? tr("Łączenie") :
    media ? tr("Aktywne w innym widoku") : starting ? tr("Otwieranie podglądu") : tr("Wyłączone"));
  writeText(byId("camera-placeholder"), media ? tr("Podgląd działa w innym widoku.") :
    starting ? tr("Loona otwiera kamerę…") :
    pilotReady ? tr("Uruchom podgląd, aby zobaczyć obraz i włączyć dźwięk.") :
    tr("Otwórz sesję pilota, aby uruchomić podgląd."));
  const toggle = byId("media-toggle");
  writeText(toggle, media ? tr("Zamknij podgląd") : tr("Uruchom podgląd"));
  toggle.disabled = !pilotReady || !!displayRun || waiting.has("media") || starting || (!media && !capabilities?.media?.video);
  byId("restart-media").hidden = !stale;
  byId("restart-media").disabled = toggle.disabled;
}

function renderJournal() {
  const events = state?.events || [];
  byId("download").disabled = events.length === 0;
  byId("save-note").disabled = !connected || !note.value.trim() || waiting.has("note");
  const key = journalExpanded + ":" + events.map(event => event.id).join(",");
  const toggle = byId("journal-toggle");
  toggle.hidden = events.length <= 8;
  toggle.setAttribute("aria-expanded", String(journalExpanded));
  writeText(toggle, tr(journalExpanded ? "Pokaż ostatnie" : "Pokaż wszystkie"));
  if (key === journalKey) return;
  journalKey = key;
  byId("journal-empty").hidden = !!events.length;
  const items = (journalExpanded ? events.slice() : events.slice(-8)).reverse().map(event => {
    const item = document.createElement("li");
    const time = document.createElement("time");
    time.dateTime = event.time;
    time.textContent = timeText(event.time);
    const description = document.createElement("span");
    description.textContent = robotText(event.message);
    item.append(time, description);
    return item;
  });
  byId("journal").replaceChildren(...items);
}

byId("journal-toggle").onclick = () => {
  journalExpanded = !journalExpanded;
  renderJournal();
};

function render() {
  const phase = state?.phase;
  const active = connected && phase === "active";
  const idle = connected && phase === "idle";
  const chargeActive = state?.charge_cycle && ["releasing", "waiting_for_dock", "charging", "recovering"].includes(state.charge_cycle.phase);
  const actualPilot = active && state.mode === 1000 && !chargeActive;
  const busy = waiting.has("session") || waiting.has("command") || waiting.has("refresh") ||
    waiting.has("stop") || waiting.has("privacy") || waiting.has("charge") || !!displayRun || state?.busy;
  const checked = ready.checked;
  const folded = state?.posture === 40000;
  const session = byId("session");
  const connection = byId("session-status");
  writeText(connection, connected ? phaseLabel[phase] ?? tr("Odczyt stanu") :
    statusChecked ? tr("Brak łączności z panelem") : tr("Łączenie z panelem"));
  connection.dataset.tone = !connected ? "error" : chargeActive ? "working" : active ? "active" : idle ? "" : "working";
  const chargeOverview = byId("charge-overview");
  chargeOverview.hidden = !connected || !chargeActive;
  if (chargeActive) {
    const cycle = state.charge_cycle;
    writeText(chargeOverview, tr("Ładowanie") + (cycle.battery == null ? "" : " · " + cycle.battery + "% / " + cycle.target_battery + "%"));
  }
  writeText(session, phase && phase !== "idle" && phase !== "reading" ? tr("Zamknij sesję") : tr("Otwórz sesję"));
  const needsSetup = standaloneSetup ? configuration?.configured === false : !configuration?.configured;
  session.disabled = !connected || !!chargeActive || needsSetup || phase === "reading" || waiting.has("session");
  byId("read-state").disabled = needsSetup || !!chargeActive || !(idle || active) || !!busy;
  byId("stop").disabled = !connected || (!chargeActive && (!phase || phase === "idle" || phase === "reading")) || waiting.has("stop");
  byId("stop-global").disabled = byId("stop").disabled;
  writeText(byId("drive-state"), !connected || phase !== "active" ? tr("Stan kół nieznany") :
    ({ moving: tr("Polecenie jazdy wysłane"), stop_sent: tr("STOP wysłany") })[state.drive_state] ??
    tr("Stan kół nieznany"));
  for (const button of axes) {
    button.disabled = !actualPilot || !checked || !!busy || folded ||
      !state?.movement_token || !capabilities?.movements?.includes(button.dataset.direction);
  }
  for (const button of byId("presets").querySelectorAll("button")) {
    button.disabled = !actualPilot || !checked || !!busy || folded;
  }
  byId("brightness-control").hidden = !capabilities?.brightness;
  const level = state?.readings?.brightness;
  brightness.disabled = !actualPilot || !!busy || level == null;
  if (level != null && brightness.dataset.reading !== String(level)) {
    brightness.dataset.reading = brightness.value = String(level);
    brightnessOutput.value = brightness.value;
  }
  poseControls.hidden = !capabilities?.pose;
  poseControls.disabled = !actualPilot || !checked || !!busy || folded;
  for (const input of poseInputs) {
    const axis = input.dataset.poseAxis;
    const target = state?.pose?.[axis] ?? capabilities?.pose?.[axis]?.home;
    if (target !== undefined && String(target) !== input.dataset.sent) {
      input.dataset.sent = input.value = String(target);
      input.parentElement.querySelector("output").value = input.value;
    }
  }
  byId("stand").hidden = !actualPilot || !folded;
  byId("stand").disabled = !actualPilot || !folded || !checked || !!busy;
  displayForm.hidden = !capabilities?.blockly_display;
  const cameraElsewhere = !!state?.media && ownedMediaId !== state.media.id && wantsMediaUntil <= Date.now();
  displayFile.disabled = !actualPilot || !!busy || cameraElsewhere;
  byId("display-send").disabled = displayFile.disabled || !displayFile.files.length;
  if (actualPilot && cameraElsewhere && !busy) {
    displayFeedback(tr("Zamknij podgląd w innym widoku przed wysłaniem pliku."), "hint");
  } else if (displayStatus.dataset.level === "hint") {
    displayFeedback("");
  }
  byId("show-number").disabled = !idle || !capabilities?.shows?.length;
  byId("show-start").disabled = needsSetup || !idle || !!busy || !capabilities?.shows?.length;
  writeText(byId("show-help"), active ? tr("Zamknij sesję pilota przed pokazem.") : tr("Po kliknięciu panel połączy się z Looną i poczeka na potwierdzenie trybu pokazu."));
  renderTelemetry();
  renderSettings(actualPilot, busy);
  renderMedia(actualPilot && (!busy || !!state?.media));
  renderJournal();
}

function loadStatus() {
  if (!statusRequest) {
    statusRequest = request("/status", "GET", undefined, 2800).then(result => {
      if (state?.phase !== "idle" && result.phase === "idle") ready.checked = false;
      state = result;
      connected = true;
    }).catch(() => {
      connected = false;
      ready.checked = false;
      wantsMediaUntil = 0;
      ownedMediaId = undefined;
    }).finally(() => {
      statusChecked = true;
      statusRequest = undefined;
      render();
    });
  }
  return statusRequest;
}

async function loadCapabilities() {
  try {
    capabilities = await request("/capabilities");
    byId("presets").replaceChildren(...capabilities.actions.map(action => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "button";
      button.textContent = tr(action.label);
      button.onclick = () => execute("command", () => request("/actions", "POST", {
        action: action.id, operator_ready: ready.checked,
      }));
      return button;
    }));
    if (capabilities.brightness) {
      brightness.min = capabilities.brightness.min;
      brightness.max = capabilities.brightness.max;
      delete brightness.dataset.reading;
    }
    for (const input of poseInputs) {
      const limits = capabilities.pose?.[input.dataset.poseAxis];
      if (limits) {
        input.min = limits.min;
        input.max = limits.max;
        delete input.dataset.sent;
      }
    }
    byId("show-number").replaceChildren(...capabilities.shows.map(number => new Option(`${tr("Wariant")} ${number}`, number)));
    render();
  } catch {
    setTimeout(loadCapabilities, 2500);
  }
}

let operationRevision = 0;

async function observeOperation(operation, revision) {
  const until = Date.now() + 8000;
  while (operation?.id && ["queued", "sent"].includes(operation.state) && Date.now() < until) {
    await new Promise(resolve => setTimeout(resolve, 450));
    if (revision !== operationRevision) return;
    try {
      operation = await request("/operations/" + encodeURIComponent(operation.id));
    } catch {
      return;
    }
  }
  if (revision === operationRevision && operation?.state === "failed") {
    feedback(robotText(operation.detail) || tr("Nie udało się potwierdzić polecenia."));
  }
}

async function execute(key, operation) {
  if (waiting.has(key)) return false;
  const revision = ++operationRevision;
  waiting.add(key);
  feedback("");
  render();
  try {
    const accepted = await operation();
    // Discard any poll started before the pilot accepted this command.
    if (statusRequest) await statusRequest;
    if (state) state.movement_token = null;
    await loadStatus();
    void observeOperation(accepted, revision);
    return true;
  } catch (error) {
    if (revision === operationRevision) {
      feedback(error?.name === "TimeoutError" ? tr("Panel nie odpowiedział na czas.") :
        error instanceof TypeError ? tr("Nie udało się połączyć z panelem.") : error.message);
    }
    return false;
  } finally {
    waiting.delete(key);
    render();
  }
}

byId("charging-start").onclick = () => {
  if (window.confirm(tr("Loona zostanie zwolniona do autonomicznego dokowania. Potwierdź wolny przejazd, gotową stację i nadzór nad robotem."))) {
    void execute("charge", () => request("/charging/start", "POST", {operator_ready: true}));
  }
};
byId("charging-cancel").onclick = () => void execute("charge", () => request("/charging/cancel", "POST"));

async function openMedia() {
  wantsMediaUntil = Date.now() + 18000;
  try {
    return await request("/media", "POST");
  } catch (error) {
    wantsMediaUntil = 0;
    throw error;
  }
}

function closeMedia(id) {
  wantsMediaUntil = 0;
  return request("/media/" + encodeURIComponent(id), "DELETE");
}

function toggleMedia() {
  return execute("media", () => state.media ? closeMedia(state.media.id) : openMedia());
}

function displayFeedback(message, level = "info") {
  writeText(displayStatus, message);
  displayStatus.dataset.level = level;
}

async function observeDisplay(run, operation) {
  const deadline = Date.now() + 60000;
  while (run === displayRun && ["queued", "sent", "confirmed"].includes(operation?.state) &&
      Date.now() < deadline) {
    if (operation.state === "confirmed") displayFeedback(tr("Loona wyświetla plik…"));
    await delay(450);
    if (run !== displayRun) return;
    try {
      operation = await request("/operations/" + encodeURIComponent(operation.id));
    } catch (error) {
      if (error.status && error.status < 500 && error.status !== 408 && error.status !== 429) throw error;
    }
  }
  return operation;
}

async function restoreDisplayCamera(run, result, failed) {
  // A poll started during playback can still contain the camera that Blockly closed.
  await statusRequest;
  const pilotDeadline = Date.now() + 12000;
  while (run === displayRun) {
    await run.closing;
    if (run !== displayRun) return;
    await loadStatus();
    if (connected && state.phase === "active" && state.mode === 1000 && !state.busy) break;
    if ((connected && state.phase === "idle") || Date.now() >= pilotDeadline) break;
    await delay(350);
  }
  await run.closing;
  if (run !== displayRun) return;
  if (!connected || state.phase !== "active" || state.mode !== 1000 || state.busy) {
    displayFeedback([result, tr("Nie udało się przywrócić pilota.")].join(" "), "error");
    return;
  }
  if (!run.mediaId || state.media) {
    displayFeedback(result, failed ? "error" : "info");
    return;
  }

  displayFeedback([result, tr("Przywracanie podglądu…")].join(" "), failed ? "error" : "info");
  try {
    await openMedia();
    const deadline = Date.now() + 18000;
    while (run === displayRun && Date.now() < deadline) {
      await loadStatus();
      if (run !== displayRun) return;
      if (!connected || state.phase !== "active") break;
      const media = state.media;
      if (media && media.id === ownedMediaId && media.id !== run.mediaId &&
          media.phase === "connected" && Number.isFinite(media.frame_age_seconds) &&
          media.frame_age_seconds < 2.5) {
        displayFeedback([result, tr("Podgląd został przywrócony.")].join(" "), failed ? "error" : "info");
        return;
      }
      await delay(350);
    }
  } catch {
    // Report restoration separately from playback.
  }
  if (run === displayRun) {
    displayFeedback([result, tr("Nie udało się przywrócić obrazu z kamery.")].join(" "), "error");
  }
}

async function showDisplayFile() {
  const file = displayFile.files[0];
  const type = /\.jpe?g$/i.test(file.name) ? "image/jpeg" : /\.mp4$/i.test(file.name) ? "video/mp4" : null;
  if (!type || !file.size) return displayFeedback(tr("Wybierz plik JPG lub MP4."), "error");
  if (file.size > DISPLAY_MAX_BYTES) return displayFeedback(tr("Plik przekracza 8 MiB."), "error");

  const run = {mediaId: ownedMediaId};
  displayRun = run;
  displayFeedback(tr("Wysyłanie pliku…"));
  render();
  try {
    let result;
    let failed = false;
    try {
      const accepted = await request("/blockly/display", "POST", file, 10000, type);
      const operation = await observeDisplay(run, accepted);
      failed = operation?.state !== "completed";
      const detail = ["failed", "cancelled"].includes(operation?.state) && robotText(operation.detail);
      result = failed ? detail || tr("Nie udało się potwierdzić wyświetlenia.") :
        tr("Loona zakończyła wyświetlanie.");
    } catch (error) {
      failed = true;
      result = error.status ? error.message : tr("Nie udało się potwierdzić wyświetlenia.");
    }
    if (run === displayRun) await restoreDisplayCamera(run, result, failed);
  } finally {
    if (run === displayRun) {
      displayRun = undefined;
      render();
    }
  }
}

function restartMedia() {
  return execute("media", async () => {
    const closing = state.media.id;
    await closeMedia(closing);
    const deadline = Date.now() + 3600;
    do {
      await new Promise(resolve => setTimeout(resolve, 220));
      await loadStatus();
      if (!connected) throw new Error(tr("Utracono połączenie z panelem."));
      if (!state.media) return openMedia();
      if (state.media.id !== closing) throw new Error(tr("Otworzono podgląd w innym widoku."));
    } while (Date.now() < deadline);
    throw new Error(tr("Podgląd jest jeszcze zamykany. Spróbuj ponownie za chwilę."));
  });
}

byId("stop-global").onclick = stop;

function stop() {
  if (!byId("stop").disabled) execute("stop", () => request("/stop", "POST"));
}

function escape(event) {
  if (event.key === "Escape" && !event.repeat) stop();
}

async function openSession(path, data) {
  const operation = await request(path, "POST", data);
  if (passiveStatus) {
    ownedSessionId = operation.id;
    nextHeartbeatAt = 0;
  }
  return operation;
}

byId("session").onclick = () => execute("session", async () => {
  if (state.phase === "idle") return openSession("/pilot");
  const run = displayRun;
  const closing = request("/pilot", "DELETE").then(operation => {
    if (run && run === displayRun) {
      displayRun = undefined;
      wantsMediaUntil = 0;
      displayFeedback("");
    }
    ownedSessionId = undefined;
    return operation;
  });
  if (run) run.closing = closing.catch(() => undefined);
  return closing;
});
byId("read-state").onclick = () => execute("refresh", () => request("/status/refresh", "POST"));
byId("stand").onclick = () => execute("command", () => request("/actions", "POST", {
  action: "stand", operator_ready: ready.checked,
}));
byId("stop").onclick = stop;
brightness.oninput = () => { brightnessOutput.value = brightness.value; };
brightness.onchange = async () => {
  await execute("command", () => request("/brightness", "POST", {level: Number(brightness.value)}));
  delete brightness.dataset.reading;
  render();
};
for (const button of axes) {
  button.onclick = () => execute("command", () => request("/movements", "POST", {
    direction: button.dataset.direction, operator_ready: ready.checked, movement_token: state.movement_token,
  }));
}
for (const input of poseInputs) {
  const output = input.parentElement.querySelector("output");
  input.oninput = () => { output.value = input.value; };
  input.onchange = async () => {
    const axis = input.dataset.poseAxis;
    if (poseControls.disabled) return;
    await execute("command", () => request("/pose", "POST", {
      axis, position: Number(input.value), operator_ready: ready.checked,
    }));
    delete input.dataset.sent;
    render();
  };
}
ready.addEventListener("change", render);
note.addEventListener("input", renderJournal);
document.addEventListener("keydown", escape);
player.addEventListener("load", () => player.contentDocument?.addEventListener("keydown", escape));
byId("media-toggle").onclick = toggleMedia;
byId("restart-media").onclick = restartMedia;
displayFile.onchange = () => {
  displayFeedback("");
  render();
};
displayForm.onsubmit = event => {
  event.preventDefault();
  if (!byId("display-send").disabled) void showDisplayFile();
};
byId("dance-form").onsubmit = event => {
  event.preventDefault();
  if (byId("show-start").disabled) return;
  if (!window.confirm(tr("Czy Loona stoi na podłodze i ma wokół wolne miejsce na pokaz?"))) return;
  execute("command", () => openSession("/shows", {
    number: Number(byId("show-number").value), operator_ready: true,
  }));
};
byId("note-form").onsubmit = async event => {
  event.preventDefault();
  if (byId("save-note").disabled) return;
  const text = note.value.trim();
  if (await execute("note", () => request("/notes", "POST", { text }))) {
    note.value = "";
    feedback(tr("Zapisano obserwację."), "info");
    renderJournal();
  }
};
byId("download").onclick = () => {
  const blob = new Blob([JSON.stringify(state.events, null, 2)], { type: "application/json" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "loona-dziennik.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 500);
};

async function renewSession() {
  if (!ownedSessionId || Date.now() < nextHeartbeatAt) return;
  const operationId = ownedSessionId;
  nextHeartbeatAt = Date.now() + 5000;
  try {
    await request("/pilot/heartbeat", "POST", {operation_id: operationId});
  } catch (error) {
    if (ownedSessionId === operationId && error.status === 409) ownedSessionId = undefined;
  }
}

async function poll() {
  await loadStatus();
  if (connected && passiveStatus) await renewSession();
  setTimeout(poll, connected ? 500 : 1600);
}
loadCapabilities();
poll();

const setupCard = byId("setup-card");
const setupForm = byId("setup-form");
const hostField = byId("setup-host");
const accountField = byId("setup-account");
const fingerprintField = byId("setup-fingerprint");
const trustField = byId("trust-device");
const inspectButton = byId("inspect-device");
const applyButton = byId("apply-setup");

function renderSetup() {
  const newAccount = accountField.value === "new";
  byId("setup-credentials").hidden = !newAccount;
  byId("setup-email").required = byId("setup-password").required = newAccount;
  byId("setup-email").disabled = byId("setup-password").disabled = !newAccount;
  inspectButton.disabled = inspecting || applyingSetup || !hostField.value.trim();
  applyButton.disabled = inspecting || applyingSetup || !trustField.checked ||
    !fingerprintField.textContent || inspectedHost !== hostField.value.trim();
}

async function loadSetup({refresh = false} = {}) {
  const requestId = ++setupRequest;
  let current;
  try {
    current = await request(standaloneSetup ? "/setup" : "/configuration");
  } catch {
    return;
  }
  if (requestId !== setupRequest || (refresh && (inspecting || applyingSetup))) return;
  configuration = current;
  if (!standaloneSetup) {
    render();
    return;
  }
  setupCard.hidden = false;
  if (!refresh && !configuration.configured) {
    setupCard.open = true;
    selectTab(tabs[1]);
  }
  if (!refresh && !hostField.value) hostField.value = configuration.host || "";
  const saved = accountField.querySelector('[value="saved"]');
  saved.disabled = !configuration.saved_account;
  if (!configuration.saved_account) accountField.value = "new";
  renderSetup();
  render();
}

const setupErrors = {
  device_tls: "Nie udało się potwierdzić połączenia TLS z robotem.",
  device_unreachable: "Robot nie odpowiedział pod tym adresem.",
  pin_mismatch: "Odcisk się zmienił. Sprawdź urządzenie ponownie.",
  account_rejected: "Robot odrzucił to konto.",
  state_unavailable: "Robot zaakceptował konto, ale nie zwrócił stanu.",
  busy: "Najpierw zamknij bieżącą sesję robota.",
  login_failed: "Logowanie KEYi nie powiodło się lub konto nie ma robota.",
  keyi_unavailable: "Usługa logowania KEYi nie odpowiedziała.",
  keyi_signing_key: "Zapisz wartość podpisującą KEYi w pliku keyi-signing.key obok klucza klienta TLS albo wybierz zapisany profil konta.",
  profile_missing: "Wybierz logowanie do konta.",
  save_failed: "Nie udało się zapisać lokalnej konfiguracji.",
  invalid_host: "Wpisz adres swojej Loony.",
};
function setupError(error) {
  return loonaLanguage === "pl" ? setupErrors[error.code] || error.message : error.message;
}

function clearFingerprint() {
  inspectedHost = null;
  fingerprintField.textContent = "";
  fingerprintField.hidden = true;
  trustField.checked = false;
}
hostField.addEventListener("input", () => { clearFingerprint(); renderSetup(); });
accountField.addEventListener("change", renderSetup);
trustField.addEventListener("change", renderSetup);
inspectButton.addEventListener("click", async () => {
  inspecting = true;
  clearFingerprint();
  renderSetup();
  const host = hostField.value.trim();
  const output = byId("setup-result");
  output.textContent = tr("Weryfikacja…");
  try {
    const result = await request("/setup/device", "POST", {host}, 12000);
    if (host === hostField.value.trim()) {
      inspectedHost = host;
      fingerprintField.textContent = result.fingerprint;
      fingerprintField.hidden = false;
    }
    output.textContent = "";
  } catch (error) {
    output.textContent = setupError(error);
  } finally {
    inspecting = false;
    renderSetup();
  }
});
setupForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (applyButton.disabled) return;
  applyingSetup = true;
  renderSetup();
  const output = byId("setup-result");
  const password = byId("setup-password");
  const body = {host: inspectedHost, fingerprint: fingerprintField.textContent,
    remember: byId("remember-setup").checked};
  if (accountField.value === "new") {
    body.account = {region: byId("setup-region").value, email: byId("setup-email").value.trim(),
      password: password.value};
  }
  password.value = "";
  output.textContent = tr("Weryfikacja…");
  try {
    const pending = request("/setup/apply", "POST", body, 45000);
    delete body.account;
    const result = await pending;
    await loadSetup();
    if (result.remembered && configuration?.saved_account) accountField.value = "saved";
    byId("setup-email").value = "";
    ready.checked = false;
    clearFingerprint();
    await loadStatus();
    output.textContent = tr(result.remembered ? "Loona zaakceptowała konto. Konfiguracja zapisana." :
      "Loona zaakceptowała konto. Konfiguracja działa tylko w tej sesji.");
  } catch (error) {
    output.textContent = setupError(error);
  } finally {
    applyingSetup = false;
    renderSetup();
  }
});

async function pollSetup() {
  if ((!standaloneSetup || setupCard.open) && !inspecting && !applyingSetup) {
    await loadSetup({refresh: true});
  }
  setTimeout(pollSetup, 4000);
}
loadSetup().then(pollSetup);
