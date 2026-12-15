import { wifiApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setFieldError,
  setLoading,
  showAlert,
} from './ui.js';

const el = {
  alert: $('#wifi-alert'),
  form: $('#wifi-add-form'),
  ssid: $('#wifi-new-ssid'),
  ssidError: $('#wifi-new-ssid-error'),
  password: $('#wifi-new-password'),
  passwordError: $('#wifi-new-password-error'),
  toggle: $('#toggle-new-wifi-password'),
  submit: $('#add-wifi-btn'),
  back: $('#back-btn'),
};

function validate() {
  let valid = true;
  const ssid = el.ssid.value.trim();
  if (!ssid) {
    setFieldError(el.ssid, el.ssidError, 'Enter a network name.');
    valid = false;
  } else if (new TextEncoder().encode(ssid).length > 32) {
    setFieldError(el.ssid, el.ssidError, 'Network name is too long (max 32 bytes).');
    valid = false;
  } else setFieldError(el.ssid, el.ssidError, '');

  const password = el.password.value;
  if (password) {
    const isHexPsk = /^[0-9a-fA-F]{64}$/.test(password);
    if (!isHexPsk && (password.length < 8 || password.length > 63)) {
      setFieldError(el.password, el.passwordError, 'Password must be 8 to 63 characters.');
      valid = false;
    } else setFieldError(el.password, el.passwordError, '');
  } else setFieldError(el.password, el.passwordError, '');
  return valid;
}

async function init() {
  el.back.addEventListener('click', () => window.location.assign('/settings/wifi'));
  el.ssid.addEventListener('input', () => setFieldError(el.ssid, el.ssidError, ''));
  el.password.addEventListener('input', () => setFieldError(el.password, el.passwordError, ''));
  el.toggle.addEventListener('click', () => {
    const showing = el.password.type === 'text';
    el.password.type = showing ? 'password' : 'text';
    el.toggle.setAttribute('aria-pressed', String(!showing));
    el.toggle.setAttribute('aria-label', showing ? 'Show password' : 'Hide password');
    el.password.focus();
  });
  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    if (!validate()) return;
    setLoading(el.submit, true);
    try {
      await wifiApi.add(el.ssid.value.trim(), el.password.value);
      window.location.assign('/settings/wifi');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not add the Wi-Fi network.', 'error');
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
