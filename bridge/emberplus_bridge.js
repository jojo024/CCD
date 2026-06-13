/**
 * CCD Ember+ Bridge
 *
 * Connects to an Ember+ provider (routing matrix), subscribes to matrix
 * crosspoint changes, and forwards them to Python via stdout as JSON lines.
 * Accepts take commands from Python via stdin as JSON lines.
 *
 * Environment variables:
 *   EMBER_HOST     Provider IP/hostname (required)
 *   EMBER_PORT     TCP port (default 9000)
 *   EMBER_PATH     Dot-path to the matrix node, e.g. "1.2" (optional)
 *                  If omitted, the bridge walks the tree and subscribes to
 *                  the first matrix object it finds.
 *
 * stdout protocol (newline-delimited JSON):
 *   { "type": "connected" }
 *   { "type": "disconnected" }
 *   { "type": "crosspoint", "level": 0, "source": 3, "dest": 1 }
 *   { "type": "error", "message": "..." }
 *
 * stdin protocol (newline-delimited JSON):
 *   { "type": "take", "level": 0, "source": 3, "dest": 1 }
 */

'use strict';

const { EmberClient, EmberLib } = require('node-emberplus');
const readline = require('readline');

const HOST        = process.env.EMBER_HOST || 'localhost';
const PORT        = parseInt(process.env.EMBER_PORT  || '9000', 10);
const MATRIX_PATH = process.env.EMBER_PATH || '';  // e.g. "1.1"

function send(obj) {
  process.stdout.write(JSON.stringify(obj) + '\n');
}

// ── Ember+ client ──────────────────────────────────────────────────────────

let client = null;
let matrixNode = null;

function createClient() {
  client = new EmberClient(HOST, PORT);

  client.on('error', (err) => {
    send({ type: 'error', message: err.message || String(err) });
  });

  client.on('connected', async () => {
    send({ type: 'connected' });
    try {
      await subscribeMatrix();
    } catch (e) {
      send({ type: 'error', message: 'Failed to subscribe: ' + e.message });
    }
  });

  client.on('disconnected', () => {
    matrixNode = null;
    send({ type: 'disconnected' });
    // Reconnect after delay
    setTimeout(() => {
      try { client.connect(); } catch (_) {}
    }, 5000);
  });

  client.connect();
}

/**
 * Walk the provider tree and subscribe to the first matrix found
 * (or the node at MATRIX_PATH if specified).
 */
async function subscribeMatrix() {
  const root = await client.getDirectory(null);

  let target;
  if (MATRIX_PATH) {
    // Navigate to the specified dot-path
    target = root;
    for (const segment of MATRIX_PATH.split('.')) {
      const idx = parseInt(segment, 10);
      const children = target.children || [];
      // Try numeric index first, then match by number property
      target = children[idx - 1] || children.find(c => c.contents && c.contents.number === idx);
      if (!target) {
        send({ type: 'error', message: `Path segment ${segment} not found in tree` });
        return;
      }
    }
  } else {
    // Auto-discover: find the first matrix node
    target = findMatrix(root);
    if (!target) {
      send({ type: 'error', message: 'No matrix node found in Ember+ tree' });
      return;
    }
  }

  matrixNode = target;

  // Subscribe to directory changes on this node
  await client.getDirectory(target, (update) => {
    const contents = update && update.contents;
    if (!contents) return;

    // Matrix connection update
    const conns = contents.connections;
    if (conns) {
      for (const [destStr, conn] of Object.entries(conns)) {
        const dest    = parseInt(destStr, 10);
        const sources = Array.isArray(conn.sources) ? conn.sources : [conn.sources];
        if (sources.length > 0 && sources[0] !== undefined) {
          send({
            type:   'crosspoint',
            level:  0,
            dest,
            source: sources[0],
          });
        }
      }
    }
  });
}

function findMatrix(node) {
  if (!node) return null;
  if (node.contents && node.contents.type === EmberLib.Matrix) return node;
  for (const child of (node.children || [])) {
    const found = findMatrix(child);
    if (found) return found;
  }
  return null;
}

// ── Take commands from Python ──────────────────────────────────────────────

async function handleTake(cmd) {
  if (!matrixNode) {
    send({ type: 'error', message: 'take: no matrix subscribed yet' });
    return;
  }
  try {
    await client.matrixConnect(matrixNode, cmd.dest, [cmd.source]);
  } catch (e) {
    send({ type: 'error', message: 'take failed: ' + e.message });
  }
}

// ── stdin reader ──────────────────────────────────────────────────────────

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on('line', async (line) => {
  if (!line.trim()) return;
  try {
    const msg = JSON.parse(line);
    if (msg.type === 'take') await handleTake(msg);
  } catch (e) {
    send({ type: 'error', message: 'stdin parse error: ' + e.message });
  }
});

// ── Start ─────────────────────────────────────────────────────────────────
createClient();
