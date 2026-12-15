import { boardApi, urlApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import { $, renderUserChip } from './ui.js';

const el = {
  boardStatus: $('#dash-board-status'),
  urlStatus: $('#dash-url-status'),
  calendarsStatus: $('#dash-calendars-status'),
  wifiStatus: $('#dash-wifi-status'),
};

function setClockFeatureState(ready) {
  const text = ready ? '' : ' — set the clock address first';
  el.calendarsStatus.textContent = `Open calendars${text}`;
  el.wifiStatus.textContent = `Open Wi-Fi${text}`;
}

async function init() {
  try {
    const board = await boardApi.get();
    const network = board.network || board.ssid;
    if (board.state === 'connected') {
      el.boardStatus.textContent = `Connected over ${network}`;
    } else if (board.state === 'failed') {
      el.boardStatus.textContent = `Connection failed · ${network}`;
    } else {
      el.boardStatus.textContent = `Not connected · ${network}`;
    }
  } catch {
    el.boardStatus.textContent = 'Could not load board status';
  }

  try {
    const { url } = await urlApi.get();
    if (url) {
      el.urlStatus.textContent = url;
      setClockFeatureState(true);
    } else {
      el.urlStatus.textContent = 'Not set — required for clock features';
      setClockFeatureState(false);
    }
  } catch {
    el.urlStatus.textContent = 'Could not load saved clock address';
    setClockFeatureState(false);
  }
}

/* --- Bootstrap (runs after all declarations above) ------------------------ */
const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
