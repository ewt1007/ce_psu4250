import { Router } from 'express';
import { callClock, handleError, savedBoardUrl } from '../clock.js';
import { validateUrl } from '../middleware/validate.js';

const router = Router();

const MAX_NAME = 64;
const MAX_MINUTES = 720;

function cleanCalendar(body) {
  if (!body || typeof body !== 'object') {
    return { ok: false, error: 'Expected a calendar object.' };
  }

  const name = typeof body.name === 'string' ? body.name.trim() : '';
  if (!name) return { ok: false, error: 'Calendar name is required.' };
  if (name.length > MAX_NAME) {
    return { ok: false, error: `Calendar name is too long (max ${MAX_NAME} characters).` };
  }

  const url = validateUrl(body.url);
  if (!url.ok) {
    return { ok: false, error: `iCal URL: ${url.error}` };
  }

  const minutes = body.minutes_before === undefined ? 15 : body.minutes_before;
  if (!Number.isInteger(minutes) || minutes < 0 || minutes > MAX_MINUTES) {
    return { ok: false, error: `Minutes before must be a whole number from 0 to ${MAX_MINUTES}.` };
  }

  const autoAlarm = body.auto_alarm === undefined ? true : body.auto_alarm;
  if (typeof autoAlarm !== 'boolean') {
    return { ok: false, error: 'Auto alarm must be true or false.' };
  }

  const rawSound = typeof body.sound === 'string' ? body.sound.trim().toLowerCase() : 'beep';
  const sound = rawSound || 'beep';

  return {
    ok: true,
    value: {
      name,
      url: url.value,
      minutes_before: minutes,
      auto_alarm: autoAlarm,
      sound,
    },
  };
}

/** List the calendars currently configured on the clock. */
router.get('/', async (req, res) => {
  try {
    const data = await callClock(req, '/api/calendars');
    return res.json({ ...data, boardUrl: savedBoardUrl(req) });
  } catch (error) {
    return handleError(res, error);
  }
});

/** Add a Google Calendar iCal feed to the clock. */
router.post('/', async (req, res) => {
  const result = cleanCalendar(req.body);
  if (!result.ok) return res.status(400).json({ error: result.error });

  try {
    const data = await callClock(req, '/api/calendars', {
      method: 'POST',
      body: result.value,
    });
    return res.status(201).json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

function cleanCalendarEdit(body) {
  if (!body || typeof body !== 'object') {
    return { ok: false, error: 'Expected a calendar object.' };
  }
  if ('url' in body || 'url_env' in body) {
    return { ok: false, error: 'Calendar URL cannot be changed here.' };
  }
  const value = {};
  if (body.name !== undefined) {
    const name = typeof body.name === 'string' ? body.name.trim() : '';
    if (!name) return { ok: false, error: 'Calendar name is required.' };
    if (name.length > MAX_NAME) {
      return { ok: false, error: `Calendar name is too long (max ${MAX_NAME} characters).` };
    }
    value.name = name;
  }
  if (body.minutes_before !== undefined) {
    if (!Number.isInteger(body.minutes_before) || body.minutes_before < 0 || body.minutes_before > MAX_MINUTES) {
      return { ok: false, error: `Minutes before must be a whole number from 0 to ${MAX_MINUTES}.` };
    }
    value.minutes_before = body.minutes_before;
  }
  if (body.auto_alarm !== undefined) {
    if (typeof body.auto_alarm !== 'boolean') {
      return { ok: false, error: 'Auto alarm must be true or false.' };
    }
    value.auto_alarm = body.auto_alarm;
  }
  if (body.sound !== undefined) {
    if (typeof body.sound !== 'string' || !body.sound.trim()) {
      return { ok: false, error: 'Alarm sound is required.' };
    }
    value.sound = body.sound.trim().toLowerCase();
  }
  if (!Object.keys(value).length) {
    return { ok: false, error: 'No calendar changes provided.' };
  }
  return { ok: true, value };
}

/** Edit an existing clock calendar's metadata (never its secret URL). */
router.put('/:name', async (req, res) => {
  const name = typeof req.params.name === 'string' ? req.params.name.trim() : '';
  if (!name) return res.status(400).json({ error: 'Calendar name is required.' });
  const result = cleanCalendarEdit(req.body);
  if (!result.ok) return res.status(400).json({ error: result.error });
  try {
    const data = await callClock(
      req,
      `/api/calendars/${encodeURIComponent(name)}`,
      { method: 'PUT', body: result.value },
    );
    return res.json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

/** Ask the clock to refresh all calendars immediately. */
router.post('/sync', async (req, res) => {
  try {
    const data = await callClock(req, '/api/calendars/sync', { method: 'POST' });
    return res.status(202).json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

/** Remove a calendar that was added through this website. */
router.delete('/:name', async (req, res) => {
  const name = typeof req.params.name === 'string' ? req.params.name.trim() : '';
  if (!name) return res.status(400).json({ error: 'Calendar name is required.' });

  try {
    const data = await callClock(
      req,
      `/api/calendars/${encodeURIComponent(name)}`,
      { method: 'DELETE' },
    );
    return res.json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

export default router;
