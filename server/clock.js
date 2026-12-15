import { validateUrl } from './middleware/validate.js';

const REQUEST_TIMEOUT_MS = 60000;

export function savedBoardUrl(req) {
  return typeof req.session.url === 'string' ? req.session.url.trim() : '';
}

export function fail(message, status = 400) {
  const error = new Error(message);
  error.status = status;
  return error;
}

/**
 * Forward a request to the clock's small LAN API using the board address saved
 * in the session. The browser never talks to the board directly.
 */
export async function callClockUrl(
  baseUrl,
  path,
  { method = 'GET', body, headers = {}, timeoutMs = REQUEST_TIMEOUT_MS } = {},
) {
  const checked = validateUrl(baseUrl);
  if (!checked.ok) {
    throw fail('The clock address is not a valid http(s) URL.');
  }

  const target = checked.value.replace(/\/+$/, '') + path;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  const requestHeaders = { Accept: 'application/json', ...headers };
  let requestBody;
  if (body !== undefined) {
    if (Buffer.isBuffer(body)) {
      requestBody = body;
      if (!requestHeaders['Content-Type']) {
        requestHeaders['Content-Type'] = 'audio/mpeg';
      }
    } else {
      requestBody = JSON.stringify(body);
      if (!requestHeaders['Content-Type']) {
        requestHeaders['Content-Type'] = 'application/json';
      }
    }
  }

  let response;
  try {
    response = await fetch(target, {
      method,
      redirect: 'error',
      signal: controller.signal,
      headers: requestHeaders,
      body: requestBody,
    });
  } catch {
    throw fail(
      'Could not reach the clock. Check that the board is powered on and on the same Wi-Fi, and that the saved address includes the clock API port (usually :8080).',
      502,
    );
  } finally {
    clearTimeout(timer);
  }

  const text = await response.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = {};
    }
  }

  if (!response.ok) {
    throw fail(
      (data && data.error) || `The clock returned status ${response.status}.`,
      response.status >= 500 ? 502 : 400,
    );
  }

  return data && typeof data === 'object' ? data : {};
}

export async function callClock(req, path, options = {}) {
  const saved = savedBoardUrl(req);
  if (!saved) {
    throw fail('Save the clock address before managing the clock.');
  }
  try {
    return await callClockUrl(saved, path, options);
  } catch (error) {
    if (error && error.status === 400 && error.message === 'The clock address is not a valid http(s) URL.') {
      throw fail('The saved clock address is not a valid http(s) URL.', error.status);
    }
    throw error;
  }
}

export function handleError(res, error) {
  res.status(error.status || 500).json({
    error: error.message || 'Could not talk to the clock.',
  });
}
