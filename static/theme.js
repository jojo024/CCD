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
  const isDark = localStorage.getItem("darkMode") !== "false";
  document.documentElement.classList.toggle("light", !isDark);
  _updateBtn(iconId, isDark);
  document.body.classList.add("ready");
}

export function toggleDarkMode(iconId = "darkModeIcon") {
  const isNowLight = document.documentElement.classList.toggle("light");
  localStorage.setItem("darkMode", isNowLight ? "false" : "true");
  _updateBtn(iconId, !isNowLight);
}

function _updateBtn(id, isDark) {
  const btn = document.getElementById(id);
  if (btn) btn.textContent = isDark ? "Light" : "Dark";
}
