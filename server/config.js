/**
 * Central configuration. Every value can be overridden with an environment
 * variable so the app can be deployed without code changes.
 */
const bool = (value, fallback = false) => {
  if (value === undefined || value === '') return fallback;
  return ['1', 'true', 'yes', 'on'].includes(String(value).toLowerCase());
};

const num = (value, fallback) => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

export const config = {
  env: process.env.NODE_ENV || 'development',
  port: num(process.env.PORT, 4250),
  host: process.env.HOST || '127.0.0.1',

  session: {
    name: 'ce_psu4250.sid',
    secret: process.env.SESSION_SECRET || '',
    maxAgeMs: num(process.env.SESSION_MAX_AGE_MS, 1000 * 60 * 60 * 8),
    secure: bool(process.env.SESSION_SECURE, false),
  },

  auth: {
    username: process.env.AUTH_USERNAME || 'demo',
    email: process.env.AUTH_EMAIL || 'demo@example.com',
    password: process.env.AUTH_PASSWORD || 'demo1234',
  },

  board: {
    ssid: process.env.BOARD_SSID || 'CE-PSU4250-Board',
    url: process.env.BOARD_URL || 'http://192.168.42.1:8080',
    passwordRequired: bool(process.env.BOARD_PASSWORD_REQUIRED, true),
  },
};

export default config;
