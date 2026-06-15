/**
 * Shared nav auth widget and fetch helper for all CCD pages.
 * Include as a plain <script src="/static/nav.js"></script> — no module needed.
 * Expects a <span id="currentUser"></span> in the nav-actions div.
 *
 * Roles:
 *   admin — full access; username links to /users (user management page)
 *   user  — dashboard, heatmap, monitoring only; admin nav links are hidden
 */

// Nav links that are only visible to admins.
const _ADMIN_PATHS = new Set([
  '/camera_settings',
  '/edit_csv',
  '/discovery',
  '/routing',
  '/bmd',
]);
const _ADMIN_STATIC_PATHS = new Set([
  '/static/scene_settings.html',
]);

(async function initNav() {
  const el = document.getElementById("currentUser");
  if (!el) return;

  try {
    const res = await fetch("/api/me");
    const data = await res.json();

    if (data.user) {
      if (data.role === 'admin') {
        el.innerHTML =
          `<a class="nav-user-info" href="/users" style="color:inherit;text-decoration:none;" title="User management">${data.user}</a>` +
          `<button class="nav-btn-sm" onclick="ccdLogout()">Logout</button>`;
      } else {
        el.innerHTML =
          `<span class="nav-user-info">${data.user}</span>` +
          `<button class="nav-btn-sm" onclick="ccdLogout()">Logout</button>`;
        _hideAdminNavLinks();
      }
      // Expose role globally so pages can gate their own UI
      window.CCD_ROLE = data.role;
      document.dispatchEvent(new CustomEvent('ccd:role', { detail: data.role }));
    } else {
      const next = encodeURIComponent(location.pathname + location.search);
      el.innerHTML =
        `<a class="nav-btn-sm" href="/login?next=${next}">Login</a>`;
    }
  } catch {
    el.innerHTML = `<a class="nav-btn-sm" href="/login">Login</a>`;
  }
})();


function _hideAdminNavLinks() {
  document.querySelectorAll('.nav-links .nav-link').forEach(link => {
    try {
      const url = new URL(link.href, location.origin);
      if (_ADMIN_PATHS.has(url.pathname) || _ADMIN_STATIC_PATHS.has(url.pathname)) {
        link.style.display = 'none';
      }
    } catch {}
  });
}


window.ccdLogout = async function () {
  await fetch("/logout");
  localStorage.removeItem("camUser");
  localStorage.removeItem("camPass");
  window.location.href = "/login";
};

/**
 * Drop-in replacement for fetch() that redirects to /login on 401.
 * Use this for all data-loading API calls so expired sessions are handled
 * gracefully instead of silently showing blank pages.
 */
window.authedFetch = async function (url, opts) {
  const res = await fetch(url, opts);
  if (res.status === 401) {
    window.location.href = "/login?next=" + encodeURIComponent(location.pathname);
    return new Promise(() => {});  // never resolves — redirect is in progress
  }
  return res;
};
