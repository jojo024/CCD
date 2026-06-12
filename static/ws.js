export function connectStatusWS(callback) {
  const ws = new WebSocket(`ws://${location.host}/ws/status`);
  ws.onmessage = e => {
    const msg = JSON.parse(e.data);
    if (msg.type === "status") callback(msg.data);
    if (msg.type === "ping") ws.send(JSON.stringify({ type: "pong" }));
  };
  ws.onclose = () => setTimeout(() => connectStatusWS(callback), 2000);
}
