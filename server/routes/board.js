import { Router } from 'express';
import config from '../config.js';
import { callClockUrl, savedBoardUrl } from '../clock.js';
import {
  readLastBoardUrls,
  readStoredNetworkNames,
  saveLastBoardUrl,
  saveStoredNetworkNames,
} from '../store/localState.js';

const router = Router();

const VALID_STATES = new Set(['disconnected', 'connecting', 'connected', 'failed']);
const MAX_NETWORK_NAME = 128;

function getBoard(req) {
  return req.session.board || { state: 'disconnected', updatedAt: null, connectedAt: null };
}

function cleanNetworkName(value) {
  if (typeof value !== 'string') return '';
  const name = value.trim();
  if (!name || name.length > MAX_NETWORK_NAME) return '';
  if ([...name].some((ch) => ch.charCodeAt(0) < 32)) return '';
  return name;
}

function uniqueStrings(values) {
  const seen = new Set();
  const output = [];
  for (const value of values) {
    if (!value || seen.has(value)) continue;
    seen.add(value);
    output.push(value);
  }
  return output;
}

async function savedNetworkNames(req, candidates) {
  const attempts = candidates.map(async (baseUrl) => {
    const data = await callClockUrl(baseUrl, '/api/wifi', { timeoutMs: 3000 });
    if (!Array.isArray(data.networks)) {
      throw new Error('Invalid network list');
    }
    return data.networks
      .map((network) => cleanNetworkName(network && network.ssid))
      .filter(Boolean);
  });
  try {
    return await Promise.any(attempts);
  } catch {
    /* No known board address answered; caller falls back to cached names. */
    return null;
  }
}

/** Board hotspot details, saved network names, and persisted connection state. */
router.get('/', async (req, res) => {
  const board = getBoard(req);
  const hotspot = config.board.ssid;
  const persistedUrls = readLastBoardUrls();
  const hotspotUrl =
    typeof config.board.url === 'string' ? config.board.url.trim() : '';
  const candidates = uniqueStrings([
    savedBoardUrl(req),
    ...persistedUrls,
    hotspotUrl,
  ]);
  const normalizedHotspot = hotspotUrl.replace(/\/+$/, '');
  const effectiveSavedUrl =
    candidates.find((url) => url.replace(/\/+$/, '') !== normalizedHotspot) ||
    savedBoardUrl(req) ||
    persistedUrls[0] ||
    '';
  const liveNames = await savedNetworkNames(req, candidates);
  let savedNames;
  if (liveNames !== null) {
    savedNames = liveNames;
    saveStoredNetworkNames(liveNames);
  } else {
    savedNames = readStoredNetworkNames();
  }
  const networks = uniqueStrings([hotspot, ...savedNames]);
  const selected =
    typeof board.network === 'string' && networks.includes(board.network)
      ? board.network
      : hotspot;

  res.json({
    ssid: hotspot,
    hotspotSsid: hotspot,
    boardUrl: config.board.url,
    savedBoardUrl: effectiveSavedUrl,
    passwordRequired: config.board.passwordRequired,
    networks,
    network: selected,
    state: board.state || 'disconnected',
    updatedAt: board.updatedAt || null,
    connectedAt: board.connectedAt || null,
  });
});

/**
 * Persist the connection state for this session.
 *
 * The website stores only the selected network name (never credentials or the
 * full saved-network records). The actual reachability probe happens in the
 * browser, because only the client can be on the chosen network.
 */
router.post('/status', (req, res) => {
  const state = typeof req.body?.state === 'string' ? req.body.state : '';
  if (!VALID_STATES.has(state)) {
    return res.status(400).json({ error: 'Invalid connection state.' });
  }

  const now = new Date().toISOString();
  const previous = getBoard(req);
  let network = typeof previous.network === 'string' ? previous.network : config.board.ssid;
  if (req.body?.network !== undefined) {
    const cleaned = cleanNetworkName(req.body.network);
    if (!cleaned) {
      return res.status(400).json({ error: 'Invalid network name.' });
    }
    network = cleaned;
  }

  req.session.board = {
    state,
    network,
    updatedAt: now,
    connectedAt: state === 'connected' ? now : previous.connectedAt || null,
  };

  if (state === 'connected') {
    const hotspotUrl = config.board.url.replace(/\/+$/, '');
    const remembered = readLastBoardUrls().filter(
      (url) => url.replace(/\/+$/, '') !== hotspotUrl,
    );
    if (network === config.board.ssid) {
      req.session.url = config.board.url;
      saveLastBoardUrl(config.board.url);
    } else {
      const lanUrl =
        savedBoardUrl(req).replace(/\/+$/, '') !== hotspotUrl && savedBoardUrl(req)
          ? savedBoardUrl(req)
          : remembered[0] || '';
      if (lanUrl) {
        req.session.url = lanUrl;
        saveLastBoardUrl(lanUrl);
      }
    }
  }

  req.session.save((err) => {
    if (err) return res.status(500).json({ error: 'Could not save connection state.' });
    return res.json({ ok: true, state, network, updatedAt: now });
  });
});

export default router;
