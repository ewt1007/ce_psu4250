import { calendarApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setFieldError,
  setLoading,
  showAlert,
} from './ui.js';

const SOUND_LABELS = {
  beep: 'Beep',
  chime: 'Chime',
  pulse: 'Pulse',
  rise: 'Rise',
  bell: 'Bell',
  siren: 'Siren',
};

const el = {
  boardUrl: $('#calendar-board-url'),
  alert: $('#calendar-alert'),
  form: $('#calendar-form'),
  name: $('#calendar-name'),
  nameError: $('#calendar-name-error'),
  url: $('#calendar-url'),
  urlError: $('#calendar-url-error'),
  minutes: $('#calendar-minutes'),
  minutesError: $('#calendar-minutes-error'),
  sound: $('#calendar-sound'),
  auto: $('#calendar-auto'),
  addBtn: $('#add-calendar-btn'),
  list: $('#calendar-list'),
  syncStatus: $('#sync-status'),
  refreshBtn: $('#refresh-btn'),
  syncBtn: $('#sync-btn'),
  backBtn: $('#back-btn'),
  wifiBtn: $('#wifi-btn'),
};

let calendars = [];

function describeSync(lastSyncedAt, lastError) {
  if (lastError) {
    return 'The last calendar sync failed. Check the calendar URL and the board connection, then press Sync now.';
  }
  if (!lastSyncedAt) return 'Not synced yet.';
  const date = new Date(lastSyncedAt);
  if (Number.isNaN(date.getTime())) return 'Synced.';
  return `Last synced ${date.toLocaleString()}.`;
}

function calendarMeta(calendar) {
  const minutes = calendar.minutes_before;
  const buffer =
    minutes === 0 ? 'alarm at start' : `alarm ${minutes} min before`;
  const auto = calendar.auto_alarm ? 'automatic alarms on' : 'automatic alarms off';
  const sound = SOUND_LABELS[calendar.sound] || calendar.sound;
  return `${buffer} · ${auto} · ${sound}`;
}

function makeBadge(calendar) {
  const badge = document.createElement('span');
  badge.className =
    calendar.source === 'web'
      ? 'badge badge--web'
      : 'badge badge--config';
  badge.textContent = calendar.source === 'web' ? 'Added here' : 'Clock config';
  return badge;
}

function renderEmpty() {
  const empty = document.createElement('div');
  empty.className = 'empty-state';
  const title = document.createElement('p');
  title.className = 'empty-state__title';
  title.textContent = 'No calendars on the clock yet';
  const note = document.createElement('p');
  note.className = 'empty-state__note';
  note.textContent =
    'Add a Google Calendar above. Its events will then appear on the clock and can schedule wake-up alarms.';
  empty.append(title, note);
  el.list.append(empty);
}

async function removeCalendar(calendar, button) {
  const confirmed = window.confirm(
    `Remove "${calendar.name}" from the clock? Its events and alarms will stop.`,
  );
  if (!confirmed) return;

  button.disabled = true;
  hideAlert(el.alert);
  try {
    await calendarApi.remove(calendar.name);
    showAlert(el.alert, `Removed "${calendar.name}" from the clock.`, 'success');
    await loadCalendars({ quiet: true });
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not remove the calendar.', 'error');
    button.disabled = false;
  }
}

function renderCalendars() {
  el.list.replaceChildren();

  if (!calendars.length) {
    renderEmpty();
    return;
  }

  for (const calendar of calendars) {
    const row = document.createElement('div');
    row.className = 'calendar-row';

    const main = document.createElement('div');
    main.className = 'calendar-row__main';

    const title = document.createElement('div');
    title.className = 'calendar-row__title';
    const name = document.createElement('span');
    name.className = 'calendar-row__name';
    name.textContent = calendar.name;
    title.append(makeBadge(calendar), name);

    const meta = document.createElement('div');
    meta.className = 'calendar-row__meta';
    meta.textContent = calendarMeta(calendar);

    main.append(title, meta);
    row.append(main);

    if (calendar.source === 'web') {
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn--danger btn--small';
      remove.textContent = 'Remove';
      remove.addEventListener('click', () => removeCalendar(calendar, remove));
      row.append(remove);
    } else {
      const note = document.createElement('span');
      note.className = 'calendar-row__locked';
      note.textContent = 'Set in clock config';
      row.append(note);
    }

    el.list.append(row);
  }
}

