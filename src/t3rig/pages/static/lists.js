// The lists of finished cards, merge requests and decisions. htmx asks for their parts and keeps the address, so
// that Back, reloading and a shared link show the same list. This has what's left.
{
  const find = document.querySelector("[data-find]");
  const list = document.querySelector("[data-list]");
  const titles = () => [...list.querySelectorAll(".title, .decision > details > summary")];

  // After "Show more", the keyboard goes on at the first new row, since the link is gone.
  let before = null;
  document.addEventListener("htmx:beforeRequest", (event) => {
    before = event.target.closest(".more-rows") ? titles().length : null;
  });
  document.addEventListener("htmx:afterSettle", () => {
    if (before === null || titles().length <= before) return; // Another part of the page has updated.
    titles()[before].focus({ preventScroll: true });
    before = null;
  });

  // Something has finished since. The list follows only at its start: further down, and with more
  // loaded, nobody should lose their place. Nor while a decision is open, where something can be written.
  let stale = false;
  const markIn = (html) => html.match(/data-mark="([^"]*)"/)?.[1];
  const open = () => list.querySelector(".decision > [open]");
  const follow = () => {
    if (!stale || open() || scrollY > 200 || new URLSearchParams(location.search).has("shown")) return;
    stale = false;
    htmx.trigger(find, "refresh");
  };
  document.addEventListener("htmx:sseBeforeMessage", (event) => {
    if (!event.target.getAttribute("sse-swap")?.startsWith("filling")) return;
    if (markIn(event.target.innerHTML) !== markIn(event.detail.data)) stale = true;
    follow();
  });
  document.addEventListener("scroll", follow, { passive: true });
  list.addEventListener("toggle", follow, true);
  document.addEventListener("htmx:beforeSwap", (event) => {
    if (event.detail.requestConfig?.triggeringEvent?.type !== "refresh" || !open()) return;
    event.detail.shouldSwap = false; // It was opened while the list was on its way.
    stale = true;
  });

  const failed = document.createElement("p");
  failed.className = "error";
  failed.setAttribute("role", "alert");
  const say = (text) => { failed.textContent = text; list.before(failed); };
  document.addEventListener("htmx:sendError", () => say("Can't reach t3rig, so this list may be out of date."));
  document.addEventListener("htmx:responseError", (event) => say(`t3rig answered ${event.detail.xhr.status}, so this list may be out of date.`));
  document.addEventListener("htmx:afterOnLoad", (event) => { if (event.detail.successful) failed.remove(); });
}
