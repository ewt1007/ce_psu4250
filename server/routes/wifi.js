import { Router } from 'express';
import { callClock, handleError, savedBoardUrl } from '../clock.js';

const router = Router();

const MAX_NETWORKS = 64;

/** List the Wi-Fi networks saved on the clock, highest priority first. */
router.get('/', async (req, res) => {
  try {
    const data = await callClock(req, '/api/wifi');
    return res.json({ ...data, boardUrl: savedBoardUrl(req) });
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
    return res.json(data);
  } catch (error) {
    return handleError(res, error);
  }
});

export default router;
