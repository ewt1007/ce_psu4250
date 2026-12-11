import { Router } from 'express';
import { verifyCredentials } from '../store/users.js';
import { rateLimit } from '../middleware/rateLimit.js';
import { validateCredentials } from '../middleware/validate.js';
import config from '../config.js';

const router = Router();

// Slow down brute-force attempts against the login endpoint.
const loginLimiter = rateLimit({ windowMs: 5 * 60 * 1000, max: 10 });

/** Current session user (used by the client-side route guard). */
router.get('/me', (req, res) => {
  if (req.session && req.session.user) {
    return res.json({ user: req.session.user });
  }
  return res.status(401).json({ error: 'Not authenticated.' });
});

/** Authenticate and start a fresh session. */
router.post('/login', loginLimiter, (req, res) => {
  const result = validateCredentials(req.body);
  if (!result.ok) return res.status(400).json({ error: result.error });

  const user = verifyCredentials(result.value.identifier, result.value.password);
  if (!user) {
    return res.status(401).json({ error: 'Invalid username/email or password.' });
  }

  // Regenerate the session id on login to prevent session fixation.
  req.session.regenerate((err) => {
    if (err) return res.status(500).json({ error: 'Could not start your session.' });

    req.session.user = user;
    req.session.board = { state: 'disconnected', updatedAt: null, connectedAt: null };
    req.session.url = '';

    req.session.save((saveErr) => {
      if (saveErr) return res.status(500).json({ error: 'Could not start your session.' });
      return res.json({ user });
    });
  });
});

/** Destroy the current session. */
router.post('/logout', (req, res) => {
  if (!req.session) return res.json({ ok: true });

  req.session.destroy(() => {
    res.clearCookie(config.session.name);
    res.json({ ok: true });
  });
});

export default router;
