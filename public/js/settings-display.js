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
  form: $('#display-form'),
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
  saveBtn: $('#save-display-btn'),
  backBtn: $('#back-btn'),
};

function updateOutputs() {
  el.brightnessOutput.textContent = `${el.brightness.value}%`;
  el.nightBrightnessOutput.textContent = `${el.nightBrightness.value}%`;
}

function syncNightControls() {
  el.nightBrightness.disabled = !el.nightDimming.checked;
  if (!el.nightDimming.checked) el.nightBrightness.value = el.brightness.value;
  el.nightStart.disabled = el.nightAuto.checked;
  el.nightEnd.disabled = el.nightAuto.checked;
  updateOutputs();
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
  if ([...el.font.options].some((o) => o.value === current)) el.font.value = current;
}

function fill(data) {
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

async function init() {
  el.brightness.addEventListener('input', () => {
    if (!el.nightDimming.checked) el.nightBrightness.value = el.brightness.value;
    updateOutputs();
  });
  el.nightBrightness.addEventListener('input', updateOutputs);
  el.nightDimming.addEventListener('change', syncNightControls);
  el.nightAuto.addEventListener('change', syncNightControls);
  el.backBtn.addEventListener('click', () => window.location.assign('/settings'));
  el.form.addEventListener('submit', async (event) => {
    event.preventDefault();
    hideAlert(el.alert);
    setLoading(el.saveBtn, true);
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
      setLoading(el.saveBtn, false);
    }
  });
  try {
    const data = await settingsApi.get();
    fill(data);
  } catch (error) {
    showAlert(el.alert, error.message || 'Could not load settings.', 'error');
  }
}

const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
