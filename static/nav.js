/**
 * Shared nav auth widget for all CCD pages.
 * Include as a plain <script src="/static/nav.js"></script> — no module needed.
 * Expects a <span id="currentUser"></span> in the nav-actions div.
 */

(async function initNav() {
  const el = document.getElementById("currentUser");
  if (!el) return;

  try {
    const res = await fetch("/api/me");
    const data = await res.json();

    if (data.user) {
      el.innerHTML =
        `<span class="nav-user-info">${data.user}</span>` +
        `<button class="nav-btn-sm" onclick="ccdLogout()">Logout</button>`;
    } else {
      const next = encodeURIComponent(location.pathname + location.search);
      el.innerHTML =
        `<a class="nav-btn-sm" href="/login?next=${next}">Login</a>`;
    }
  } catch {
    el.innerHTML = `<a class="nav-btn-sm" href="/login">Login</a>`;
  }
})();

window.ccdLogout = async function () {
  await fetch("/logout");
  localStorage.removeItem("camUser");
  localStorage.removeItem("camPass");
  window.location.href = "/login";
};
