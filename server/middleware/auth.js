/**
 * Session guards.
 *
 * `requireAuth` protects JSON API routes (401 on failure).
 * `requireAuthPage` protects server-rendered page routes (redirect to login).
 */
export function requireAuth(req, res, next) {
  if (req.session && req.session.user) return next();
  return res.status(401).json({ error: 'Authentication required.' });
}

export function requireAuthPage(req, res, next) {
  if (req.session && req.session.user) return next();
  return res.redirect('/');
}

/** Redirect already-authenticated users away from the login page. */
export function redirectIfAuthenticated(req, res, next) {
  if (req.session && req.session.user) return res.redirect('/dashboard');
  return next();
}
