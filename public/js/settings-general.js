import { settingsApi } from './api.js';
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
  latitude: $('#setting-latitude'),
  longitude: $('#setting-longitude'),
  useLocation: $('#use-location-btn'),
  saveBtn: $('#save-general-btn'),
  backBtn: $('#back-btn'),
};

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
    zones = [
      'America/New_York', 'America/Chicago', 'America/Denver',
      'America/Los_Angeles', 'UTC', 'Europe/London', 'Europe/Paris',
      'Asia/Tokyo',
    ];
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

function updateVolumeOutput() {
  el.volumeOutput.textContent = `${el.volume.value}%`;
}

function fill(data) {
  populateTimezones(data.timezone);
  el.snooze.value = data.snooze_minutes;
  el.volume.value = data.audio_volume;
  el.latitude.value = data.latitude ?? '';
  el.longitude.value = data.longitude ?? '';
  updateVolumeOutput();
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
  el.backBtn.addEventListener('click', () => window.location.assign('/settings'));
  el.useLocation.addEventListener('click', () => {
    if (!navigator.geolocation) {
      showAlert(el.alert, 'Location is not available in this browser.', 'error');
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (position) => {
        el.latitude.value = position.coords.latitude.toFixed(6);
        el.longitude.value = position.coords.longitude.toFixed(6);
        showAlert(el.alert, 'Location filled from this device. Save to apply.', 'success');
      },
      () => showAlert(el.alert, 'Could not get your location.', 'error'),
      { timeout: 10000 },
    );
  });
  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    setLoading(el.saveBtn, true);
    const rawLat = el.latitude.value.trim();
    const rawLon = el.longitude.value.trim();
    const payload = {
      timezone: el.timezone.value,
      snooze_minutes: Number(el.snooze.value),
      audio_volume: Number(el.volume.value),
      latitude: rawLat === '' ? null : Number(rawLat),
      longitude: rawLon === '' ? null : Number(rawLon),
    };
    try {
      const data = await settingsApi.update(payload);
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
