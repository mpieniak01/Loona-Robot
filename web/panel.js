"use strict";

const byId = id => document.getElementById(id);
const language = byId("language");
language.value = loonaLanguage;
byId("api-doc-link").href = "/docs?lang=" + loonaLanguage;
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
  applyPlayerTheme();
});

const ready = byId("operator-ready");
const player = byId("media-player");
const previewSize = new ResizeObserver(([entry]) => {
  player.style.height = `${Math.ceil(entry.contentRect.height)}px`;
});

function applyPlayerTheme() {
  const root = player.contentDocument?.documentElement;
  if (root) root.dataset.theme = theme.value;
}

player.addEventListener("load", () => {
  previewSize.disconnect();
  const content = player.contentDocument?.body;
  if (!player.hasAttribute("src") || !content) return;
  applyPlayerTheme();
  previewSize.observe(content);
});
const note = byId("note");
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
let wantsMediaUntil = 0;
let ownedMediaId;
let mountedMediaId;
let configuration;
let inspectedHost;
let inspecting = false;
let applyingSetup = false;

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

async function request(path, method = "GET", data, timeout = 4000) {
  const options = { method, cache: "no-store", signal: AbortSignal.timeout(timeout) };
  if (data !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    if (path.startsWith("/setup/")) options.headers["X-Loona-Setup"] = "1";
    options.body = JSON.stringify(data);
  }
  const response = await fetch("/api/v1" + path, options);
  if (response.status === 204) return null;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : body?.title;
    const error = new Error(robotText(detail) || tr("Panel odrzucił polecenie."));
    error.code = body?.code;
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
    previewSize.disconnect();
    player.style.removeProperty("height");
    if (shown) player.src = "/media/?peer=" + encodeURIComponent(shown) + "&api=v1&lang=" + loonaLanguage;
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
  const mediaState = byId("media-state");
  mediaState.dataset.state = stale ? "stale" :
    own && media.phase === "connected" && Number.isFinite(media.frame_age_seconds) ? "live" : "off";
  writeText(mediaState, stale ? tr("Obraz utracony") :
    own ? mediaLabel[media.phase] ?? tr("Łączenie") :
    media ? tr("Aktywne w innym widoku") : starting ? tr("Otwieranie podglądu") : tr("Wyłączone"));
  writeText(byId("camera-placeholder"), media ? tr("Podgląd działa w innym widoku.") :
    starting ? tr("Loona otwiera kamerę…") :
    pilotReady ? tr("Uruchom podgląd, aby zobaczyć obraz i włączyć dźwięk.") :
    tr("Otwórz sesję pilota, aby uruchomić podgląd."));
  const toggle = byId("media-toggle");
  writeText(toggle, media ? tr("Zamknij podgląd") : tr("Uruchom podgląd"));
  toggle.disabled = !pilotReady || waiting.has("media") || starting || (!media && !capabilities?.media?.video);
  byId("restart-media").hidden = !stale;
  byId("restart-media").disabled = toggle.disabled;
}

