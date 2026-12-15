import { soundApi } from './api.js';

export async function loadSoundOptions(select) {
  try {
    const data = await soundApi.list();
    const sounds = Array.isArray(data.sounds) ? data.sounds : [];
    if (!sounds.length) return;
    const selected = select.value || 'beep';
    select.replaceChildren();
    for (const sound of sounds) {
      const option = document.createElement('option');
      option.value = sound.name;
      option.textContent = sound.label || sound.name;
      select.append(option);
    }
    if ([...select.options].some((o) => o.value === selected)) select.value = selected;
  } catch {
    /* Keep the built-in fallback options. */
  }
}
