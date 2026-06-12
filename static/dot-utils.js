export function getDotColor(status, latency) {
  if (status !== "online") return "bg-red-500";
  if (latency < 20) return "bg-green-500";
  if (latency < 50) return "bg-yellow-200";
  if (latency < 100) return "bg-yellow-400";
  if (latency < 200) return "bg-orange-400";
  return "bg-red-500";
}
