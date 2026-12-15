import { calendarApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import { loadSoundOptions } from './calendar-form.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setFieldError,
  setLoading,
  showAlert,
} from './ui.js';

const el = {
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
  submit: $('#add-calendar-btn'),
  back: $('#back-btn'),
};

function validate() {
  let valid = true;
  const name = el.name.value.trim();
  if (!name) {
    setFieldError(el.name, el.nameError, 'Enter a calendar name.');
    valid = false;
  } else setFieldError(el.name, el.nameError, '');

  const rawUrl = el.url.value.trim();
  let parsed = null;
  try { parsed = new URL(rawUrl); } catch { parsed = null; }
  if (!rawUrl) {
    setFieldError(el.url, el.urlError, 'Paste the secret iCal URL.');
    valid = false;
  } else if (!parsed || !['http:', 'https:'].includes(parsed.protocol)) {
    setFieldError(el.url, el.urlError, 'Enter a valid http:// or https:// Google Calendar iCal URL.');
    valid = false;
  } else setFieldError(el.url, el.urlError, '');

  const minutes = el.minutes.value.trim() === '' ? Number.NaN : Number(el.minutes.value);
  if (!Number.isInteger(minutes) || minutes < 0 || minutes > 720) {
    setFieldError(el.minutes, el.minutesError, 'Use a whole number from 0 to 720.');
    valid = false;
  } else setFieldError(el.minutes, el.minutesError, '');
  return valid;
}

async function init() {
  el.back.addEventListener('click', () => window.location.assign('/settings/calendars'));
  el.name.addEventListener('input', () => setFieldError(el.name, el.nameError, ''));
  el.url.addEventListener('input', () => setFieldError(el.url, el.urlError, ''));
  el.minutes.addEventListener('input', () => setFieldError(el.minutes, el.minutesError, ''));
  await loadSoundOptions(el.sound);
  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    if (!validate()) return;
    setLoading(el.submit, true);
    try {
      await calendarApi.add({
        name: el.name.value.trim(),
        url: el.url.value.trim(),
        minutes_before: Number(el.minutes.value),
        auto_alarm: el.auto.checked,
        sound: el.sound.value,
      });
      window.location.assign('/settings/calendars');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not add the calendar.', 'error');
      setLoading(el.submit, false);
    }
  });
}

const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
