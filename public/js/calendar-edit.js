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

const originalName = new URLSearchParams(window.location.search).get('name') || '';
const el = {
  alert: $('#calendar-alert'),
  form: $('#calendar-form'),
  name: $('#calendar-name'),
  nameError: $('#calendar-name-error'),
  minutes: $('#calendar-minutes'),
  minutesError: $('#calendar-minutes-error'),
  sound: $('#calendar-sound'),
  auto: $('#calendar-auto'),
  submit: $('#save-calendar-btn'),
  back: $('#back-btn'),
};

function validate() {
  let valid = true;
  if (!el.name.value.trim()) {
    setFieldError(el.name, el.nameError, 'Enter a calendar name.');
    valid = false;
  } else setFieldError(el.name, el.nameError, '');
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
  el.minutes.addEventListener('input', () => setFieldError(el.minutes, el.minutesError, ''));
  if (!originalName) {
    showAlert(el.alert, 'No calendar selected.', 'error');
    return;
  }
  try {
    const data = await calendarApi.list();
    const calendar = (data.calendars || []).find((item) => item.name === originalName);
    if (!calendar) {
      showAlert(el.alert, `Calendar “${originalName}” was not found.`, 'error');
      return;
    }
    el.name.value = calendar.name;
    el.minutes.value = calendar.minutes_before;
    el.sound.value = calendar.sound;
    el.auto.checked = Boolean(calendar.auto_alarm);
    await loadSoundOptions(el.sound);
    el.sound.value = calendar.sound;
    if (![...el.sound.options].some((o) => o.value === calendar.sound)) {
      const option = document.createElement('option');
      option.value = calendar.sound;
      option.textContent = calendar.sound;
      el.sound.append(option);
      el.sound.value = calendar.sound;
    }
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not load the calendar.', 'error');
    return;
  }
  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    if (!validate()) return;
    setLoading(el.submit, true);
    try {
      await calendarApi.update(originalName, {
        name: el.name.value.trim(),
        minutes_before: Number(el.minutes.value),
        auto_alarm: el.auto.checked,
        sound: el.sound.value,
      });
      window.location.assign('/settings/calendars');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not save the calendar.', 'error');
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
