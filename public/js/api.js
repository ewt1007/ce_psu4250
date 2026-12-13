/**
 * Thin JSON API client. Always sends the session cookie and normalises errors
 * into an Error with `.status` and `.data`.
 */
export async function api(path, { method = 'GET', body, signal } = {}) {
  const options = {
    method,
    credentials: 'same-origin',
    headers: { Accept: 'application/json' },
  };

  if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  if (signal) options.signal = signal;

  let response;
  try {
    response = await fetch(path, options);
  } catch (networkError) {
    if (networkError.name === 'AbortError') throw networkError;
    const err = new Error('Network error. Please check your connection and try again.');
    err.status = 0;
    throw err;
  }

  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!response.ok) {
    const error = new Error((data && data.error) || `Request failed (${response.status}).`);
    error.status = response.status;
    error.data = data;
    throw error;
  }

  return data;
}

export const authApi = {
  me: () => api('/api/auth/me'),
  login: (identifier, password) => api('/api/auth/login', { method: 'POST', body: { identifier, password } }),
  logout: () => api('/api/auth/logout', { method: 'POST' }),
};

export const boardApi = {
  get: () => api('/api/board'),
  setStatus: (state, extra = {}) => api('/api/board/status', { method: 'POST', body: { state, ...extra } }),
};

export const urlApi = {
  get: () => api('/api/url'),
  save: (url) => api('/api/url', { method: 'POST', body: { url } }),
  clear: () => api('/api/url', { method: 'DELETE' }),
};

export const calendarApi = {
  list: () => api('/api/calendars'),
  add: (calendar) => api('/api/calendars', { method: 'POST', body: calendar }),
  remove: (name) => api(`/api/calendars/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  sync: () => api('/api/calendars/sync', { method: 'POST' }),
};

export const wifiApi = {
  list: () => api('/api/wifi'),
  saveOrder: (order) => api('/api/wifi/order', { method: 'POST', body: { order } }),
};
