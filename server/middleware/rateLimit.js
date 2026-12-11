/**
 * Minimal fixed-window rate limiter.
 *
 * Used to slow down credential stuffing on the login endpoint. In-memory is
 * fine for a single-process deployment; swap for a shared store when scaling.
 */
export function rateLimit({ windowMs = 60_000, max = 10, keyFn } = {}) {
  const hits = new Map();

  const key = keyFn || ((req) => req.ip);

  return function limiter(req, res, next) {
    const now = Date.now();
    const bucketKey = key(req);
    const entry = hits.get(bucketKey);

    if (!entry || now - entry.start >= windowMs) {
      hits.set(bucketKey, { start: now, count: 1 });
      // Opportunistic cleanup to keep the map from growing unbounded.
      if (hits.size > 5000) {
        for (const [k, v] of hits) {
          if (now - v.start >= windowMs) hits.delete(k);
        }
      }
      return next();
    }

    entry.count += 1;
    if (entry.count > max) {
      const retryAfter = Math.ceil((entry.start + windowMs - now) / 1000);
      res.setHeader('Retry-After', String(retryAfter));
      return res
        .status(429)
        .json({ error: `Too many attempts. Please try again in ${retryAfter}s.` });
    }

    return next();
  };
}
