/**
 * Password hashing built on Node's native scrypt implementation.
 *
 * Stored format: `scrypt$<salt-hex>$<hash-hex>`. Using a memory-hard KDF and a
 * per-password random salt avoids pulling in native dependencies while still
 * providing strong, industry-standard password storage.
 */
import { randomBytes, scryptSync, timingSafeEqual } from 'node:crypto';

const KEY_LENGTH = 64;

export function hashPassword(password) {
  const salt = randomBytes(16).toString('hex');
  const hash = scryptSync(String(password), salt, KEY_LENGTH).toString('hex');
  return `scrypt$${salt}$${hash}`;
}

export function verifyPassword(password, stored) {
  if (typeof stored !== 'string') return false;
  const [scheme, salt, hash] = stored.split('$');
  if (scheme !== 'scrypt' || !salt || !hash) return false;

  const expected = Buffer.from(hash, 'hex');
  const derived = scryptSync(String(password), salt, expected.length || KEY_LENGTH);
  if (derived.length !== expected.length) return false;

  return timingSafeEqual(derived, expected);
}
