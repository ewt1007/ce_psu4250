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

const MAX_SOUND_BYTES = 10 * 1024 * 1024;
const el = {
  alert: $('#settings-alert'),
  form: $('#audio-form'),
  soundName: $('#sound-name'),
  soundNameError: $('#sound-name-error'),
  soundFile: $('#sound-file'),
  soundFileError: $('#sound-file-error'),
  importBtn: $('#import-sound-btn'),
  backBtn: $('#back-btn'),
};

async function init() {
  el.backBtn.addEventListener('click', () => window.location.assign('/settings/alarms'));
  el.soundName.addEventListener('input', () => setFieldError(el.soundName, el.soundNameError, ''));
  el.soundFile.addEventListener('change', () => {
    setFieldError(el.soundFile, el.soundFileError, '');
    const file = el.soundFile.files && el.soundFile.files[0];
    if (file && !el.soundName.value.trim()) {
      el.soundName.value = file.name.replace(/\.mp3$/i, '');
    }
  });
  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    let valid = true;
    const name = el.soundName.value.trim();
    if (!name) {
      setFieldError(el.soundName, el.soundNameError, 'Enter a sound name.');
      valid = false;
    } else {
      setFieldError(el.soundName, el.soundNameError, '');
    }
    const file = el.soundFile.files && el.soundFile.files[0];
    if (!file) {
      setFieldError(el.soundFile, el.soundFileError, 'Choose an MP3 file to import.');
      valid = false;
    } else if (!/\.mp3$/i.test(file.name) && file.type !== 'audio/mpeg') {
      setFieldError(el.soundFile, el.soundFileError, 'Only MP3 files (.mp3) are supported.');
      valid = false;
    } else if (file.size > MAX_SOUND_BYTES) {
      setFieldError(el.soundFile, el.soundFileError, 'MP3 file is too large (max 10 MB).');
      valid = false;
    } else {
      setFieldError(el.soundFile, el.soundFileError, '');
    }
    if (!valid) return;
    setLoading(el.importBtn, true);
    try {
      await soundApi.upload(name, file);
      window.location.assign('/settings/alarms');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not import the sound.', 'error');
      setLoading(el.importBtn, false);
    }
  });
}

const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
