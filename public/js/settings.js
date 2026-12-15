import { urlApi } from './api.js';
import { requireSession, bindLogout } from './guard.js';
import { $, renderUserChip } from './ui.js';

async function init() {
  const status = $('#settings-address-status');
  try {
    const { url } = await urlApi.get();
    if (status) status.textContent = url ? url : 'Not set — required for clock features';
  } catch {
    if (status) status.textContent = 'Could not load saved clock address';
  }
}

const user = await requireSession();
if (user) {
  renderUserChip(user);
  bindLogout();
  init();
}
