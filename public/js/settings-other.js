import { geocodeApi, settingsApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import {
  $,
  hideAlert,
  renderUserChip,
  setLoading,
  showAlert,
} from './ui.js';

const el = {
  alert: $('#settings-alert'),
  form: $('#general-form'),
  timezone: $('#setting-timezone'),
  snooze: $('#setting-snooze'),
  volume: $('#setting-volume'),
  volumeOutput: $('#setting-volume-output'),
  locations: $('#location-list'),
  addToggle: $('#add-location-toggle'),
  addPanel: $('#add-location-panel'),
  addSubmit: $('#add-location-submit'),
  addCancel: $('#add-location-cancel'),
  search: $('#location-search'),
  suggestions: $('#location-suggestions'),
  useLocation: $('#use-location-btn'),
  saveBtn: $('#save-general-btn'),
  displayForm: $('#display-form'),
  brightness: $('#setting-brightness'),
  brightnessOutput: $('#setting-brightness-output'),
  nightBrightness: $('#setting-night-brightness'),
  nightBrightnessOutput: $('#setting-night-brightness-output'),
  nightDimming: $('#setting-night-dimming'),
  nightAuto: $('#setting-night-auto'),
  nightStart: $('#setting-night-start'),
  nightEnd: $('#setting-night-end'),
  font: $('#setting-font'),
  wake: $('#setting-wake'),
  saveDisplay: $('#save-display-btn'),
};

let settings = null;
let searchResults = [];
let searchTimer = null;
let searchSequence = 0;
let permissionState = 'prompt';
let locationBusy = false;

async function refreshPermissionState() {
  if (!navigator.permissions || typeof navigator.permissions.query !== 'function') return;
  try {
    const permission = await navigator.permissions.query({ name: 'geolocation' });
    permissionState = permission.state;
  } catch {
    /* Permission API unavailable; treat as prompt. */
  }
}

function browserPermissionTarget() {
  const ua = navigator.userAgent || '';
  if (/Edg\//.test(ua)) {
    return {
      label: 'Microsoft Edge',
      url: 'edge://settings/content/location',
      path: 'Settings → Privacy, search, and services → Site permissions → Location',
    };
  }
  if (/Chrome\//.test(ua) && !/Chromium|OPR\//.test(ua)) {
    return {
      label: 'Google Chrome',
      url: 'chrome://settings/content/location',
      path: 'Settings → Privacy and security → Site settings → Location',
    };
  }
  if (/Firefox\//.test(ua)) {
    return {
      label: 'Firefox',
      url: 'about:preferences#privacy',
      path: 'Settings → Privacy & Security → Permissions → Location',
    };
  }
  if (/Safari\//.test(ua)) {
    return {
      label: 'Safari',
      url: 'x-apple.systempreferences:com.apple.preference.security?Privacy_LocationServices',
      path: 'Safari → Settings → Websites → Location (or macOS System Settings → Privacy & Security → Location Services)',
    };
  }
  return {
    label: 'your browser',
    url: 'chrome://settings/content/location',
    path: 'browser Settings → Site settings → Location',
  };
}

function permissionHelpMessage() {
  const target = browserPermissionTarget();
  return `Location permission is blocked. In ${target.label}, open ${target.path}, or go to ${target.url}, allow location access for this site, then try again.`;
}

function populateTimezones(current) {
  let zones = [];
  try {
    if (typeof Intl.supportedValuesOf === 'function') {
      zones = Intl.supportedValuesOf('timeZone');
    }
  } catch {
    zones = [];
  }
  if (!zones.length) {
    zones = ['America/New_York', 'America/Chicago', 'America/Denver', 'America/Los_Angeles', 'UTC', 'Europe/London'];
  }
  if (current && !zones.includes(current)) zones = [current, ...zones];
  el.timezone.replaceChildren();
  for (const zone of zones) {
    const option = document.createElement('option');
    option.value = zone;
    option.textContent = zone.replace(/_/g, ' ');
    el.timezone.append(option);
  }
  if (current) el.timezone.value = current;
}

function setTimezone(zone) {
  if (!zone) return;
  if (![...el.timezone.options].some((o) => o.value === zone)) {
    const option = document.createElement('option');
    option.value = zone;
    option.textContent = zone.replace(/_/g, ' ');
    el.timezone.append(option);
  }
  el.timezone.value = zone;
}

function updateVolumeOutput() {
  el.volumeOutput.textContent = `${el.volume.value}%`;
}

function locationLabel(location) {
  return [location.city, location.state, location.country].filter(Boolean).join(', ') || 'Unnamed location';
}

function isActiveLocation(location, data) {
  if (data.latitude == null || data.longitude == null) return false;
  return (
    Math.abs(Number(location.latitude) - Number(data.latitude)) < 0.0005 &&
    Math.abs(Number(location.longitude) - Number(data.longitude)) < 0.0005
  );
}

function renderLocations(data) {
  el.locations.replaceChildren();
  const locations = Array.isArray(data.locations) ? data.locations : [];
  if (!locations.length) {
    const empty = document.createElement('div');
    empty.className = 'empty-state';
    const title = document.createElement('p');
    title.className = 'empty-state__title';
    title.textContent = 'No saved locations';
    const note = document.createElement('p');
    note.className = 'empty-state__note';
    note.textContent = 'Press + Add location above to save your town or city.';
    empty.append(title, note);
    el.locations.append(empty);
    return;
  }
  for (const location of locations) {
    const row = document.createElement('div');
    row.className = 'location-row';
    const main = document.createElement('div');
    main.className = 'location-row__main';
    const title = document.createElement('div');
    title.className = 'location-row__title';
    const name = document.createElement('span');
    name.className = 'location-row__name';
    name.textContent = locationLabel(location);
    title.append(name);
    if (isActiveLocation(location, data)) {
      const badge = document.createElement('span');
      badge.className = 'badge badge--current';
      badge.textContent = 'Current';
      title.append(badge);
    }
    const meta = document.createElement('div');
    meta.className = 'location-row__meta';
    meta.textContent = location.timezone
      ? `Timezone: ${location.timezone}`
      : `${Number(location.latitude).toFixed(4)}, ${Number(location.longitude).toFixed(4)}`;
    main.append(title, meta);
    row.append(main);

    const actions = document.createElement('div');
    actions.className = 'location-row__actions';
    if (!isActiveLocation(location, data)) {
      const use = document.createElement('button');
      use.type = 'button';
      use.className = 'btn btn--ghost btn--small';
      use.textContent = 'Use';
      use.addEventListener('click', () => applyLocation(location));
      actions.append(use);
    }
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'btn btn--danger btn--small';
    remove.textContent = 'Remove';
    remove.addEventListener('click', () => removeLocation(location));
    actions.append(remove);
    row.append(actions);
    el.locations.append(row);
  }
}

const FONT_LABELS = {
  dejavu_sans: 'DejaVu Sans',
  dejavu_serif: 'DejaVu Serif',
  dejavu_mono: 'DejaVu Sans Mono',
  dejavu_bold: 'DejaVu Sans Bold',
};

function populateFonts(fonts, current) {
  const list = Array.isArray(fonts) && fonts.length ? fonts : Object.keys(FONT_LABELS);
  el.font.replaceChildren();
  for (const name of list) {
    const option = document.createElement('option');
    option.value = name;
    option.textContent = FONT_LABELS[name] || name;
    el.font.append(option);
  }
  if ([...el.font.options].some((option) => option.value === current)) {
    el.font.value = current;
  }
}

function updateDisplayOutputs() {
  el.brightnessOutput.textContent = `${el.brightness.value}%`;
  el.nightBrightnessOutput.textContent = `${el.nightBrightness.value}%`;
}

function syncNightControls() {
  el.nightBrightness.disabled = !el.nightDimming.checked;
  if (!el.nightDimming.checked) el.nightBrightness.value = el.brightness.value;
  el.nightStart.disabled = el.nightAuto.checked;
  el.nightEnd.disabled = el.nightAuto.checked;
  updateDisplayOutputs();
}

function fillDisplay(data) {
  populateFonts(data.fonts, data.font);
  el.brightness.value = data.backlight.brightness;
  el.nightBrightness.value = data.backlight.night_brightness;
  el.nightDimming.checked =
    data.backlight.night_brightness !== data.backlight.brightness;
  el.nightAuto.checked = Boolean(data.night_auto);
  el.nightStart.value = data.backlight.night_start;
  el.nightEnd.value = data.backlight.night_end;
  el.wake.value = data.backlight.wake_seconds;
  el.font.value = data.font;
  syncNightControls();
}

function fill(data) {
  settings = data;
  populateTimezones(data.timezone);
  el.snooze.value = data.snooze_minutes;
  el.volume.value = data.audio_volume;
  updateVolumeOutput();
  fillDisplay(data);
  renderLocations(data);
}

function activeLocationPayload(location) {
  return {
    city: location.city || '',
    state: location.state || '',
    country: location.country || '',
    latitude: Number(location.latitude),
    longitude: Number(location.longitude),
    timezone: location.timezone || el.timezone.value,
    night_auto: true,
  };
}

async function applyLocation(location) {
  hideAlert(el.alert);
  setTimezone(location.timezone);
  try {
    const data = await settingsApi.update({
      ...activeLocationPayload(location),
      locations: settings?.locations || [],
    });
    fill(data);
    showAlert(el.alert, `Using ${locationLabel(location)}. Timezone set to ${data.timezone}.`, 'success');
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not apply the location.', 'error');
  }
}

async function saveNewLocation(rawLocation) {
  hideAlert(el.alert);
  const location = {
    city: String(rawLocation.city || rawLocation.name || '').trim(),
    state: String(rawLocation.state || '').trim(),
    country: String(rawLocation.country || '').trim(),
    latitude: Number(rawLocation.latitude),
    longitude: Number(rawLocation.longitude),
    timezone: String(rawLocation.timezone || '').trim(),
  };
  if (!location.city && rawLocation.label) {
    location.city = String(rawLocation.label).split(',')[0].trim();
  }
  if (!location.city || !Number.isFinite(location.latitude) || !Number.isFinite(location.longitude)) {
    showAlert(el.alert, 'Choose a location suggestion with valid coordinates.', 'error');
    return;
  }
  const existing = Array.isArray(settings?.locations) ? settings.locations : [];
  const duplicate = existing.find(
    (item) =>
      Math.abs(Number(item.latitude) - location.latitude) < 0.0005 &&
      Math.abs(Number(item.longitude) - location.longitude) < 0.0005,
  );
  const locations = duplicate
    ? existing.map((item) => (item === duplicate ? location : item))
    : [...existing, location];
  setTimezone(location.timezone || el.timezone.value);
  try {
    const data = await settingsApi.update({
      ...activeLocationPayload(location),
      locations,
    });
    fill(data);
    closeAddPanel();
    showAlert(
      el.alert,
      `Saved ${locationLabel(location)}. Timezone set to ${data.timezone}; night times synced to sunrise/sunset.`,
      'success',
    );
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not save the location.', 'error');
  }
}

async function removeLocation(location) {
  const existing = Array.isArray(settings?.locations) ? settings.locations : [];
  const remaining = existing.filter(
    (item) =>
      !(
        Math.abs(Number(item.latitude) - Number(location.latitude)) < 0.0005 &&
        Math.abs(Number(item.longitude) - Number(location.longitude)) < 0.0005
      ),
  );
  hideAlert(el.alert);
  try {
    const payload = { locations: remaining };
    if (isActiveLocation(location, settings)) {
      if (remaining.length) {
        Object.assign(payload, activeLocationPayload(remaining[0]));
        setTimezone(remaining[0].timezone);
      } else {
        Object.assign(payload, {
          city: '',
          state: '',
          country: '',
          latitude: null,
          longitude: null,
        });
      }
    }
    const data = await settingsApi.update(payload);
    fill(data);
    showAlert(el.alert, `Removed ${locationLabel(location)}.`, 'success');
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not remove the location.', 'error');
  }
}

function closeAddPanel() {
  el.addPanel.hidden = true;
  el.search.value = '';
  closeSuggestions();
}

function closeSuggestions() {
  el.suggestions.hidden = true;
  el.suggestions.replaceChildren();
  searchResults = [];
}

function renderSuggestions(results) {
  searchResults = results;
  el.suggestions.replaceChildren();
  if (!results.length) {
    closeSuggestions();
    return;
  }
  for (const item of results) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'suggestion-item';
    button.setAttribute('role', 'option');
    button.textContent =
      item.label ||
      [item.name, item.state, item.country].filter(Boolean).join(', ');
    button.addEventListener('mousedown', (event) => event.preventDefault());
    button.addEventListener('click', () => {
      saveNewLocation(item);
    });
    el.suggestions.append(button);
  }
  el.suggestions.hidden = false;
}

