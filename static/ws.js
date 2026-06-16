let _staleTimer = null;

function _setDotState(state) {
  const dot = document.querySelector('.nav-brand-dot');
  if (!dot) return;
  dot.classList.remove('ws-disconnected', 'ws-connecting', 'ws-stale');
  if (state === 'disconnected') dot.classList.add('ws-disconnected');
  if (state === 'connecting')   dot.classList.add('ws-connecting');
  if (state === 'stale')        dot.classList.add('ws-stale');
  // 'connected' leaves no extra class — default accent pulse
}

// Reset the 15s stale timer on each server ping.
// If the server goes silent while the WS stays open (e.g. poll loop hung),
// the dot turns amber after 15s to indicate the data may be stale.
function _resetStaleTimer() {
  clearTimeout(_staleTimer);
  _staleTimer = setTimeout(() => _setDotState('stale'), 15000);
}

// Brief expand-and-glow on each incoming status update — shows data is flowing.
function _flashDot() {
  const dot = document.querySelector('.nav-brand-dot');
  if (!dot) return;
  dot.classList.remove('ws-data-flash');
  void dot.offsetWidth; // force reflow to restart animation
  dot.classList.add('ws-data-flash');
  setTimeout(() => dot.classList.remove('ws-data-flash'), 600);
}

function _connect(callback) {
  const ws = new WebSocket(`ws://${location.host}/ws/status`);

  ws.onopen = () => {
    _setDotState('connected');
    _resetStaleTimer();
  };

  ws.onmessage = e => {
    const msg = JSON.parse(e.data);
    if (msg.type === 'ping') {
      ws.send(JSON.stringify({ type: 'pong' }));
      // Server is alive — recover from stale state if needed
      const dot = document.querySelector('.nav-brand-dot');
      if (dot?.classList.contains('ws-stale')) _setDotState('connected');
      _resetStaleTimer();
    }
    if (msg.type === 'status') {
      _flashDot();
      callback(msg.data);
    }
  };

  ws.onclose = () => {
    clearTimeout(_staleTimer);
    _setDotState('disconnected');
    // Stay red during all reconnect attempts — don't flicker back to amber
    setTimeout(() => _connect(callback), 3000);
  };

  // onerror always fires before onclose — onclose handles state and reconnect
  ws.onerror = () => {};
}

export function connectStatusWS(callback) {
  window._ccdWSStarted = true; // tells nav.js not to start a duplicate heartbeat connection
  _setDotState('connecting');
  _connect(callback);
}