async function loadCalendars({ quiet = false } = {}) {
  if (!quiet) el.syncStatus.textContent = 'Loading calendar list…';

  try {
    const data = await calendarApi.list();
    calendars = Array.isArray(data.calendars) ? data.calendars : [];
    if (data.boardUrl) el.boardUrl.textContent = data.boardUrl;
    el.syncStatus.textContent = describeSync(data.lastSyncedAt, data.lastError);
    renderCalendars();
  } catch (error) {
    el.syncStatus.textContent = 'Could not load the calendar list.';
    el.list.replaceChildren();
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    empty.textContent =
      'The clock could not be reached. Check the saved address and the board connection.';
    el.list.append(empty);
    showAlert(el.alert, error.message || 'Could not load calendars.', 'error');
  }
}

function validateForm() {
  let valid = true;

  const name = el.name.value.trim();
  if (!name) {
    setFieldError(el.name, el.nameError, 'Enter a calendar name.');
    valid = false;
  } else {
    setFieldError(el.name, el.nameError, '');
  }

  const rawUrl = el.url.value.trim();
  if (!rawUrl) {
    setFieldError(el.url, el.urlError, 'Paste the secret iCal URL.');
    valid = false;
  } else {
    let parsed;
    try {
      parsed = new URL(rawUrl);
    } catch {
      parsed = null;
    }
    if (!parsed || !['http:', 'https:'].includes(parsed.protocol)) {
      setFieldError(
        el.url,
        el.urlError,
        'Enter a valid http:// or https:// Google Calendar iCal URL.',
      );
      valid = false;
    } else {
      setFieldError(el.url, el.urlError, '');
    }
  }

  const rawMinutes = el.minutes.value.trim();
  const minutes = rawMinutes === '' ? Number.NaN : Number(rawMinutes);
  if (!Number.isInteger(minutes) || minutes < 0 || minutes > 720) {
    setFieldError(el.minutes, el.minutesError, 'Use a whole number from 0 to 720.');
    valid = false;
  } else {
    setFieldError(el.minutes, el.minutesError, '');
  }

  return valid;
}

function resetForm() {
  el.name.value = '';
  el.url.value = '';
  el.minutes.value = '15';
  el.sound.value = 'beep';
  el.auto.checked = true;
  el.name.focus();
}

async function addCalendar(event) {
  event.preventDefault();
  hideAlert(el.alert);

  if (!validateForm()) {
    el.name.focus();
    return;
  }

  setLoading(el.addBtn, true);
  try {
    await calendarApi.add({
      name: el.name.value.trim(),
      url: el.url.value.trim(),
      minutes_before: Number(el.minutes.value),
      auto_alarm: el.auto.checked,
      sound: el.sound.value,
    });
    showAlert(
      el.alert,
      'Calendar added. The clock is syncing it now; events will appear after the sync finishes.',
      'success',
    );
    resetForm();
    el.syncStatus.textContent = 'Syncing the new calendar…';
    await loadCalendars({ quiet: true });
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not add the calendar.', 'error');
  } finally {
    setLoading(el.addBtn, false);
  }
}

async function syncNow() {
  hideAlert(el.alert);
  setLoading(el.syncBtn, true);
  try {
    await calendarApi.sync();
    showAlert(
      el.alert,
      'Sync requested. The clock refreshes calendars in the background.',
      'info',
    );
    el.syncStatus.textContent = 'Sync requested…';
    setTimeout(() => loadCalendars({ quiet: true }), 1500);
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not start a sync.', 'error');
  } finally {
    setLoading(el.syncBtn, false);
  }
}

async function init() {
  el.form.addEventListener('submit', addCalendar);
  el.name.addEventListener('input', () => setFieldError(el.name, el.nameError, ''));
  el.url.addEventListener('input', () => setFieldError(el.url, el.urlError, ''));
  el.minutes.addEventListener('input', () =>
    setFieldError(el.minutes, el.minutesError, ''),
  );
  el.refreshBtn.addEventListener('click', () => loadCalendars());
  el.syncBtn.addEventListener('click', syncNow);
  el.backBtn.addEventListener('click', () => window.location.assign('/url'));
  el.wifiBtn.addEventListener('click', () => window.location.assign('/wifi'));

  await loadCalendars();
}

/* --- Bootstrap (runs after all declarations above) ------------------------ */
const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
