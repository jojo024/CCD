/**
 * Dark mode helpers.
 * Import setupDarkMode() and toggleDarkMode() in your page's module script,
 * then expose toggleDarkMode on window so onclick handlers can reach it.
 *
 * Usage in each page:
 *   import { setupDarkMode, toggleDarkMode } from '/static/theme.js';
 *   setupDarkMode();
 *   window.toggleDarkMode = toggleDarkMode;
 */

export function setupDarkMode(iconId = "darkModeIcon") {
  const isDark = localStorage.getItem("darkMode") === "true";
  document.documentElement.classList.toggle("dark", isDark);
  const icon = document.getElementById(iconId);
  if (icon) icon.textContent = isDark ? "🌙" : "☀️";
  document.body.classList.add("ready");
}

export function toggleDarkMode(iconId = "darkModeIcon") {
  const isDark = document.documentElement.classList.toggle("dark");
  localStorage.setItem("darkMode", isDark);
  const icon = document.getElementById(iconId);
  if (icon) icon.textContent = isDark ? "🌙" : "☀️";
}
