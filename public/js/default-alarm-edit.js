import { settingsApi, soundApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setLoading,
  showAlert,
} from './ui.js';

const el = {
  alert: $('#settings-alert'),
  form: $('#default-alarm-form'),
  time: $('#setting-default-time'),
  sound: $('#setting-default-sound'),
  enabled: $('#setting-default-enabled'),
  saveBtn: $('#save-default-alarm-btn'),
  backBtn: $('#back-btn'),
};

let sounds = [];

function populateSounds(selected) {
  const options = sounds.length ? sounds : [{ name: selected || 'beep', label: selected || 'beep' }];
  el.sound.replaceChildren();
  for (const sound of options) {
    const option = document.createElement('option');
    option.value = sound.name;
    option.textContent = sound.label || sound.name;
    el.sound.append(option);
  }
  if ([...el.sound.options].some((option) => option.value === selected)) {
    el.sound.value = selected;
  }
}

async function init() {
  el.backBtn.addEventListener('click', () => window.location.assign('/settings/calendars'));
  try {
    const [settings, soundData] = await Promise.all([
      settingsApi.get(),
      soundApi.list().catch(() => ({ sounds: [] })),
    ]);
    sounds = Array.isArray(soundData.sounds) ? soundData.sounds : [];
    el.time.value = settings.default_alarm.time;
    el.enabled.checked = Boolean(settings.default_alarm.enabled);
    populateSounds(settings.default_alarm.sound);
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not load the default alarm.', 'error');
    return;
  }
  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    setLoading(el.saveBtn, true);
    try {
      await settingsApi.update({
        default_alarm: {
          time: el.time.value,
          enabled: el.enabled.checked,
          sound: el.sound.value,
        },
      });
      window.location.assign('/settings/calendars');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not save the default alarm.', 'error');
      setLoading(el.saveBtn, false);
    }
  });
}

const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
