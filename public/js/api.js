/**
 * Thin JSON API client. Always sends the session cookie and normalises errors
 * into an Error with `.status` and `.data`.
 */
export async function api(path, { method = 'GET', body, signal, headers = {} } = {}) {
  const options = {
    method,
    credentials: 'same-origin',
    headers: { Accept: 'application/json', ...headers },
  };

  if (body !== undefined) {
    const rawBody =
      (typeof Blob !== 'undefined' && body instanceof Blob) ||
      (typeof ArrayBuffer !== 'undefined' &&
        (body instanceof ArrayBuffer || ArrayBuffer.isView(body))) ||
      typeof body === 'string';
    if (rawBody) {
      options.body = body;
    } else {
      if (!options.headers['Content-Type']) {
        options.headers['Content-Type'] = 'application/json';
      }
      options.body = JSON.stringify(body);
    }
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
  update: (name, calendar) => api(`/api/calendars/${encodeURIComponent(name)}`, { method: 'PUT', body: calendar }),
  remove: (name) => api(`/api/calendars/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  sync: () => api('/api/calendars/sync', { method: 'POST' }),
};

export const wifiApi = {
  list: () => api('/api/wifi'),
  add: (ssid, password) => api('/api/wifi/add', { method: 'POST', body: { ssid, password } }),
  saveOrder: (order) => api('/api/wifi/order', { method: 'POST', body: { order } }),
};

export const geocodeApi = {
  search: (q) => api(`/api/geocode?q=${encodeURIComponent(q)}`),
  reverse: (lat, lon) => api(`/api/geocode/reverse?lat=${encodeURIComponent(lat)}&lon=${encodeURIComponent(lon)}`),
};

export const settingsApi = {
  get: () => api('/api/settings'),
  update: (settings) => api('/api/settings', { method: 'POST', body: settings }),
};

export const soundApi = {
  list: () => api('/api/sounds'),
  upload: (name, file) =>
    api(`/api/sounds?name=${encodeURIComponent(name)}`, {
      method: 'POST',
      body: file,
      headers: { 'Content-Type': file.type || 'audio/mpeg' },
    }),
  remove: (name) => api(`/api/sounds/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  test: (name) => api(`/api/sounds/${encodeURIComponent(name)}/test`, { method: 'POST' }),
};
