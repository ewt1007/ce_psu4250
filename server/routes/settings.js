import { Router } from 'express';
import { callClock, handleError, savedBoardUrl } from '../clock.js';

const router = Router();

const ALLOWED = new Set([
  'timezone',
  'snooze_minutes',
  'audio_volume',
  'font',
  'default_alarm',
  'backlight',
  'latitude',
  'longitude',
  'night_auto',
  'city',
  'state',
  'country',
  'locations',
]);

function cleanSettings(body) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    return { ok: false, error: 'Expected a settings object.' };
  }
  const value = {};
  for (const [key, raw] of Object.entries(body)) {
    if (!ALLOWED.has(key)) {
      return { ok: false, error: `Unknown setting: ${key}.` };
    }
    if ((key === 'default_alarm' || key === 'backlight') && (!raw || typeof raw !== 'object' || Array.isArray(raw))) {
      return { ok: false, error: `'${key}' must be an object.` };
    }
    value[key] = raw;
  }
  if (!Object.keys(value).length) {
    return { ok: false, error: 'No settings to update.' };
  }
  return { ok: true, value };
}

/** Read the clock's public settings. */
router.get('/', async (req, res) => {
  try {
    const data = await callClock(req, '/api/settings');
    return res.json({ ...data, boardUrl: savedBoardUrl(req) });
  } catch (error) {
    return handleError(res, error);
  }
});

/** Update one or more clock settings. */
router.post('/', async (req, res) => {
  const checked = cleanSettings(req.body);
  if (!checked.ok) return res.status(400).json({ error: checked.error });
  try {
    const data = await callClock(req, '/api/settings', {
      method: 'POST',
      body: checked.value,
    });
    return res.json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

export default router;
