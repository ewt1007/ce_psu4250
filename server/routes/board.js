import { Router } from 'express';
import config from '../config.js';

const router = Router();

const VALID_STATES = new Set(['disconnected', 'connecting', 'connected', 'failed']);

function getBoard(req) {
  return req.session.board || { state: 'disconnected', updatedAt: null, connectedAt: null };
}

/** Board hotspot details + persisted connection state for this session. */
router.get('/', (req, res) => {
  const board = getBoard(req);
  res.json({
    ssid: config.board.ssid,
    boardUrl: config.board.url,
    passwordRequired: config.board.passwordRequired,
    state: board.state || 'disconnected',
    updatedAt: board.updatedAt || null,
    connectedAt: board.connectedAt || null,
  });
});

/**
 * Persist the connection state for this session.
 *
 * The actual reachability probe happens in the browser (only the client is on
 * the board's hotspot network). The client reports the outcome here so it can
 * be preserved across navigation.
 */
router.post('/status', (req, res) => {
  const state = typeof req.body?.state === 'string' ? req.body.state : '';
  if (!VALID_STATES.has(state)) {
    return res.status(400).json({ error: 'Invalid connection state.' });
  }

  const now = new Date().toISOString();
  const previous = getBoard(req);

  req.session.board = {
    state,
    updatedAt: now,
    connectedAt: state === 'connected' ? now : previous.connectedAt || null,
  };

  req.session.save((err) => {
    if (err) return res.status(500).json({ error: 'Could not save connection state.' });
    return res.json({ ok: true, state, updatedAt: now });
  });
});

export default router;
