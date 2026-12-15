import { soundApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setFieldError,
  setLoading,
  showAlert,
} from './ui.js';

const MAX_BYTES = 10 * 1024 * 1024;

const el = {
  boardUrl: $('#audio-board-url'),
  alert: $('#audio-alert'),
  form: $('#audio-form'),
  name: $('#sound-name'),
  nameError: $('#sound-name-error'),
  file: $('#sound-file'),
  fileError: $('#sound-file-error'),
  importBtn: $('#import-sound-btn'),
  list: $('#sound-list'),
  status: $('#sound-status'),
  refreshBtn: $('#refresh-sounds-btn'),
  backBtn: $('#audio-back-btn'),
};

let sounds = [];
let activeTest = null;

function formatSize(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return 'MP3';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function makeBadge(text, modifier) {
  const badge = document.createElement('span');
  badge.className = `badge ${modifier}`;
  badge.textContent = text;
  return badge;
}

function renderEmpty() {
  const empty = document.createElement('div');
  empty.className = 'empty-state';
  const title = document.createElement('p');
  title.className = 'empty-state__title';
  title.textContent = 'No sounds on the clock';
  const note = document.createElement('p');
  note.className = 'empty-state__note';
  note.textContent = 'Import an MP3 sound above to make it available for alarms.';
  empty.append(title, note);
  el.list.append(empty);
}

function clearActiveTest() {
  if (!activeTest) return;
  clearTimeout(activeTest.timer);
  if (activeTest.button) {
    activeTest.button.disabled = false;
    activeTest.button.textContent = 'Test';
  }
  activeTest = null;
}

async function testSound(sound, button) {
  hideAlert(el.alert);
  clearActiveTest();
  button.disabled = true;
  button.textContent = 'Playing…';
  try {
    const data = await soundApi.test(sound.name);
    const seconds = Number(data.seconds) || 5;
    const shown = Math.round(seconds * 10) / 10;
    showAlert(
      el.alert,
      `Playing “${sound.label || sound.name}” on the clock for ${shown} seconds.`,
      'info',
    );
    const timer = setTimeout(() => {
      if (activeTest && activeTest.button === button) {
        activeTest = null;
        button.disabled = false;
        button.textContent = 'Test';
      }
    }, seconds * 1000);
    activeTest = { button, timer };
  } catch (error) {
    button.disabled = false;
    button.textContent = 'Test';
    showAlert(el.alert, error.message || 'Could not play the sound on the clock.', 'error');
  }
}

async function removeSound(sound, button) {
  const confirmed = window.confirm(
    `Remove "${sound.label || sound.name}" from the clock? Calendars using it will fall back to beep.`,
  );
  if (!confirmed) return;
  button.disabled = true;
  hideAlert(el.alert);
  try {
    await soundApi.remove(sound.name);
    showAlert(el.alert, `Removed "${sound.label || sound.name}".`, 'success');
    await loadSounds({ quiet: true });
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not remove the sound.', 'error');
    button.disabled = false;
  }
}

function renderSounds() {
  el.list.replaceChildren();
  if (!sounds.length) {
    renderEmpty();
    return;
  }
  for (const sound of sounds) {
    const row = document.createElement('div');
    row.className = 'sound-row';

    const main = document.createElement('div');
    main.className = 'sound-row__main';

    const title = document.createElement('div');
    title.className = 'sound-row__title';
    title.append(
      makeBadge(
        sound.builtin ? 'Built-in' : 'Imported',
        sound.builtin ? 'badge--config' : 'badge--web',
      ),
    );
    const name = document.createElement('span');
    name.className = 'sound-row__name';
    name.textContent = sound.label || sound.name;
    title.append(name);

    const meta = document.createElement('div');
    meta.className = 'sound-row__meta';
    meta.textContent = `${formatSize(sound.size)} · ${sound.filename || `${sound.name}.mp3`}`;

    main.append(title, meta);
    row.append(main);

    const actions = document.createElement('div');
    actions.className = 'sound-row__actions';

    const test = document.createElement('button');
    test.type = 'button';
    test.className = 'btn btn--ghost btn--small';
    test.textContent = 'Test';
    test.setAttribute(
      'aria-label',
      `Play ${sound.label || sound.name} on the clock for 5 seconds`,
    );
    test.addEventListener('click', () => testSound(sound, test));
    actions.append(test);

    if (!sound.builtin) {
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'btn btn--danger btn--small';
      remove.textContent = 'Remove';
      remove.addEventListener('click', () => removeSound(sound, remove));
      actions.append(remove);
    }

    row.append(actions);
    el.list.append(row);
  }
}

async function loadSounds({ quiet = false } = {}) {
  clearActiveTest();
  if (!quiet) el.status.textContent = 'Loading sounds…';
  try {
    const data = await soundApi.list();
    sounds = Array.isArray(data.sounds) ? data.sounds : [];
    if (data.boardUrl) el.boardUrl.textContent = data.boardUrl;
    const imported = sounds.filter((sound) => !sound.builtin).length;
    el.status.textContent = `${sounds.length} sound${sounds.length === 1 ? '' : 's'} (${imported} imported).`;
    renderSounds();
  } catch (error) {
    sounds = [];
    el.status.textContent = 'Could not load sounds from the clock.';
    renderSounds();
    showAlert(el.alert, error.message || 'Could not load sounds.', 'error');
  }
}

async function importSound(event) {
  event.preventDefault();
  hideAlert(el.alert);

  let valid = true;
  const name = el.name.value.trim();
  if (!name) {
    setFieldError(el.name, el.nameError, 'Enter a sound name.');
    valid = false;
  } else {
    setFieldError(el.name, el.nameError, '');
  }

  const file = el.file.files && el.file.files[0];
  if (!file) {
    setFieldError(el.file, el.fileError, 'Choose an MP3 file to import.');
    valid = false;
  } else if (!/\.mp3$/i.test(file.name) && file.type !== 'audio/mpeg') {
    setFieldError(el.file, el.fileError, 'Only MP3 files (.mp3) are supported.');
    valid = false;
  } else if (file.size > MAX_BYTES) {
    setFieldError(el.file, el.fileError, 'MP3 file is too large (max 10 MB).');
    valid = false;
  } else {
    setFieldError(el.file, el.fileError, '');
  }

  if (!valid) return;

  setLoading(el.importBtn, true);
  try {
    await soundApi.upload(name, file);
    showAlert(el.alert, `Imported "${name}" as an MP3 sound.`, 'success');
    el.form.reset();
    await loadSounds({ quiet: true });
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not import the sound.', 'error');
  } finally {
    setLoading(el.importBtn, false);
  }
}

async function init() {
  el.form.addEventListener('submit', importSound);
  el.name.addEventListener('input', () => setFieldError(el.name, el.nameError, ''));
  el.file.addEventListener('change', () => {
    setFieldError(el.file, el.fileError, '');
    const file = el.file.files && el.file.files[0];
    if (file && !el.name.value.trim()) {
      el.name.value = file.name.replace(/\.mp3$/i, '');
    }
  });
  el.refreshBtn.addEventListener('click', () => {
    hideAlert(el.alert);
    loadSounds();
  });
  el.backBtn.addEventListener('click', () => window.location.assign('/dashboard'));
  await loadSounds();
}

/* --- Bootstrap (runs after all declarations above) ------------------------ */
const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
