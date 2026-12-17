import { Router } from 'express';

const router = Router();
const cache = new Map();
const MAX_CACHE = 100;

function remember(key, value) {
  if (cache.size >= MAX_CACHE) {
    const first = cache.keys().next().value;
    cache.delete(first);
  }
  cache.set(key, value);
}

async function fetchJson(url, timeoutMs = 6000) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, {
      signal: controller.signal,
      headers: {
        Accept: 'application/json',
        'User-Agent': 'CE-PSU4250-clock-webapp/1.0',
      },
    });
    if (!response.ok) throw new Error(`Geocoder returned ${response.status}`);
    return await response.json();
  } finally {
    clearTimeout(timer);
  }
}

async function lookupTimezone(lat, lon) {
  try {
    const data = await fetchJson(
      `https://api.open-meteo.com/v1/forecast?latitude=${encodeURIComponent(lat)}&longitude=${encodeURIComponent(lon)}&current=temperature_2m&timezone=auto&forecast_days=1`,
      4000,
    );
    return typeof data.timezone === 'string' ? data.timezone : '';
  } catch {
    return '';
  }
}

async function nominatimSearch(q) {
  const data = await fetchJson(
    `https://nominatim.openstreetmap.org/search?format=jsonv2&addressdetails=1&limit=5&q=${encodeURIComponent(q)}`,
    7000,
  );
  const items = Array.isArray(data) ? data.slice(0, 5) : [];
  const results = [];
  for (const item of items) {
    const lat = Number(item.lat);
    const lon = Number(item.lon);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
    const address = item.address && typeof item.address === 'object' ? item.address : {};
    const city = String(
      address.city || address.town || address.village || address.municipality || address.hamlet || address.county || '',
    );
    const state = String(address.state || '');
    const country = String(address.country || '');
    const timezone = await lookupTimezone(lat, lon);
    results.push({
      name: city || String(item.name || q),
      state,
      country,
      latitude: lat,
      longitude: lon,
      timezone,
      label: String(item.display_name || [city, state, country].filter(Boolean).join(', ')),
    });
  }
  return results;
}

/** Autocomplete town/city names using the Open-Meteo geocoding API. */
router.get('/', async (req, res) => {
  const q = typeof req.query.q === 'string' ? req.query.q.trim() : '';
  if (q.length < 2) return res.json({ results: [] });
  if (q.length > 100) return res.status(400).json({ error: 'Search text is too long.' });
  const key = q.toLowerCase();
  if (cache.has(key)) return res.json({ results: cache.get(key) });
  try {
    const data = await fetchJson(
      `https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(q)}&count=6&language=en&format=json`,
    );
    let results = (Array.isArray(data.results) ? data.results : [])
      .filter((item) => typeof item.latitude === 'number' && typeof item.longitude === 'number')
      .map((item) => ({
        name: String(item.name || ''),
        state: String(item.admin1 || ''),
        country: String(item.country || ''),
        latitude: item.latitude,
        longitude: item.longitude,
        timezone: String(item.timezone || ''),
      }))
      .filter((item) => item.name);
    if (!results.length && (q.includes(',') || q.includes(' '))) {
      try {
        results = await nominatimSearch(q);
      } catch {
        results = [];
      }
    }
    remember(key, results);
    return res.json({ results });
  } catch {
    try {
      const results = await nominatimSearch(q);
      remember(key, results);
      return res.json({ results });
    } catch {
      return res.status(502).json({ error: 'Could not load city suggestions right now.' });
    }
  }
});

/** Resolve coordinates to a town/state/country name for "Use my location". */
router.get('/reverse', async (req, res) => {
  const lat = Number(req.query.lat);
  const lon = Number(req.query.lon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) {
    return res.status(400).json({ error: 'Valid latitude and longitude are required.' });
  }
  try {
    const data = await fetchJson(
      `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${lat}&lon=${lon}&zoom=10&addressdetails=1`,
    );
    const address = data && typeof data.address === 'object' ? data.address : {};
    const timezone = await lookupTimezone(lat, lon);
    return res.json({
      result: {
        city: String(address.city || address.town || address.village || address.municipality || address.county || ''),
        state: String(address.state || ''),
        country: String(address.country || ''),
        timezone,
      },
    });
  } catch {
    return res.status(502).json({ error: 'Could not look up the place name.' });
  }
});

export default router;
