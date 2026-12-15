import { boardApi, urlApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setLoading,
  showAlert,
} from './ui.js';

const STATE_LABELS = {
  disconnected: 'Disconnected',
  connecting: 'Connecting…',
  connected: 'Connected',
  failed: 'Connection failed',
};

const el = {
  ssid: $('#board-ssid'),
  networkLabel: $('#board-network-label'),
  network: $('#board-network'),
  hint: $('#board-connect-hint'),
  hintText: $('#board-hint-text'),
  passwordField: $('#board-password-field'),
  boardUrl: $('#board-url'),
  statusDot: $('#status-dot'),
  statusValue: $('#status-value'),
  alert: $('#board-alert'),
  form: $('#board-form'),
  connectBtn: $('#connect-btn'),
  continueBtn: $('#continue-btn'),
  password: $('#wifi-password'),
  toggle: $('#toggle-wifi-password'),
};

let board = {
  ssid: '—',
  hotspotSsid: '',
  boardUrl: '',
  savedBoardUrl: '',
  networks: [],
  network: '',
  state: 'disconnected',
};

function setState(state, detail) {
  el.statusDot.className = `status-dot status-dot--${state}`;
  el.statusValue.className = `status-text__value status-text__value--${state}`;
  el.statusValue.dataset.state = state;
  el.statusValue.textContent = detail || STATE_LABELS[state] || state;
  renderNetworkContext();
}

function selectedNetwork() {
  return (el.network && el.network.value) || board.hotspotSsid || board.ssid;
}

function hotspotSelected() {
  return selectedNetwork() === (board.hotspotSsid || board.ssid);
}

function renderNetworkContext() {
  const network = selectedNetwork();
  const isHotspot = hotspotSelected();
  const connected = el.statusValue.dataset.state === 'connected';

  if (el.ssid) el.ssid.textContent = network;
  if (el.networkLabel) {
    el.networkLabel.textContent = isHotspot
      ? 'Default hotspot (SSID)'
      : 'Selected Wi-Fi network';
  }
  if (el.passwordField) el.passwordField.hidden = !isHotspot;
  if (el.hint) el.hint.hidden = false;
  if (el.hintText) {
    if (isHotspot) {
      el.hintText.textContent =
        `Web pages can't change your device's Wi-Fi. Open your system Wi-Fi settings, join “${network}”, then return here and press Connect. The default hotspot password is oz64clock unless changed on the board. Passwords are only used by you in those settings — never sent to or stored by this website.`;
    } else if (connected) {
      el.hintText.textContent =
        `Connected over “${network}”. You do not need to join the board hotspot — open the dashboard to continue. Saved network passwords stay on the board and are never sent to or stored by this website.`;
    } else {
      el.hintText.textContent =
        `You selected “${network}”. Make sure this device is connected to that Wi-Fi network, then press Connect. Saved network passwords stay on the board and are never sent to or stored by this website.`;
    }
  }
}

function selectedProbeUrl() {
  const network = selectedNetwork();
  if (network === (board.hotspotSsid || board.ssid)) {
    return board.boardUrl;
  }
  return board.savedBoardUrl || board.boardUrl;
}

function updateProbeUrl() {
  if (el.boardUrl) el.boardUrl.textContent = selectedProbeUrl() || '—';
}

function populateNetworks() {
  if (!el.network) return;
  const hotspot = board.hotspotSsid || board.ssid;
  const names =
    Array.isArray(board.networks) && board.networks.length
      ? board.networks
      : [hotspot];
  el.network.replaceChildren();
  for (const name of names) {
    const option = document.createElement('option');
    option.value = name;
    option.textContent = name === hotspot ? `${name} (Hotspot default)` : name;
    el.network.append(option);
  }
  const wanted = names.includes(board.network) ? board.network : names[0];
  el.network.value = wanted;
  updateProbeUrl();
  renderNetworkContext();
}

/**
 * Reachability probe. Only the browser can sit on the board's hotspot network,
 * so we attempt a no-CORS request to the board address with a timeout. A
 * resolved request (even an opaque response) means the host answered.
 */
function probeBoard(url, timeoutMs = 6000) {
  return new Promise((resolve) => {
    if (typeof fetch !== 'function' || !url) return resolve(false);

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);

    fetch(url, {
      mode: 'no-cors',
      cache: 'no-store',
      redirect: 'follow',
      signal: controller.signal,
    })
      .then(() => resolve(true))
      .catch(() => resolve(false))
      .finally(() => clearTimeout(timer));
  });
}

