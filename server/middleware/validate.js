/**
 * Small, dependency-free input validation/sanitisation helpers.
 *
 * Every helper returns `{ ok: true, value }` or `{ ok: false, error }` so route
 * handlers can respond with a consistent 400 payload.
 */

const MAX_IDENTIFIER = 254; // RFC 5321 max email length
const MAX_PASSWORD = 200;
const MAX_URL = 2048;

export function validateCredentials(body = {}) {
  const rawIdentifier = body.identifier ?? body.username ?? body.email;
  const rawPassword = body.password;

  if (typeof rawIdentifier !== 'string' || typeof rawPassword !== 'string') {
    return { ok: false, error: 'Username/email and password are required.' };
  }

  const identifier = rawIdentifier.trim();
  if (!identifier || !rawPassword) {
    return { ok: false, error: 'Username/email and password are required.' };
  }

  if (identifier.length > MAX_IDENTIFIER || rawPassword.length > MAX_PASSWORD) {
    return { ok: false, error: 'Invalid username/email or password.' };
  }

  return { ok: true, value: { identifier, password: rawPassword } };
}

/**
 * Validate a user-supplied URL. Only http/https URLs with a host are accepted.
 * The value is normalised via the WHATWG URL parser. Note: the URL is treated
 * purely as data — it is never requested, resolved, or navigated to.
 */
export function validateUrl(value) {
  if (typeof value !== 'string') {
    return { ok: false, error: 'URL must be text.' };
  }

  const raw = value.trim();
  if (!raw) return { ok: false, error: 'Please enter a URL.' };
  if (raw.length > MAX_URL) {
    return { ok: false, error: `URL is too long (max ${MAX_URL} characters).` };
  }

  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    return { ok: false, error: 'Enter a valid URL, e.g. http://192.168.42.1.' };
  }

  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { ok: false, error: 'Only http:// and https:// URLs are supported.' };
  }
  if (!parsed.hostname) {
    return { ok: false, error: 'URL must include a host.' };
  }

  return { ok: true, value: parsed.toString() };
}
