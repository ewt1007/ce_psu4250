/**
 * Small DOM/UI helpers shared by all three pages.
 */

export const $ = (selector, scope = document) => scope.querySelector(selector);
export const $$ = (selector, scope = document) => Array.from(scope.querySelectorAll(selector));

/** Show/hide an element using the shared `.is-visible` convention. */
export function setVisible(el, visible) {
  if (!el) return;
  el.classList.toggle('is-visible', Boolean(visible));
}

/** Show an alert box with a message and variant. */
export function showAlert(el, message, variant = 'error') {
  if (!el) return;
  el.classList.remove('alert--error', 'alert--success', 'alert--info');
  el.classList.add(`alert--${variant}`, 'is-visible');
  const text = el.querySelector('[data-alert-text]');
  if (text) text.textContent = message;
  else el.textContent = message;
}

export function hideAlert(el) {
  setVisible(el, false);
}

/** Toggle the loading state of a button (disables it and shows a spinner). */
export function setLoading(button, loading) {
  if (!button) return;
  button.disabled = Boolean(loading);
  const spinner = button.querySelector('.spinner');
  setVisible(spinner, loading);
}

/** Show or clear a field-level error message. */
export function setFieldError(input, errorEl, message) {
  if (input) input.classList.toggle('input--invalid', Boolean(message));
  if (!errorEl) return;
  if (message) {
    const text = errorEl.querySelector('[data-error-text]') || errorEl;
    text.textContent = message;
    errorEl.classList.add('is-visible');
  } else {
    errorEl.classList.remove('is-visible');
  }
}

/** Derive up to two initials from a user object for the avatar chip. */
export function initialsFor(user) {
  const source = (user && (user.displayName || user.username || user.email)) || '?';
  const parts = String(source).split(/[\s._@-]+/).filter(Boolean);
  const initials = (parts[0]?.[0] || '') + (parts[1]?.[0] || '');
  return (initials || source[0] || '?').toUpperCase();
}

/** Render the signed-in user into the top bar, if present. */
export function renderUserChip(user) {
  const avatar = $('[data-user-avatar]');
  const name = $('[data-user-name]');
  if (avatar) avatar.textContent = initialsFor(user);
  if (name) name.textContent = (user && (user.displayName || user.username)) || 'User';
}