function searchInputChanged() {
  clearTimeout(searchTimer);
  const query = el.search.value.trim();
  if (query.length < 2) {
    closeSuggestions();
    return;
  }
  searchTimer = setTimeout(async () => {
    const mine = ++searchSequence;
    el.suggestions.replaceChildren();
    const loading = document.createElement('div');
    loading.className = 'suggestion-item';
    loading.textContent = 'Searching…';
    el.suggestions.append(loading);
    el.suggestions.hidden = false;
    try {
      const data = await geocodeApi.search(query);
      if (mine !== searchSequence) return;
      renderSuggestions(Array.isArray(data.results) ? data.results : []);
    } catch {
      if (mine !== searchSequence) return;
      closeSuggestions();
    }
  }, 260);
}

async function load() {
  try {
    const data = await settingsApi.get();
    fill(data);
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not load settings.', 'error');
  }
}

async function init() {
  el.volume.addEventListener('input', updateVolumeOutput);
  el.addToggle.addEventListener('click', () => {
    el.addPanel.hidden = !el.addPanel.hidden;
    if (!el.addPanel.hidden) {
      el.search.focus();
      hideAlert(el.alert);
    }
  });
  el.addCancel.addEventListener('click', closeAddPanel);
  el.search.addEventListener('input', searchInputChanged);
  el.search.addEventListener('blur', () => setTimeout(closeSuggestions, 160));
  el.search.addEventListener('keydown', async (event) => {
    if (event.key === 'Escape') closeSuggestions();
    if (event.key === 'Enter') {
      event.preventDefault();
      if (searchResults.length) {
        saveNewLocation(searchResults[0]);
      } else if (el.search.value.trim()) {
        try {
          const data = await geocodeApi.search(el.search.value.trim());
          if (data.results && data.results.length) saveNewLocation(data.results[0]);
          else showAlert(el.alert, 'No matching location found.', 'error');
        } catch (error) {
          showAlert(el.alert, error.message || 'Could not search for that location.', 'error');
        }
      }
    }
  });
  el.addSubmit.addEventListener('click', async () => {
    if (searchResults.length) {
      saveNewLocation(searchResults[0]);
      return;
    }
    const query = el.search.value.trim();
    if (!query) {
      showAlert(el.alert, 'Type a town, state, and country first.', 'error');
      el.search.focus();
      return;
    }
    try {
      const data = await geocodeApi.search(query);
      if (data.results && data.results.length) saveNewLocation(data.results[0]);
      else showAlert(el.alert, 'No matching location found.', 'error');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not search for that location.', 'error');
    }
  });

  async function requestLocation() {
    if (locationBusy) return;
    locationBusy = true;
    hideAlert(el.alert);
    showAlert(el.alert, 'Requesting permission to use your location…', 'info');
    setLoading(el.useLocation, true);
    // Call getCurrentPosition synchronously in the click handler so the
    // browser shows its native location permission prompt.
    navigator.geolocation.getCurrentPosition(
      async (position) => {
        try {
          const latitude = Number(position.coords.latitude.toFixed(6));
          const longitude = Number(position.coords.longitude.toFixed(6));
          let city = '';
          let state = '';
          let country = '';
          let timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
          try {
            const place = await geocodeApi.reverse(latitude, longitude);
            if (place.result) {
              city = place.result.city || '';
              state = place.result.state || '';
              country = place.result.country || '';
              if (place.result.timezone) timezone = place.result.timezone;
            }
          } catch {
            /* Coordinates still work; use the browser timezone. */
          }
          await saveNewLocation({
            city: city || 'My location',
            state,
            country,
            latitude,
            longitude,
            timezone,
          });
          permissionState = 'granted';
        } finally {
          locationBusy = false;
          setLoading(el.useLocation, false);
        }
      },
      (error) => {
        locationBusy = false;
        setLoading(el.useLocation, false);
        if (error && error.code === 1) {
          permissionState = 'denied';
          showAlert(el.alert, permissionHelpMessage(), 'error');
        } else {
          showAlert(
            el.alert,
            'Could not get your location. Check that location services are on and try again.',
            'error',
          );
        }
      },
      { enableHighAccuracy: false, timeout: 15000, maximumAge: 0 },
    );
  }

  el.useLocation.addEventListener('click', async () => {
    if (!navigator.geolocation) {
      showAlert(el.alert, 'Location is not available in this browser.', 'error');
      return;
    }
    if (window.isSecureContext === false) {
      showAlert(
        el.alert,
        'Location permission requires a secure page. Open this site at http://127.0.0.1:4250 (or HTTPS), allow location in your browser, then try again.',
        'error',
      );
      return;
    }
    if (permissionState === 'denied') {
      showAlert(el.alert, permissionHelpMessage(), 'error');
      return;
    }
    requestLocation();
  });
  refreshPermissionState();

  el.brightness.addEventListener('input', () => {
    if (!el.nightDimming.checked) el.nightBrightness.value = el.brightness.value;
    updateDisplayOutputs();
  });
  el.nightBrightness.addEventListener('input', updateDisplayOutputs);
  el.nightDimming.addEventListener('change', syncNightControls);
  el.nightAuto.addEventListener('change', syncNightControls);
  el.displayForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    setLoading(el.saveDisplay, true);
    const backlight = {
      brightness: Number(el.brightness.value),
      night_dimming: el.nightDimming.checked,
      night_start: el.nightStart.value,
      night_end: el.nightEnd.value,
      wake_seconds: Number(el.wake.value),
    };
    if (el.nightDimming.checked) {
      backlight.night_brightness = Number(el.nightBrightness.value);
    }
    try {
      const data = await settingsApi.update({
        font: el.font.value,
        night_auto: el.nightAuto.checked,
        backlight,
      });
      fill(data);
      showAlert(el.alert, 'Display settings saved.', 'success');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not save display settings.', 'error');
    } finally {
      setLoading(el.saveDisplay, false);
    }
  });

  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    setLoading(el.saveBtn, true);
    try {
      const data = await settingsApi.update({
        timezone: el.timezone.value,
        snooze_minutes: Number(el.snooze.value),
        audio_volume: Number(el.volume.value),
      });
      fill(data);
      showAlert(el.alert, 'General settings saved.', 'success');
    } catch (error) {
      showAlert(el.alert, error.message || 'Could not save settings.', 'error');
    } finally {
      setLoading(el.saveBtn, false);
    }
  });
  await load();
}

const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
