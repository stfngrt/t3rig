// The board keeps its stream. Only the open card gets a second subscription, using cards.js
// for the same draft, focus and question handling as on its own page.
const panelView = (() => {
  const panel = document.querySelector(".panel");
  const board = document.querySelector(".board");
  const region = panel.querySelector("[data-units]");
  const phone = matchMedia("(max-width: 900px)");
  const NEW = "?new"; // In place of a card's id, while a new one is written. No id has a question mark.
  let opened = null;
  let source;
  let selected;
  let needs; // The tab with what the operator has to do, "" for none.
  let due; // That tab, as long as it isn't shown yet.
  const current = () => board.querySelector(".card.open");

  const reach = () => {
    const across = board.scrollLeft;
    board.classList.remove("beside");
    if (opened && !phone.matches) {
      board.style.setProperty("--reach", `${board.scrollWidth + panel.offsetWidth}px`);
      board.classList.add("beside");
      board.scrollLeft = across;
    }
    for (const part of document.querySelectorAll(".rail, main > :not(.panel, .messages)")) {
      part.inert = !!opened && phone.matches;
    }
  };
  // Scroll the board until the panel no longer covers this.
  const uncover = (element) => {
    if (!opened || phone.matches) return;
    const covered = element.getBoundingClientRect().right - panel.getBoundingClientRect().left;
    if (covered > 0) board.scrollLeft += covered + 12;
  };
  // Not for a click: what's clicked would move away under the pointer.
  board.addEventListener("focusin", ({ target }) => {
    if (target.matches(":focus-visible")) uncover(target.closest(".card") ?? target);
  });
  const refresh = (reveal = false) => {
    for (const card of board.querySelectorAll(".card")) card.classList.toggle("open", card.dataset.id === opened);
    reach();
    if (reveal && current()) uncover(current());
  };
  window.addEventListener("resize", reach);

  const select = (name) => {
    selected = name;
    for (const tab of panel.querySelectorAll("[data-tab]")) {
      const active = name === tab.dataset.tab;
      tab.setAttribute("aria-selected", active);
      tab.tabIndex = active ? 0 : -1;
      document.getElementById(tab.getAttribute("aria-controls")).hidden = !active;
    }
    const comments = region.querySelector("[data-comments]");
    if (comments && name === "comments") htmx.process(comments);
  };
  const positions = new Map();
  let focused;
  let within;
  region.addEventListener("cards:before", ({ detail: next }) => {
    const header = region.querySelector(".panel-top");
    within = region.contains(document.activeElement);
    focused = header?.contains(document.activeElement) ? document.activeElement : null;
    for (const tab of region.querySelectorAll(".tab:not([hidden])")) positions.set(tab.id, tab.scrollTop);
    const comments = region.querySelector("[data-comments]");
    if (comments) next.querySelector("[data-comments]")?.replaceWith(comments);
    if (region.querySelector('.dots[aria-expanded="true"]') && next.querySelector(".dots")) {
      next.querySelector(".dots").setAttribute("aria-expanded", true);
      next.querySelector(".controls").hidden = false;
    }
  });
  region.addEventListener("cards:shown", () => {
    panel.dataset.state = region.querySelector("[data-unit]").dataset.state;
    const tabs = panel.querySelector(".tabs");
    const before = needs;
    needs = tabs?.dataset.needs;
    if (before !== undefined && before !== needs) due = needs;
    select(tabs ? selected ?? tabs.dataset.first : null);
    // The card needs something new, so that's shown, but not while something is written in another tab.
    if (due && (due === selected || !unsent(region.querySelector(".tab:not([hidden])")))) {
      if (due !== selected && within && (!focused || focused.matches("[data-tab]"))) {
        focused = tabs.querySelector(`[data-tab="${due}"]`);
      }
      select(due);
      due = null;
    }
    if (focused) {
      const match = focused.id ? document.getElementById(focused.id)
        : [...region.querySelectorAll(".panel-top a, .panel-top button")].find((x) =>
            x.className === focused.className && x.textContent === focused.textContent);
      (match ?? panel).focus({ preventScroll: true });
    }
    for (const tab of region.querySelectorAll(".tab")) tab.scrollTop = positions.get(tab.id) ?? 0;
  });
  const follow = (id) => {
    const last = current();
    source?.close();
    region.dispatchEvent(new Event("cards:clear"));
    region.replaceChildren();
    positions.clear();
    selected = needs = due = undefined;
    panel.querySelector("[data-sent]").textContent = "";
    opened = id;
    document.dispatchEvent(new CustomEvent("card:opened", { detail: id }));
    panel.hidden = !id;
    refresh(true);
    if (!id) {
      (last?.querySelector("h3 a") ?? document.querySelector("[data-new]")).focus({ preventScroll: true });
      return;
    }
    if (id === NEW) {
      panel.dataset.state = "";
      region.append(document.querySelector("#new-card").content.cloneNode(true));
      region.querySelector("[name=title]").focus({ preventScroll: true });
      return;
    }
    panel.focus({ preventScroll: true });
    region.innerHTML = '<header class="panel-top"><button class="close" type="button">Close</button><p>Loading…</p></header>';
    source = new EventSource("/api/stream?" + new URLSearchParams({ card: id, panel: "true" }));
    source.addEventListener("panel", (event) => {
      if (event.target === source) region.dispatchEvent(new CustomEvent("cards:update", { detail: event.data }));
    });
    source.onerror = () => {
      const loading = region.querySelector(":scope > header p");
      if (loading) loading.textContent = "Can’t load the card. Trying again…";
    };
  };
  const unsent = (part = region) => [...part.querySelectorAll("textarea, .new-card [name=title]")].some((x) => x.value.trim()) ||
    part.querySelector("fieldset:not([data-taken]) input:checked");
  const leave = () => !unsent() || confirm("What you wrote isn’t sent yet. Leave it?");
  const address = (id) => id === NEW ? "/board?new" : id ? "/board?" + new URLSearchParams({ card: id }) : "/board";
  const go = (id, tab) => {
    if (id === opened) {
      if (!tab) return;
      select(tab);
      panel.focus({ preventScroll: true });
      return;
    }
    if (!leave()) return;
    if (opened) history.replaceState({ panel: !!id }, "", address(id));
    else history.pushState({ panel: true }, "", address(id));
    follow(id);
    if (tab) select(tab);
  };
  const requested = () => {
    const asked = new URLSearchParams(location.search);
    return asked.has("new") ? NEW : asked.get("card") || null;
  };
  window.addEventListener("popstate", () => {
    if (requested() === opened) return;
    if (leave()) follow(requested());
    else history.pushState({ panel: true }, "", address(opened));
  });
  window.addEventListener("beforeunload", (event) => {
    if (unsent()) event.preventDefault();
  });
  document.addEventListener("click", (event) => {
    const link = event.target.closest("a[data-open]");
    if (link && !event.ctrlKey && !event.metaKey && !event.altKey && !event.shiftKey) {
      event.preventDefault();
      go(link.dataset.open, link.dataset.show);
    }
    if (event.target.closest(".panel .close")) go(null);
    const tab = event.target.closest("[data-tab]");
    if (tab) {
      due = null;
      select(tab.dataset.tab);
    }
  });
  // In a select, Escape first closes its list, or takes back what the arrow keys chose: see board.js.
  const choosing = (element) => element.matches("select") && ((CSS.supports("selector(:open)") && element.matches(":open")) ||
    (!element.closest(".new-card") && !element.selectedOptions[0]?.defaultSelected));
  document.addEventListener("keydown", (event) => {
    if (!opened) return;
    if (event.key === "Escape" && !choosing(event.target)) go(null);
    if (!event.target.matches("[data-tab]")) return;
    const tabs = [...panel.querySelectorAll("[data-tab]")];
    const index = tabs.indexOf(event.target);
    const to = { ArrowLeft: index - 1, ArrowRight: (index + 1) % tabs.length, Home: 0, End: -1 }[event.key];
    if (to === undefined) return;
    event.preventDefault();
    tabs.at(to).click();
    tabs.at(to).focus();
  });
  const initial = requested();
  if (initial && history.state?.panel) follow(initial);
  else if (initial) {
    history.replaceState(null, "", "/board");
    go(initial);
  }
  return { refresh, current, go, write: () => go(NEW), unsent, opened: () => opened };
})();
