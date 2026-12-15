import express, { Router } from 'express';
import { callClock, handleError, savedBoardUrl } from '../clock.js';

const router = Router();

const MAX_NAME = 64;
const MAX_SOUND_BYTES = 10 * 1024 * 1024;

function cleanName(value) {
  if (typeof value !== 'string') return { ok: false, error: 'Sound name is required.' };
  const name = value.trim();
  if (!name) return { ok: false, error: 'Sound name is required.' };
  if (name.length > MAX_NAME) {
    return { ok: false, error: `Sound name is too long (max ${MAX_NAME} characters).` };
  }
  if ([...name].some((ch) => ch.charCodeAt(0) < 32)) {
    return { ok: false, error: 'Sound name contains control characters.' };
  }
  return { ok: true, value: name };
}

/** List all MP3 alarm sounds on the clock. */
router.get('/', async (req, res) => {
  try {
    const data = await callClock(req, '/api/sounds');
    return res.json({ ...data, boardUrl: savedBoardUrl(req) });
  } catch (error) {
    return handleError(res, error);
  }
});

/** Import an MP3 sound: raw audio bytes in the body, ?name=... in the query. */
router.post(
  '/',
  express.raw({ type: () => true, limit: MAX_SOUND_BYTES }),
  async (req, res) => {
    const checked = cleanName(req.query.name);
    if (!checked.ok) return res.status(400).json({ error: checked.error });
    if (!Buffer.isBuffer(req.body) || req.body.length === 0) {
      return res.status(400).json({ error: 'MP3 file is empty.' });
    }
    if (req.body.length > MAX_SOUND_BYTES) {
      return res.status(413).json({ error: 'MP3 file is too large (max 10 MB).' });
    }
    try {
      const data = await callClock(
        req,
        `/api/sounds?name=${encodeURIComponent(checked.value)}`,
        {
          method: 'POST',
          body: req.body,
          headers: { 'Content-Type': 'audio/mpeg' },
        },
      );
      return res.status(201).json(data);
    } catch (error) {
      return handleError(res, error);
    }
  },
);

/** Ask the clock to play a sound for 5 seconds. */
router.post('/:name/test', async (req, res) => {
  const checked = cleanName(req.params.name);
  if (!checked.ok) return res.status(400).json({ error: checked.error });
  try {
    const data = await callClock(
      req,
      `/api/sounds/${encodeURIComponent(checked.value)}/test`,
      { method: 'POST' },
    );
    return res.status(202).json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

/** Remove an imported sound by name. */
router.delete('/:name', async (req, res) => {
  const checked = cleanName(req.params.name);
  if (!checked.ok) return res.status(400).json({ error: checked.error });
  try {
    const data = await callClock(
      req,
      `/api/sounds/${encodeURIComponent(checked.value)}`,
      { method: 'DELETE' },
    );
    return res.json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

export default router;
