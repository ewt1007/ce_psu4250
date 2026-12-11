/**
 * Client-side route guard. The server also protects page and API routes, so
 * this is a second layer that improves UX (fast redirect, no flash of content).
 *
 * Returns the authenticated user, or redirects to the login page and returns
 * `null` (callers should stop initialising in that case).
 */
import { authApi } from './api.js';

export async function requireSession() {
  try {
    const { user } = await authApi.me();
    return user;
  } catch {
    window.location.replace('/');
    return null;
  }
}

/** Wire up every logout button on the page. */
export function bindLogout() {
  const buttons = document.querySelectorAll('[data-action="logout"]');
  buttons.forEach((btn) => {
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        await authApi.logout();
      } catch {
        /* Ignore network errors — clear the client either way. */
      }
      window.location.replace('/');
    });
  });
}
