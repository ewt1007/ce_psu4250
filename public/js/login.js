import { authApi } from './api.js';
import {
  $,
  hideAlert,
  setFieldError,
  setLoading,
  showAlert,
} from './ui.js';

const form = $('#login-form');
const identifierInput = $('#identifier');
const passwordInput = $('#password');
const alertBox = $('#login-alert');
const submitBtn = $('#login-submit');
const toggleBtn = $('#toggle-password');

// If a valid session already exists, skip straight to the dashboard.
authApi
  .me()
  .then(() => window.location.replace('/dashboard'))
  .catch(() => {
    /* Not signed in — stay on the login page. */
  });

/* --- Password visibility toggle ------------------------------------------- */
toggleBtn.addEventListener('click', () => {
  const showing = passwordInput.type === 'text';
  passwordInput.type = showing ? 'password' : 'text';
  toggleBtn.setAttribute('aria-pressed', String(!showing));
  toggleBtn.setAttribute('aria-label', showing ? 'Show password' : 'Hide password');
  toggleBtn.title = showing ? 'Show password' : 'Hide password';
  passwordInput.focus();
});

/* --- Validation ------------------------------------------------------------ */
function validate() {
  let valid = true;

  if (!identifierInput.value.trim()) {
    setFieldError(identifierInput, $('#identifier-error'), 'Enter your username or email.');
    valid = false;
  } else {
    setFieldError(identifierInput, $('#identifier-error'), '');
  }

  if (!passwordInput.value) {
    setFieldError(passwordInput, $('#password-error'), 'Enter your password.');
    valid = false;
  } else if (passwordInput.value.length < 4) {
    setFieldError(passwordInput, $('#password-error'), 'Password is too short.');
    valid = false;
  } else {
    setFieldError(passwordInput, $('#password-error'), '');
  }

  return valid;
}

[identifierInput, passwordInput].forEach((input) => {
  input.addEventListener('input', () => {
    hideAlert(alertBox);
    const errorEl = input === identifierInput ? $('#identifier-error') : $('#password-error');
    setFieldError(input, errorEl, '');
  });
});

/* --- Submit ---------------------------------------------------------------- */
form.addEventListener('submit', async (event) => {
  event.preventDefault();
  hideAlert(alertBox);

  if (!validate()) return;

  setLoading(submitBtn, true);
  try {
    await authApi.login(identifierInput.value.trim(), passwordInput.value);
    submitBtn.querySelector('.btn__label').textContent = 'Redirecting…';
    window.location.assign('/board');
  } catch (error) {
    setLoading(submitBtn, false);
    submitBtn.querySelector('.btn__label').textContent = 'Sign in';
    showAlert(alertBox, error.message || 'Sign in failed. Please try again.', 'error');
    if (error.status === 401) {
      setFieldError(passwordInput, $('#password-error'), 'Incorrect username/email or password.');
    }
    passwordInput.focus();
    passwordInput.select();
  }
});
