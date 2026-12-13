import { wifiApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setLoading,
  showAlert,
} from './ui.js';

const el = {
  boardUrl: $('#wifi-board-url'),
  alert: $('#wifi-alert'),
  list: $('#wifi-list'),
  status: $('#wifi-status'),
  refreshBtn: $('#wifi-refresh-btn'),
  applyBtn: $('#wifi-apply-btn'),
  backBtn: $('#wifi-back-btn'),
};

let networks = [];
let originalOrder = [];
let dirty = false;
let saving = false;

function updateDirty() {
  dirty = networks.some(
    (network, index) => network.id !== originalOrder[index],
  );
  el.applyBtn.disabled = !dirty || saving;
}

function makeBadge(text, modifier) {
  const badge = document.createElement('span');
  badge.className = `badge ${modifier}`;
  badge.textContent = text;
  return badge;
}

function makeMoveButton(label, symbol, disabled, onClick) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'icon-btn';
  button.textContent = symbol;
  button.disabled = disabled;
  button.setAttribute('aria-label', label);
  button.title = label;
  if (!disabled) button.addEventListener('click', onClick);
  return button;
}

function renderEmpty() {
  const empty = document.createElement('div');
  empty.className = 'empty-state';
  const title = document.createElement('p');
  title.className = 'empty-state__title';
  title.textContent = 'No saved Wi-Fi networks';
  const note = document.createElement('p');
  note.className = 'empty-state__note';
  note.textContent =
    'The clock did not report any saved networks. Add one from the board before changing priority.';
  empty.append(title, note);
  el.list.append(empty);
}

function render() {
  el.list.replaceChildren();

  if (!networks.length) {
    renderEmpty();
    updateDirty();
    return;
  }

  networks.forEach((network, index) => {
    const row = document.createElement('div');
    row.className = 'wifi-row';

    const rank = document.createElement('div');
    rank.className = 'wifi-row__rank';
    rank.textContent = String(index + 1);
    rank.setAttribute('aria-hidden', 'true');

    const body = document.createElement('div');
    body.className = 'wifi-row__body';

    const title = document.createElement('div');
    title.className = 'wifi-row__title';
    const name = document.createElement('span');
    name.className = 'wifi-row__name';
    name.textContent = network.ssid || '(hidden network)';
    title.append(name);
    if (network.current) title.append(makeBadge('Current', 'badge--current'));
    if (network.disabled) title.append(makeBadge('Disabled', 'badge--disabled'));

    const meta = document.createElement('div');
    meta.className = 'wifi-row__meta';
    meta.textContent = `Saved priority ${network.priority}`;

    body.append(title, meta);

    const actions = document.createElement('div');
    actions.className = 'wifi-row__actions';
    actions.append(
      makeMoveButton(
        `Move ${network.ssid || 'network'} up`,
        '↑',
        index === 0,
        () => move(index, -1),
      ),
      makeMoveButton(
        `Move ${network.ssid || 'network'} down`,
        '↓',
        index === networks.length - 1,
        () => move(index, 1),
      ),
    );

    row.append(rank, body, actions);
    el.list.append(row);
  });

  updateDirty();
}

function move(index, delta) {
  const target = index + delta;
  if (target < 0 || target >= networks.length) return;

  const next = networks.slice();
  [next[index], next[target]] = [next[target], next[index]];
  networks = next;
  hideAlert(el.alert);
  render();
  if (dirty) {
    showAlert(
      el.alert,
      'Order changed. Press Apply order to save it on the clock.',
      'info',
    );
  }
}

function updateStatus() {
  if (!networks.length) {
    el.status.textContent = 'No saved networks on the clock.';
    return;
  }
  const count = networks.length;
  el.status.textContent = `${count} saved network${
    count === 1 ? '' : 's'
  }, highest priority first.`;
}

async function load() {
  el.status.textContent = 'Loading saved networks…';
  el.list.replaceChildren();
  try {
    const data = await wifiApi.list();
    networks = Array.isArray(data.networks) ? data.networks : [];
    originalOrder = networks.map((network) => network.id);
    if (data.boardUrl) el.boardUrl.textContent = data.boardUrl;
    updateStatus();
    render();
  } catch (error) {
    networks = [];
    originalOrder = [];
    el.status.textContent = 'Could not load saved Wi-Fi networks.';
    render();
    showAlert(
      el.alert,
      error.message || 'Could not load Wi-Fi networks from the clock.',
      'error',
    );
  }
}

async function applyOrder() {
  if (!dirty || saving) return;

  saving = true;
  hideAlert(el.alert);
  updateDirty();
  setLoading(el.applyBtn, true);

  try {
    const data = await wifiApi.saveOrder(networks.map((network) => network.id));
    networks = Array.isArray(data.networks) ? data.networks : networks;
    originalOrder = networks.map((network) => network.id);
    updateStatus();
    render();
    showAlert(
      el.alert,
      'Priority order saved. The clock will prefer the top network the next time it connects.',
      'success',
    );
  } catch (error) {
    showAlert(
      el.alert,
      error.message || 'Could not save the Wi-Fi priority order.',
      'error',
    );
  } finally {
    saving = false;
    setLoading(el.applyBtn, false);
    updateDirty();
  }
}

function refresh() {
  if (dirty && !window.confirm('Discard your unsaved order and reload?')) {
    return;
  }
  hideAlert(el.alert);
  load();
}

function goBack() {
  if (dirty && !window.confirm('Leave without saving the new order?')) {
    return;
  }
  window.location.assign('/calendars');
}

async function init() {
  el.refreshBtn.addEventListener('click', refresh);
  el.applyBtn.addEventListener('click', applyOrder);
  el.backBtn.addEventListener('click', goBack);
  await load();
}

/* --- Bootstrap (runs after all declarations above) ------------------------ */
const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
