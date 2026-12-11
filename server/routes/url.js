import { Router } from 'express';
import { validateUrl } from '../middleware/validate.js';

const router = Router();

/**
 * The URL is stored as opaque data in the session so it survives navigation
 * between pages. It is intentionally never fetched, resolved, pinged, embedded
 * or navigated to anywhere in this application.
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
  req.session.save((err) => {
    if (err) return res.status(500).json({ error: 'Could not save the URL.' });
    return res.json({ url: result.value });
  });
});

/** Clear the stored URL. */
router.delete('/', (req, res) => {
  req.session.url = '';
  req.session.save((err) => {
    if (err) return res.status(500).json({ error: 'Could not clear the URL.' });
    return res.json({ url: '' });
  });
});

export default router;
