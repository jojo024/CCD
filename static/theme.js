export function setupDarkMode(iconId = "darkModeIcon") {
  const root = document.documentElement;
  const icon = document.getElementById(iconId);
  const isDark = localStorage.getItem("darkMode") === "true";
  root.classList.toggle("dark", isDark);
  if (icon) icon.textContent = isDark ? "🌙" : "☀️";
}
