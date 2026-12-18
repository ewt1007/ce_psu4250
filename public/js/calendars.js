import { calendarApi, settingsApi, soundApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setLoading,
  showAlert,
} from './ui.js';

const SOUND_LABELS = {
  beep: 'Beep', chime: 'Chime', pulse: 'Pulse',
  rise: 'Rise', bell: 'Bell', siren: 'Siren',
};

const el = {
  boardUrl: $('#calendar-board-url'),
  alert: $('#calendar-alert'),
  list: $('#calendar-list'),
  syncStatus: $('#sync-status'),
  syncBtn: $('#sync-btn'),
};

let calendars = [];
let defaultAlarm = null;
let sounds = [];

function soundLabel(name) {
  const sound = sounds.find((item) => item.name === name);
  return sound ? (sound.label || sound.name) : (SOUND_LABELS[name] || name);
}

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
  const buffer = minutes === 0 ? 'alarm at start' : `alarm ${minutes} min before`;
  const auto = calendar.auto_alarm ? 'automatic alarms on' : 'automatic alarms off';
  const sound = soundLabel(calendar.sound);
  return `${buffer} · ${auto} · ${sound}`;
}

function renderEmpty() {
  const empty = document.createElement('div');
  empty.className = 'empty-state';
  const title = document.createElement('p');
  title.className = 'empty-state__title';
  title.textContent = 'No calendars on the clock yet';
  const note = document.createElement('p');
  note.className = 'empty-state__note';
  note.textContent = 'Press the + button above to add a Google Calendar.';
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
  if (!calendars.length && !defaultAlarm) {
    renderEmpty();
    return;
  }
  if (defaultAlarm) {
    const row = document.createElement('div');
    row.className = 'calendar-row';
    const main = document.createElement('div');
    main.className = 'calendar-row__main';
    const title = document.createElement('div');
    title.className = 'calendar-row__title';
    const badge = document.createElement('span');
    badge.className = 'badge badge--config';
    badge.textContent = 'Default';
    const name = document.createElement('span');
    name.className = 'calendar-row__name';
    name.textContent = 'DEFAULT ALARM';
    title.append(badge, name);
    const meta = document.createElement('div');
    meta.className = 'calendar-row__meta';
    meta.textContent = `${defaultAlarm.time} · ${defaultAlarm.enabled ? 'enabled' : 'disabled'} · ${soundLabel(defaultAlarm.sound)}`;
    main.append(title, meta);
    row.append(main);
    const actions = document.createElement('div');
    actions.className = 'calendar-row__actions';
    const edit = document.createElement('a');
    edit.className = 'btn btn--ghost btn--small';
    edit.href = '/settings/calendars/default/edit';
    edit.textContent = 'Edit';
    actions.append(edit);
    row.append(actions);
    el.list.append(row);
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
    title.append(name);
    const meta = document.createElement('div');
    meta.className = 'calendar-row__meta';
    meta.textContent = calendarMeta(calendar);
    main.append(title, meta);
    row.append(main);

    const actions = document.createElement('div');
    actions.className = 'calendar-row__actions';
    const edit = document.createElement('a');
    edit.className = 'btn btn--ghost btn--small';
    edit.href = `/settings/calendars/edit?name=${encodeURIComponent(calendar.name)}`;
    edit.textContent = 'Edit';
    actions.append(edit);
    if (calendar.source === 'web') {
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn--danger btn--small';
      remove.textContent = 'Remove';
      remove.addEventListener('click', () => removeCalendar(calendar, remove));
      actions.append(remove);
    }
    row.append(actions);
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
    try {
      const settings = await settingsApi.get();
      defaultAlarm = settings.default_alarm || null;
      if (settings.city || settings.country) {
        el.boardUrl.textContent = data.boardUrl || el.boardUrl.textContent;
      }
    } catch {
      defaultAlarm = null;
    }
    if (!sounds.length) {
      try {
        const soundData = await soundApi.list();
        sounds = Array.isArray(soundData.sounds) ? soundData.sounds : [];
      } catch {
        sounds = [];
      }
    }
    renderCalendars();
  } catch (error) {
    el.syncStatus.textContent = 'Could not load the calendar list.';
    el.list.replaceChildren();
    showAlert(el.alert, error.message || 'Could not load calendars.', 'error');
  }
}

async function syncNow() {
  hideAlert(el.alert);
  setLoading(el.syncBtn, true);
  try {
    await calendarApi.sync();
    showAlert(el.alert, 'Sync requested. The clock refreshes calendars in the background.', 'info');
    el.syncStatus.textContent = 'Sync requested…';
    setTimeout(() => loadCalendars({ quiet: true }), 1500);
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not start a sync.', 'error');
  } finally {
    setLoading(el.syncBtn, false);
  }
}

function init() {
  el.syncBtn.addEventListener('click', syncNow);
  loadCalendars();
}

const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
