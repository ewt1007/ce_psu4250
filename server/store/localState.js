import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const statePath = path.join(__dirname, '..', '..', 'config', 'webapp.local.json');
const MAX_REMEMBERED_URLS = 8;
const MAX_NETWORK_NAMES = 64;

function cleanNames(values) {
  const names = [];
  for (const value of Array.isArray(values) ? values : []) {
    if (typeof value !== 'string') continue;
    const name = value.trim();
    if (!name || name.length > 128) continue;
    if ([...name].some((ch) => ch.charCodeAt(0) < 32)) continue;
    names.push(name);
  }
  return [...new Set(names)].slice(0, MAX_NETWORK_NAMES);
}

function readState() {
  let data = {};
  try {
    data = JSON.parse(fs.readFileSync(statePath, 'utf8'));
  } catch {
    data = {};
  }
  const urls = [];
  if (Array.isArray(data.boardUrls)) {
    for (const value of data.boardUrls) {
      if (typeof value === 'string' && value.trim()) urls.push(value.trim());
    }
  }
  if (typeof data.boardUrl === 'string' && data.boardUrl.trim()) {
    urls.unshift(data.boardUrl.trim());
  }
  return {
    boardUrls: [...new Set(urls)].slice(0, MAX_REMEMBERED_URLS),
    networks: cleanNames(data.networks),
  };
}

function writeState(state) {
  try {
    if (!state.boardUrls.length && !state.networks.length) {
      try {
        fs.unlinkSync(statePath);
      } catch {
        /* Nothing to clear. */
      }
      return;
    }
    fs.mkdirSync(path.dirname(statePath), { recursive: true });
    const payload = { boardUrls: state.boardUrls };
    if (state.networks.length) payload.networks = state.networks;
    fs.writeFileSync(statePath, JSON.stringify(payload, null, 2) + '\n', {
      mode: 0o600,
    });
  } catch {
    /* Persisting local state is best-effort. */
  }
}

/** Read the last clock address saved from this website (not a secret). */
export function readLastBoardUrl() {
  return readLastBoardUrls()[0] || '';
}

/** Read remembered clock addresses, newest first. */
export function readLastBoardUrls() {
  return readState().boardUrls;
}

/** Remember the last clock address locally so restarts keep board discovery. */
export function saveLastBoardUrl(url) {
  const state = readState();
  if (!url) {
    state.boardUrls = [];
    writeState(state);
    return;
  }
  state.boardUrls = [
    url,
    ...state.boardUrls.filter((item) => item !== url),
  ].slice(0, MAX_REMEMBERED_URLS);
  writeState(state);
}

/** Return cached saved Wi-Fi network names (names only, never credentials). */
export function readStoredNetworkNames() {
  return readState().networks;
}

/** Cache only the saved Wi-Fi network names for the board connection page. */
export function saveStoredNetworkNames(names) {
  const state = readState();
  state.networks = cleanNames(names);
  writeState(state);
}
