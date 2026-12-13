import express from 'express';
import session from 'express-session';
import { randomBytes } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import config from './config.js';
import { securityHeaders } from './middleware/security.js';
import { requireAuth, requireAuthPage, redirectIfAuthenticated } from './middleware/auth.js';
import authRoutes from './routes/auth.js';
import boardRoutes from './routes/board.js';
import urlRoutes from './routes/url.js';
import calendarRoutes from './routes/calendars.js';
import wifiRoutes from './routes/wifi.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const publicDir = path.join(__dirname, '..', 'public');

const app = express();
app.disable('x-powered-by');
app.set('trust proxy', 1);

// --- Global middleware -----------------------------------------------------
app.use(securityHeaders);
app.use(express.json({ limit: '16kb' }));
app.use(express.urlencoded({ extended: false, limit: '16kb' }));

const sessionSecret = config.session.secret || randomBytes(32).toString('hex');
if (!config.session.secret) {
  console.warn(
    '[session] SESSION_SECRET is not set — using a random secret. ' +
      'Sessions will be invalidated on every restart. Set SESSION_SECRET for production.',
  );
}

app.use(
  session({
    name: config.session.name,
    secret: sessionSecret,
    resave: false,
    saveUninitialized: false,
    rolling: true,
    cookie: {
      httpOnly: true,
      sameSite: 'lax',
      secure: config.session.secure,
      maxAge: config.session.maxAgeMs,
    },
  }),
);

// --- API routes ------------------------------------------------------------
app.use('/api/auth', authRoutes);
app.use('/api/board', requireAuth, boardRoutes);
app.use('/api/url', requireAuth, urlRoutes);
app.use('/api/calendars', requireAuth, calendarRoutes);
app.use('/api/wifi', requireAuth, wifiRoutes);

// --- Pages (server-side route protection) ----------------------------------
app.get('/', redirectIfAuthenticated, (req, res) => {
  res.sendFile(path.join(publicDir, 'login.html'));
});
app.get('/board', requireAuthPage, (req, res) => {
  res.sendFile(path.join(publicDir, 'board.html'));
});
app.get('/url', requireAuthPage, (req, res) => {
  res.sendFile(path.join(publicDir, 'url.html'));
});
app.get('/calendars', requireAuthPage, (req, res) => {
  if (!req.session.url) {
    return res.redirect('/url');
  }
  return res.sendFile(path.join(publicDir, 'calendars.html'));
});
app.get('/wifi', requireAuthPage, (req, res) => {
  if (!req.session.url) {
    return res.redirect('/url');
  }
  return res.sendFile(path.join(publicDir, 'wifi.html'));
});

// --- Static assets (css/js) ------------------------------------------------
app.use(express.static(publicDir, { index: false, extensions: false }));

// --- 404 + error handling --------------------------------------------------
app.use((req, res) => {
  res.status(404).json({ error: 'Not found.' });
});

// eslint-disable-next-line no-unused-vars
app.use((err, req, res, next) => {
  console.error('[error]', err);
  if (err && err.type === 'entity.too.large') {
    return res.status(413).json({ error: 'Request payload too large.' });
  }
  if (err && err.type === 'entity.parse.failed') {
    return res.status(400).json({ error: 'Invalid JSON body.' });
  }
  return res.status(500).json({ error: 'Internal server error.' });
});

const server = app.listen(config.port, config.host, () => {
  console.log(`\n  CE-PSU4250 web app running`);
  console.log(`  ➜  http://${config.host}:${config.port}\n`);
  console.log(`  Demo login: ${config.auth.username} / ${config.auth.email}`);
  console.log(`  Board SSID: ${config.board.ssid}  (${config.board.url})\n`);
});

// Graceful shutdown so in-flight requests finish and the port is released.
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    console.log(`\n[server] Received ${signal}, shutting down...`);
    server.close(() => process.exit(0));
  });
}

export default app;