function renderJournal() {
  const events = state?.events || [];
  byId("download").disabled = events.length === 0;
  byId("save-note").disabled = !connected || !note.value.trim() || waiting.has("note");
  const key = events.map(event => event.id).join(",");
  if (key === journalKey) return;
  journalKey = key;
  byId("journal-empty").hidden = !!events.length;
  const items = events.slice(-30).reverse().map(event => {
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

function render() {
  const phase = state?.phase;
  const active = connected && phase === "active";
  const idle = connected && phase === "idle";
  const actualPilot = active && state.mode === 1000;
  const busy = waiting.has("session") || waiting.has("command") || waiting.has("refresh") ||
    waiting.has("stop") || state?.busy;
  const checked = ready.checked;
  const folded = state?.posture === 40000;
  const session = byId("session");
  const connection = byId("session-status");
  writeText(connection, connected ? phaseLabel[phase] ?? tr("Odczyt stanu") :
    statusChecked ? tr("Brak łączności z panelem") : tr("Łączenie z panelem"));
  connection.dataset.tone = !connected ? "error" : active ? "active" : idle ? "" : "working";
  writeText(session, phase && phase !== "idle" && phase !== "reading" ? tr("Zamknij sesję") : tr("Otwórz sesję"));
  const needsSetup = configuration?.configured === false;
  session.disabled = !connected || needsSetup || phase === "reading" || waiting.has("session") ||
    (idle && !capabilities?.movements?.length);
  byId("read-state").disabled = needsSetup || !(idle || active) || !!busy;
  byId("stop").disabled = !phase || phase === "idle" || phase === "reading" || waiting.has("stop");
  writeText(byId("drive-state"), !connected || phase !== "active" ? tr("Stan kół nieznany") :
    ({ moving: tr("Polecenie jazdy wysłane"), stop_sent: tr("STOP wysłany") })[state.drive_state] ??
    tr("Stan kół nieznany"));
  for (const button of axes) {
    button.disabled = !actualPilot || !checked || !!busy || folded ||
      !capabilities?.movements?.includes(button.dataset.direction);
  }
  for (const button of byId("presets").querySelectorAll("button")) {
    button.disabled = !actualPilot || !checked || !!busy || folded;
  }
  byId("stand").hidden = !actualPilot || !folded;
  byId("stand").disabled = !actualPilot || !folded || !checked || !!busy;
  byId("show-number").disabled = !idle || !capabilities?.shows?.length;
  byId("show-start").disabled = needsSetup || !idle || !checked || !!busy || !capabilities?.shows?.length;
  writeText(byId("show-help"), active ? tr("Zamknij sesję pilota przed pokazem.") : tr("Pokaz otwiera własną sesję robota."));
  renderTelemetry();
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

function stop() {
  if (!byId("stop").disabled) execute("stop", () => request("/stop", "POST"));
}

function escape(event) {
  if (event.key === "Escape" && !event.repeat) stop();
}

byId("session").onclick = () => execute("session", () => state.phase === "idle" ?
  request("/pilot", "POST") : request("/pilot", "DELETE"));
byId("read-state").onclick = () => execute("refresh", () => request("/status/refresh", "POST", undefined, 18000));
byId("stand").onclick = () => execute("command", () => request("/actions", "POST", {
  action: "stand", operator_ready: ready.checked,
}));
byId("stop").onclick = stop;
for (const button of axes) {
  button.onclick = () => execute("command", () => request("/movements", "POST", {
    direction: button.dataset.direction, operator_ready: ready.checked,
  }));
}
ready.addEventListener("change", render);
note.addEventListener("input", renderJournal);
document.addEventListener("keydown", escape);
player.addEventListener("load", () => player.contentDocument?.addEventListener("keydown", escape));
byId("media-toggle").onclick = toggleMedia;
byId("restart-media").onclick = restartMedia;
byId("dance-form").onsubmit = event => {
  event.preventDefault();
  if (byId("show-start").disabled) return;
  execute("command", () => request("/shows", "POST", {
    number: Number(byId("show-number").value), operator_ready: ready.checked,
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

async function poll() {
  await loadStatus();
  setTimeout(poll, connected ? 500 : 1600);
}
loadCapabilities();
poll();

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
  inspectButton.disabled = inspecting || applyingSetup || !hostField.value.trim();
  applyButton.disabled = inspecting || applyingSetup || !trustField.checked ||
    !fingerprintField.textContent || inspectedHost !== hostField.value.trim();
}

async function loadSetup() {
  try {
    configuration = await request("/setup");
  } catch {
    return;
  }
  const card = byId("setup-card");
  card.hidden = false;
  if (!configuration.configured) card.open = true;
  if (!hostField.value) hostField.value = configuration.host || "";
  const saved = accountField.querySelector('[value="saved"]');
  saved.disabled = !configuration.saved_account;
  if (!configuration.saved_account) accountField.value = "new";
  renderSetup();
  render();
}

const setupErrors = {
  sdk_missing: "Najpierw skonfiguruj lokalną bibliotekę project_loona.",
  device_tls: "Nie udało się potwierdzić połączenia TLS z robotem.",
  device_unreachable: "Robot nie odpowiedział pod tym adresem.",
  pin_mismatch: "Odcisk się zmienił. Sprawdź urządzenie ponownie.",
  account_rejected: "Robot odrzucił to konto.",
  state_unavailable: "Robot zaakceptował konto, ale nie zwrócił stanu.",
  busy: "Najpierw zamknij bieżącą sesję robota.",
  login_failed: "Logowanie KEYi nie powiodło się lub konto nie ma robota.",
  keyi_unavailable: "Usługa logowania KEYi nie odpowiedziała.",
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
    accountField.value = "saved";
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
loadSetup();
