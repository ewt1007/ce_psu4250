import { Router } from 'express';
import { validateUrl } from '../middleware/validate.js';
import { saveLastBoardUrl } from '../store/localState.js';

const router = Router();

/**
 * The clock address is stored in the session so it survives navigation between
 * pages. It is used server-side by the calendar-management proxy; it is never
 * opened in the browser, embedded in an iframe, or returned with a secret.
 */

/** Return the URL currently stored for this session. */
router.get('/', (req, res) => {
  res.json({ url: req.session.url || '' });
});

/** Validate, normalise and store a URL. */
router.post('/', (req, res) => {
  const result = validateUrl(req.body?.url);
  if (!result.ok) return res.status(400).json({ error: result.error });

  req.session.url = result.value;
  saveLastBoardUrl(result.value);
  req.session.save((err) => {
    if (err) return res.status(500).json({ error: 'Could not save the URL.' });
    return res.json({ url: result.value });
  });
});

/** Clear the stored URL. */
router.delete('/', (req, res) => {
  req.session.url = '';
  saveLastBoardUrl('');
  req.session.save((err) => {
    if (err) return res.status(500).json({ error: 'Could not clear the URL.' });
    return res.json({ url: '' });
  });
});

export default router;
