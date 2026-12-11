import { boardApi } from './api.js';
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

let board = { ssid: '—', boardUrl: '', state: 'disconnected' };

function setState(state, detail) {
  el.statusDot.className = `status-dot status-dot--${state}`;
  el.statusValue.className = `status-text__value status-text__value--${state}`;
  el.statusValue.dataset.state = state;
  el.statusValue.textContent = detail || STATE_LABELS[state] || state;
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

async function persist(state) {
  try {
    await boardApi.setStatus(state);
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
      'Your device reports that it is offline. Enable Wi-Fi and join the board hotspot, then try again.',
      'error',
    );
    await persist('failed');
    return;
  }

  setState('connecting', `Reaching ${board.boardUrl}…`);
  showAlert(el.alert, 'Contacting the development board. This can take a few seconds…', 'info');
  setLoading(el.connectBtn, true);

  const reachable = await probeBoard(board.boardUrl);

  setLoading(el.connectBtn, false);

  if (!reachable) {
    setState('failed', 'Could not reach the board');
    showAlert(
      el.alert,
      `The board did not respond at ${board.boardUrl}. Open your system Wi-Fi settings, connect to “${board.ssid}”, then press Connect again.`,
      'error',
    );
    await persist('failed');
    return;
  }

  setState('connected');
  showAlert(el.alert, 'Board verified. Continuing to the URL page…', 'success');
  el.continueBtn.hidden = false;
  await persist('connected');

  setTimeout(() => window.location.assign('/url'), 900);
}

function goToUrl() {
  if (el.statusValue.dataset.state === 'connected') {
    window.location.assign('/url');
  } else {
    showAlert(el.alert, 'Connect to the board before continuing.', 'error');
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

  el.continueBtn.addEventListener('click', goToUrl);

  // Load hotspot details and any previously saved connection state.
  try {
    board = await boardApi.get();
    el.ssid.textContent = board.ssid;
    el.boardUrl.textContent = board.boardUrl;

    if (board.state === 'connected') {
      setState('connected');
      el.continueBtn.hidden = false;
      showAlert(el.alert, 'You are already connected to the board. Continue when ready.', 'success');
    } else if (board.state === 'failed') {
      setState('failed');
      showAlert(el.alert, 'The previous connection attempt failed. Make sure you joined the hotspot, then try again.', 'error');
    } else {
      setState('disconnected');
      showAlert(el.alert, `Join the Wi-Fi network “${board.ssid}” from your device settings, then press Connect.`, 'info');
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
