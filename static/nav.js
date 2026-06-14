/**
 * Shared nav auth widget and fetch helper for all CCD pages.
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
