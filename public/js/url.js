import { urlApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setFieldError,
  setLoading,
  setVisible,
  showAlert,
} from './ui.js';

const el = {
  form: $('#url-form'),
  input: $('#url-input'),
  error: $('#url-error'),
  alert: $('#url-alert'),
  submitBtn: $('#submit-btn'),
  clearBtn: $('#clear-btn'),
  backBtn: $('#back-btn'),
  result: $('#url-result'),
  resultValue: $('#url-result-value'),
  continueBtn: $('#continue-btn'),
};

/**
 * Validate a URL entirely on the client (mirrors the server rule).
 * The value is stored for the calendar-management step; the server uses it to
 * reach the clock only when the user adds or manages calendars.
 */
function validate(raw) {
  const value = raw.trim();
  if (!value) return { ok: false, error: 'Please enter a URL.' };
  if (value.length > 2048) return { ok: false, error: 'URL is too long (max 2048 characters).' };

  let parsed;
  try {
    parsed = new URL(value);
  } catch {
    return { ok: false, error: 'Enter a valid URL, e.g. http://192.168.42.1.' };
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { ok: false, error: 'Only http:// and https:// URLs are supported.' };
  }
  if (!parsed.hostname) return { ok: false, error: 'URL must include a host.' };
  return { ok: true, value: parsed.toString() };
}

function showResult(url) {
  el.resultValue.textContent = url;
  setVisible(el.result, Boolean(url));
  el.continueBtn.hidden = !url;
}

async function init() {
  // Restore any previously stored URL for this session.
  try {
    const { url } = await urlApi.get();
    if (url) {
      el.input.value = url;
      showResult(url);
    }
  } catch {
    /* Not fatal — the field simply starts empty. */
  }

  el.input.addEventListener('input', () => {
    hideAlert(el.alert);
    setFieldError(el.input, el.error, '');
  });

  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);

    const check = validate(el.input.value);
    if (!check.ok) {
      setFieldError(el.input, el.error, check.error);
      el.input.focus();
      return;
    }
    setFieldError(el.input, el.error, '');

    setLoading(el.submitBtn, true);
    try {
      const { url } = await urlApi.save(el.input.value);
      el.input.value = url;
      showResult(url);
      showAlert(el.alert, 'Clock address saved.', 'success');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not save the URL.', 'error');
    } finally {
      setLoading(el.submitBtn, false);
    }
  });

  el.clearBtn.addEventListener('click', async () => {
    hideAlert(el.alert);
    setFieldError(el.input, el.error, '');
    el.input.value = '';
    showResult('');
    try {
      await urlApi.clear();
    } catch {
      /* Clearing locally is enough even if the request fails. */
    }
    el.input.focus();
  });

  el.backBtn.addEventListener('click', () => {
    window.location.assign('/dashboard');
  });

  el.continueBtn.addEventListener('click', () => {
    window.location.assign('/dashboard');
  });
}

/* --- Bootstrap (runs after all declarations above) ------------------------ */
const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
