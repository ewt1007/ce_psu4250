/**
 * In-memory user store.
 *
 * A single demo account is seeded from configuration at startup. The store is
 * deliberately small and synchronous so it can be swapped for a real database
 * later without changing the route handlers (they only call the helpers below).
 */
import config from '../config.js';
import { hashPassword, verifyPassword } from './password.js';

const users = [];

// Pre-computed dummy hash used to equalise timing when the account is unknown.
const DUMMY_HASH = hashPassword('placeholder-password-for-timing');

function seed() {
  users.push({
    id: 'user_1',
    username: config.auth.username,
    email: config.auth.email,
    displayName: config.auth.username,
    passwordHash: hashPassword(config.auth.password),
  });
}

seed();

export function toPublicUser(user) {
  if (!user) return null;
  const { id, username, email, displayName } = user;
  return { id, username, email, displayName };
}

export function findUserByIdentifier(identifier) {
  const key = String(identifier || '').trim().toLowerCase();
  if (!key) return null;
  return (
    users.find((u) => u.username.toLowerCase() === key) ||
    users.find((u) => u.email.toLowerCase() === key) ||
    null
  );
}

/**
 * Verify credentials in constant-ish time. Always performs a hash comparison,
 * even for unknown accounts, to avoid leaking which usernames exist.
 */
export function verifyCredentials(identifier, password) {
  const user = findUserByIdentifier(identifier);
  if (!user) {
    verifyPassword(password, DUMMY_HASH);
    return null;
  }
  if (!verifyPassword(password, user.passwordHash)) return null;
  return toPublicUser(user);
}
