function _setDotState(state) {
  const dot = document.querySelector('.nav-brand-dot');
  if (!dot) return;
  dot.classList.remove('ws-disconnected', 'ws-connecting');
  if (state === 'disconnected') dot.classList.add('ws-disconnected');
  if (state === 'connecting')   dot.classList.add('ws-connecting');
  // 'connected' leaves no extra class — default accent pulse
}

export function connectStatusWS(callback) {
  _setDotState('connecting');
  const ws = new WebSocket(`ws://${location.host}/ws/status`);

  ws.onopen = () => _setDotState('connected');

  ws.onmessage = e => {
    const msg = JSON.parse(e.data);
    if (msg.type === "status") callback(msg.data);
    if (msg.type === "ping") ws.send(JSON.stringify({ type: "pong" }));
  };

  ws.onclose = () => {
    _setDotState('disconnected');
    setTimeout(() => connectStatusWS(callback), 2000);
  };

  ws.onerror = () => _setDotState('disconnected');
}
