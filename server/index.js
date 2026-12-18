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
import soundRoutes from './routes/sounds.js';
import settingsRoutes from './routes/settings.js';
import geocodeRoutes from './routes/geocode.js';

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
app.use('/api/sounds', requireAuth, soundRoutes);
app.use('/api/settings', requireAuth, settingsRoutes);
app.use('/api/geocode', requireAuth, geocodeRoutes);

// --- Pages (server-side route protection) ----------------------------------
app.get('/', redirectIfAuthenticated, (req, res) => {
  res.sendFile(path.join(publicDir, 'login.html'));
});
app.get('/dashboard', requireAuthPage, (req, res) => {
  res.sendFile(path.join(publicDir, 'dashboard.html'));
});
app.get('/board', requireAuthPage, (req, res) => {
  res.sendFile(path.join(publicDir, 'board.html'));
});
app.get('/url', requireAuthPage, (req, res) => {
  res.sendFile(path.join(publicDir, 'url.html'));
});
function clockPage(file) {
  return (req, res) => {
    if (!req.session.url) {
      return res.redirect('/url');
    }
    return res.sendFile(path.join(publicDir, file));
  };
}

app.get('/settings', requireAuthPage, clockPage('settings.html'));
app.get('/settings/general', requireAuthPage, (req, res) => {
  if (!req.session.url) return res.redirect('/url');
  return res.redirect('/settings');
});
app.get('/settings/display', requireAuthPage, (req, res) => {
  if (!req.session.url) return res.redirect('/url');
  return res.redirect('/settings');
});
app.get('/settings/alarms', requireAuthPage, clockPage('settings-alarms.html'));
app.get('/settings/alarms/add', requireAuthPage, clockPage('settings-alarms-add.html'));
app.get('/settings/calendars', requireAuthPage, clockPage('calendars.html'));
app.get('/settings/calendars/add', requireAuthPage, clockPage('calendar-add.html'));
app.get('/settings/calendars/default/edit', requireAuthPage, clockPage('default-alarm-edit.html'));
app.get('/settings/calendars/edit', requireAuthPage, clockPage('calendar-edit.html'));
app.get('/settings/wifi', requireAuthPage, clockPage('wifi.html'));
app.get('/settings/wifi/add', requireAuthPage, clockPage('wifi-add.html'));

// Legacy page URLs redirect into the Settings hub pages.
app.get('/calendars', requireAuthPage, (req, res) => {
  return res.redirect('/settings/calendars');
});
app.get('/wifi', requireAuthPage, (req, res) => {
  return res.redirect('/settings/wifi');
});
app.get('/alarms', requireAuthPage, (req, res) => {
  if (!req.session.url) return res.redirect('/url');
  return res.redirect('/settings/alarms');
});
app.get('/audio', requireAuthPage, (req, res) => {
  return res.redirect('/settings/alarms');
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
