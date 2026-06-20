/**
 * Shared nav auth widget and fetch helper for all CCD pages.
 * Include as a plain <script src="/static/nav.js"></script> — no module needed.
 * Expects a <span id="currentUser"></span> in the nav-actions div.
 *
 * Roles:
 *   admin        — full access; username links to /users (user management page)
 *   user         — only sees pages listed in allowed_pages from /api/me
 *
 * Nav links are hidden if their page_id is not in the user's allowed_pages list.
 * Each <a> in .nav-links should carry a data-page attribute matching a page_id,
 * or it will always be visible.
 */

// Maps nav link pathnames (and known static paths) to page_id values.
// If a pathname matches a page_id key, the link is hidden when that page
// is not in the user's allowed_pages.
const _PATH_TO_PAGE = {
  '/camera_settings':              'camera_settings',
  '/edit_csv':                     'edit_csv',
  '/scene_settings':               'scene_settings',
  '/discovery':                    'discovery',
  '/routing':                      'routing',
  '/bmd':                          'bmd',
  '/heatmap':                      'heatmap',
  '/snapshots':                    'snapshots',
  '/monitoring':                   'monitoring',
};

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
        _applyPageVisibility(data.allowed_pages || []);
      }
      // Expose role and allowed_pages globally so pages can gate their own UI
      window.CCD_ROLE = data.role;
      window.CCD_PAGES = data.allowed_pages || [];
      document.dispatchEvent(new CustomEvent('ccd:role', { detail: { role: data.role, pages: data.allowed_pages || [] } }));
      _checkUpdateBadge(el.parentElement);
    } else {
      const next = encodeURIComponent(location.pathname + location.search);
      el.innerHTML =
        `<a class="nav-btn-sm" href="/login?next=${next}">Login</a>`;
    }
  } catch {
    el.innerHTML = `<a class="nav-btn-sm" href="/login">Login</a>`;
  }
})();


function _applyPageVisibility(allowedPages) {
  const allowed = new Set(allowedPages);
  document.querySelectorAll('.nav-links .nav-link').forEach(link => {
    try {
      const url = new URL(link.href, location.origin);
      const pageId = _PATH_TO_PAGE[url.pathname];
      if (pageId && !allowed.has(pageId)) {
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

/**
 * Checks /api/version and, when an update is available, injects a small
 * "↑ update" badge into the nav-actions area linking to the settings page.
 */
async function _checkUpdateBadge(navActions) {
  try {
    const res = await fetch('/api/version');
    if (!res.ok) return;
    const d = await res.json();
    if (!d.update_available) return;
    const badge = document.createElement('a');
    badge.href = '/camera_settings#updates';
    badge.title = `CCD ${d.latest_version} available — click to update`;
    badge.style.cssText =
      'font-size:0.7rem;padding:0.15rem 0.45rem;border-radius:0.25rem;' +
      'background:var(--accent);color:#fff;text-decoration:none;' +
      'margin-right:0.4rem;white-space:nowrap;';
    badge.textContent = '↑ update';
    navActions.prepend(badge);
  } catch {}
}


// Auto-start the nav-dot heartbeat on pages that don't import ws.js themselves.
// setTimeout fires after module/deferred scripts run, so _ccdWSStarted is already
// set if the page called connectStatusWS() in its own module script.
setTimeout(function () {
  if (window._ccdWSStarted) return;
  import('/static/ws.js').then(function (m) {
    if (!window._ccdWSStarted) m.connectStatusWS(function () {});
  }).catch(function () {});
}, 0);
