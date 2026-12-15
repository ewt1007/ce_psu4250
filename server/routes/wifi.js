import { Router } from 'express';
import { callClock, handleError, savedBoardUrl } from '../clock.js';
import { saveStoredNetworkNames } from '../store/localState.js';

const router = Router();

const MAX_NETWORKS = 64;
const MAX_SSID_BYTES = 32;

function cleanNewNetwork(body) {
  if (!body || typeof body !== 'object') {
    return { ok: false, error: 'Expected a network object.' };
  }
  const ssid = typeof body.ssid === 'string' ? body.ssid.trim() : '';
  if (!ssid) return { ok: false, error: 'Network name is required.' };
  if (Buffer.byteLength(ssid, 'utf8') > MAX_SSID_BYTES) {
    return { ok: false, error: 'Network name is too long (max 32 bytes).' };
  }
  if ([...ssid].some((ch) => ch.charCodeAt(0) < 32 || ch === '"' || ch === '\\')) {
    return { ok: false, error: 'Network name contains unsupported characters.' };
  }
  const rawPassword = body.password === undefined ? '' : body.password;
  if (typeof rawPassword !== 'string') {
    return { ok: false, error: 'Password must be text.' };
  }
  const password = rawPassword;
  if (password) {
    if ([...password].some((ch) => ch.charCodeAt(0) < 32 || ch === '"' || ch === '\\')) {
      return { ok: false, error: 'Password contains unsupported characters.' };
    }
    const isHexPsk = /^[0-9a-fA-F]{64}$/.test(password);
    if (!isHexPsk && (password.length < 8 || password.length > 63)) {
      return { ok: false, error: 'Password must be 8 to 63 characters.' };
    }
  }
  return { ok: true, value: { ssid, password } };
}

/** List the Wi-Fi networks saved on the clock, highest priority first. */
router.get('/', async (req, res) => {
  try {
    const data = await callClock(req, '/api/wifi');
    if (Array.isArray(data.networks)) {
      saveStoredNetworkNames(data.networks.map((network) => network.ssid));
    }
    return res.json({ ...data, boardUrl: savedBoardUrl(req) });
  } catch (error) {
    return handleError(res, error);
  }
});

/** Add a new saved Wi-Fi network to the clock (credentials go straight to the board). */
router.post('/add', async (req, res) => {
  const result = cleanNewNetwork(req.body);
  if (!result.ok) return res.status(400).json({ error: result.error });
  try {
    const data = await callClock(req, '/api/wifi/add', {
      method: 'POST',
      body: result.value,
    });
    if (Array.isArray(data.networks)) {
      saveStoredNetworkNames(data.networks.map((network) => network.ssid));
    }
    return res.status(201).json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

/** Apply a new priority order. The body is { order: [networkId, ...] }. */
router.post('/order', async (req, res) => {
  const order = req.body && req.body.order;
  if (
    !Array.isArray(order) ||
    order.length === 0 ||
    order.length > MAX_NETWORKS ||
    !order.every((value) => Number.isInteger(value))
  ) {
    return res.status(400).json({
      error: 'Order must be a non-empty list of integer network ids.',
    });
  }

  try {
    const data = await callClock(req, '/api/wifi/order', {
      method: 'POST',
      body: { order },
    });
    if (Array.isArray(data.networks)) {
      saveStoredNetworkNames(data.networks.map((network) => network.ssid));
    }
    return res.json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

export default router;