async function persist(state, network = selectedNetwork()) {
  try {
    await boardApi.setStatus(state, { network });
  } catch {
    /* Connection state persistence is best-effort. */
  }
}

async function connect() {
  hideAlert(el.alert);

  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    setState('failed', 'No network connection detected');
    showAlert(
      el.alert,
      `Your device reports that it is offline. Enable Wi-Fi and join “${selectedNetwork()}”, then try again.`,
      'error',
    );
    await persist('failed');
    return;
  }

  const target = selectedProbeUrl();
  updateProbeUrl();
  setState('connecting', `Reaching ${target} over ${selectedNetwork()}…`);
  showAlert(el.alert, 'Contacting the development board. This can take a few seconds…', 'info');
  setLoading(el.connectBtn, true);

  const reachable = await probeBoard(target);

  setLoading(el.connectBtn, false);

  if (!reachable) {
    setState('failed', 'Could not reach the board');
    showAlert(
      el.alert,
      hotspotSelected()
        ? `The board did not respond at ${target}. Open your system Wi-Fi settings, connect to “${selectedNetwork()}”, then press Connect again.`
        : `The board did not respond at ${target}. Make sure this device is connected to “${selectedNetwork()}”, then press Connect again.`,
      'error',
    );
    await persist('failed');
    return;
  }

  setState('connected');
  showAlert(el.alert, `Board verified over “${selectedNetwork()}”. Opening the dashboard…`, 'success');
  el.continueBtn.hidden = false;
  try {
    await urlApi.save(target);
    board.savedBoardUrl = target;
  } catch {
    /* The session address can also be set from the Clock address page. */
  }
  await persist('connected');

  setTimeout(() => window.location.assign('/dashboard'), 900);
}

function goToDashboard() {
  if (el.statusValue.dataset.state === 'connected') {
    window.location.assign('/dashboard');
  } else {
    showAlert(el.alert, 'Connect to the board before opening the dashboard.', 'error');
  }
}

async function init() {
  el.toggle.addEventListener('click', () => {
    const showing = el.password.type === 'text';
    el.password.type = showing ? 'password' : 'text';
    el.toggle.setAttribute('aria-pressed', String(!showing));
    el.toggle.setAttribute('aria-label', showing ? 'Show Wi-Fi password' : 'Hide Wi-Fi password');
    el.password.focus();
  });

  el.form.addEventListener('submit', (event) => {
    event.preventDefault();
    connect();
  });

  el.continueBtn.addEventListener('click', goToDashboard);

  if (el.network) {
    el.network.addEventListener('change', () => {
      hideAlert(el.alert);
      updateProbeUrl();
      el.continueBtn.hidden = true;
      setState('disconnected');
      renderNetworkContext();
      const network = selectedNetwork();
      persist('disconnected', network);
      showAlert(
        el.alert,
        hotspotSelected()
          ? `Selected hotspot “${network}”. Join it in your system Wi-Fi settings, then press Connect.`
          : `Selected network “${network}”. Make sure this device is connected to it, then press Connect.`,
        'info',
      );
    });
  }

  // Load hotspot details and any previously saved connection state.
  try {
    board = await boardApi.get();
    populateNetworks();
    renderNetworkContext();

    if (board.state === 'connected') {
      setState('connected');
      el.continueBtn.hidden = false;
      showAlert(
        el.alert,
        hotspotSelected()
          ? 'Connected over the board hotspot. Open the dashboard when ready.'
          : `Connected over “${selectedNetwork()}”. No hotspot connection needed — open the dashboard when ready.`,
        'success',
      );
    } else if (board.state === 'failed') {
      setState('failed');
      showAlert(
        el.alert,
        hotspotSelected()
          ? `The previous connection attempt failed. Make sure you joined “${selectedNetwork()}”, then try again.`
          : `The previous connection attempt failed. Make sure this device is connected to “${selectedNetwork()}”, then try again.`,
        'error',
      );
    } else {
      setState('disconnected');
      showAlert(
        el.alert,
        hotspotSelected()
          ? `Join the Wi-Fi network “${selectedNetwork()}” from your device settings, then press Connect.`
          : `Connect this device to “${selectedNetwork()}”, then press Connect.`,
        'info',
      );
    }
  } catch (error) {
    setState('failed', 'Unable to load board details');
    showAlert(el.alert, error.message || 'Could not load the board details.', 'error');
  }
}

/* --- Bootstrap (runs after all declarations above) ------------------------ */
const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
