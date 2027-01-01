// The prototype's made-up cards and what happens on a click. In t3rig, the HTML comes from the templates, and moving
// and dragging stay as they are in static/board.js. What's new there is marked with "New:".
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const root = document.documentElement;

const COLUMNS = [["", "Not started"], ["ready", "Ready"], ["running", "In progress"], ["review", "In review"], ["blocked", "Needs answer"], ["approve", "Approve"], ["done", "Done"]];
const TARGETS = ["", "ready", "blocked", "done"];
const QUESTIONS = [
  ["How late can a customer still cancel?", "You plan the next day in the evening.", [
    ["Until the evening before", "someone else can still book a time that gets free", true],
    ["Until 2 hours before", "easier for customers, but the time mostly stays empty"]]],
  ["What happens to the deposit for a rental bike?", "The terms on the website promise it back.", [
    ["Pay it back", "it happens by itself, with the cancellation", true],
    ["Ask us first", "you get a mail and decide each time"]]],
];
const TEXT = `<p>Customers phone us to cancel an appointment, often while we have a bike on the stand. They should be able to do it themselves.</p>
  <p><b>In my words:</b> “I want people to cancel online, so that the phone rings less.”</p>
  <h3>Done when</h3><ul><li>The confirmation mail has a link that cancels the appointment.</li><li>The time is free again for others at once.</li><li>We get a mail that says who cancelled and when.</li></ul>
  <h3>Not included</h3><p>Moving an appointment to another day.</p>`;
// [step, result, round]. `main` is the filled button, `next` a quiet one, and both are the card's next action.
let cards = [
  { id: 16, state: "", title: "Show which bikes can be rented today", tags: [], steps: [["implement", "next"], ["review", "next"]], next: ["Move to Ready", "ready"] },
  { id: 17, state: "", title: "Gift vouchers", tags: ["spec"], steps: [["spec", "next"]], next: ["Move to Ready", "ready"] },
  { id: 13, state: "ready", title: "Speed up the start page", tags: ["careful"], steps: [["implement", "next"], ["review", "next"], ["try-it", "next"]], note: "Starts when #9 or #10 is merged" },
  { id: 14, state: "ready", title: "Sell used bikes", tags: [], steps: [["implement", "next"], ["review", "next"]] },
  { id: 11, state: "running", title: "Let customers send a photo of the damage", tags: [], steps: [["implement", "current"], ["review", "next"]], next: ["Open in T3", "t3"] },
  { id: 15, state: "running", title: "Show repair prices in the booking form", tags: ["careful"], size: [212, 40, 9], steps: [["implement", "current", 2], ["review", "changes"], ["try-it", "next"]], next: ["Open in T3", "t3"] },
  { id: 10, state: "review", title: "Make the price list readable on phones", tags: [], size: [64, 18, 3], steps: [["implement", "done"], ["review", "current"]], next: ["Open in T3", "t3"] },
  { id: 12, state: "blocked", title: "Let customers cancel an appointment", tags: [], steps: [["implement", "current"], ["review", "next"]], note: "Its agent asks you 2 questions", main: ["Answer", "open"], ask: true },
  { id: 18, state: "blocked", title: "Remind customers of the yearly service", tags: ["spec"], steps: [["spec", "done"]], note: "Its spec is ready", main: ["Approve", "ready"], spec: true },
  { id: 9, state: "approve", title: "Send a reminder the day before", tags: [], size: [148, 12, 6], steps: [["implement", "done"], ["review", "done"]], note: "Ready for you", long: "Ready for you. Its checks passed: merge it to approve, or send it back with changes below", main: ["Open merge request", "request"] },
  { id: 8, state: "approve", title: "Show the opening hours for holidays", tags: ["small"], size: [31, 4, 2], steps: [["implement", "done"]], note: "Tests running", long: "Tests running. Wait until they have finished", waits: true, next: ["Open merge request", "request"] },
];
let layout = "row", limit = 4, opened = null, tab = "now", noted = new Set();

const cardOf = (id) => cards.find((x) => x.id === Number(id));
const needs = (x) => x.main && !x.waits;
const nameOf = (state) => COLUMNS.find(([x]) => x === state)[1];
const away = 'href="#away" data-away'; // A link that leaves the pages, such as to T3.

const ICON = { dots: "M5 12h.01M12 12h.01M19 12h.01", close: "M6 6l12 12M18 6L6 18" };
const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON[name]}"/></svg>`;
const size = ([plus, minus, files]) => `<span class="plus">+${plus}</span> <span class="minus">−${minus}</span> · ${files} files`;
const action = (x) => [["main", x.main], ["", x.next]].filter(([, a]) => a).map(([look, [label, does]]) =>
  does === "t3" || does === "request" ? `<a class="${look}" ${away} draggable="false">${label}</a>`
    : `<button type="button" class="${look}" data-do="${does}" aria-label="${label} #${x.id}">${label}</button>`).join("");
const controls = (x) => `<div class="controls" hidden>
    <select name="move" aria-label="Move #${x.id} to"><option selected disabled hidden>Move to</option>${TARGETS.filter((t) => t !== x.state).map((t) => `<option value="${t}">${nameOf(t)}</option>`).join("")}</select>
    ${["", "ready"].includes(x.state) ? `<select name="workflow" aria-label="Workflow of #${x.id}">${["Default", "small", "careful", "spec"].map((w) => `<option${w === x.tags[0] ? " selected" : ""}>${w}</option>`).join("")}</select>` : ""}</div>`;
const dots = (x) => `<button type="button" class="dots" data-more aria-expanded="false" aria-label="Move #${x.id}${["", "ready"].includes(x.state) ? " or choose its workflow" : ""}">${icon("dots")}</button>`;

const round = (x) => x.steps.find(([, result]) => result === "current")?.[2];
const drawCard = (x) => `<article class="card${needs(x) ? " needs-you" : ""}${opened === x.id ? " open" : ""}" data-id="${x.id}" draggable="true">
  <header><h3><a href="#${x.id}" draggable="false"><span class="ref">#${x.id}</span> ${x.title}</a></h3>${dots(x)}</header>
  ${controls(x)}
  ${x.tags.length || x.size || round(x) ? `<ul class="tags">${x.tags.map((t) => `<li>${t}</li>`).join("")}${round(x) ? `<li>round ${round(x)}</li>` : ""}${x.size ? `<li class="size" title="Lines added and removed, and files changed">${size(x.size)}</li>` : ""}</ul>` : ""}
  <ol class="steps">${x.steps.map(([name, result]) => `<li class="${result}" title="${name}: ${result}">${result === "next" ? `<span>${name}</span>` : `<a ${away} draggable="false">${name}</a>`}</li>`).join("")}</ol>
  ${x.note ? `<p class="note">${x.note}</p>` : ""}
  ${action(x) ? `<div class="does">${action(x)}</div>` : ""}
</article>`;
const lane = ([state, name]) => {
  const here = cards.filter((x) => x.state === state);
  return `<section class="column" aria-label="${name}" data-state="${state}"${TARGETS.includes(state) ? " data-drop" : ""}>
    <h2>${name} <span class="count">${here.length}</span></h2><div class="cards">${here.map(drawCard).join("")}</div></section>`;
};

const board = $(".board"), panel = $(".panel");
const draw = () => {
  const across = board.scrollLeft, first = ([state]) => ["blocked", "approve"].includes(state);
  board.innerHTML = layout === "band"
    ? `<div class="band">${COLUMNS.filter(first).map(lane).join("")}</div><div class="lanes">${COLUMNS.filter((c) => !first(c)).map(lane).join("")}</div>`
    : COLUMNS.map(lane).join("");
  reach();
  board.scrollLeft = across;
  $("[data-running]").textContent = cards.filter((x) => ["running", "review"].includes(x.state)).length;
  const count = cards.filter(needs).length;
  $("[data-needs]").textContent = count;
  $(".rail .badge").textContent = count;
};
// New: let the board be scrolled as far as what the open panel covers.
const reach = () => {
  board.classList.remove("beside");
  if (panel.hidden) return;
  board.style.setProperty("--reach", `${board.scrollWidth + panel.offsetWidth}px`);
  board.classList.add("beside");
};

// New: the panel. In t3rig it's the card's own fragment (_card.html), in tabs.
const RESULTS = { done: "done", current: "at work", next: "comes next", changes: "sent the card back" };
const TABS = (x) => [["now", "Now"], ["text", x.spec ? "The spec" : "Description"], ["comments", "Comments"]];
const ask = () => `<form class="round"><button type="button" data-recommended>Take all recommendations</button>${QUESTIONS.map(([title, why, options], n) => `
  <fieldset><legend><span class="fact">${n + 1} of 2</span> <span>${title}</span></legend><div><p class="why">${why}</p></div>
  ${options.map(([text, meaning, best]) => `<label class="option"><input type="radio" name="q${n}"${best ? " data-best" : ""}> <span><b>${text}</b>${best ? " <small>recommended</small>" : ""}<span class="meaning">${meaning}</span></span></label>`).join("")}
  <label class="option"><input type="radio" name="q${n}"> <span><b>Something else</b></span></label></fieldset>`).join("")}
  <p class="send"><button>Send answers</button></p></form>`;
const now = (x) => `
  ${x.note ? `<div class="act"><p class="need">${x.long ?? x.note}</p>${x.ask ? `<p class="fact">It has waited 12 min</p>${ask()}` : ""}${x.spec ? '<p class="fact">Approving moves the card to Ready, and the build starts.</p>' : ""}
    ${x.state === "approve" && !x.waits ? '<form class="answer"><label>What should change<textarea name="text" rows="3"></textarea></label><button>Send back with changes</button></form>' : ""}</div>` : ""}
  <section><h3 class="part">Steps</h3><ol class="way">${x.steps.map(([name, result, round]) => `<li class="${result}">${result === "next" ? name : `<a ${away}>${name}</a>`}${round ? ` (round ${round})` : ""} <span>${x.ask && result === "current" ? "waits for your answer" : RESULTS[result]}</span></li>`).join("")}</ol></section>
  ${x.size ? `<section><h3 class="part">Change</h3><p><span class="size">${size(x.size)}</span></p></section>` : ""}`;
const openPanel = (id, at) => {
  const x = cardOf(id);
  if (!x) return closePanel();
  opened = x.id;
  tab = at ?? (x.spec ? "text" : "now");
  panel.dataset.state = x.state;
  const does = x.main?.[1] === "open" ? "" : action(x);
  const working = x.steps.some(([, result]) => result === "current") && x.next?.[1] !== "t3";
  panel.innerHTML = `<header>
      <div class="where"><b class="pill">${nameOf(x.state)}</b><span>#${x.id}</span><span>${x.tags[0] ?? "change"}</span>
        <a href="#${x.id}" title="The card's own page, for links">Own page</a><button type="button" class="close" aria-label="Close">${icon("close")}</button></div>
      <h2 class="title">${x.title}</h2>
      <div class="actions does">${does}${working ? `<a ${away}>Open in T3</a>` : ""}<a class="plain" ${away}>Tracker</a>${dots(x)}</div>${controls(x)}
      <div class="tabs" role="tablist">${TABS(x).map(([key, label]) => `<button type="button" role="tab" id="tab-${key}" aria-controls="in-${key}" aria-selected="${key === tab}" tabindex="${key === tab ? 0 : -1}" data-tab="${key}">${label}</button>`).join("")}</div>
    </header>
    ${[["now", now(x)], ["text", `<div class="said">${TEXT}</div>`], ["comments", '<ol class="comments"><li><div class="said"><p>Please keep the phone number on the page too, some people like to call.</p></div><p class="fact"><a href="#away" data-away>Open it in the tracker</a></p></li></ol>']]
      .map(([key, html]) => `<div class="tab" role="tabpanel" id="in-${key}" aria-labelledby="tab-${key}" data-units${key === tab ? "" : " hidden"}>${html}</div>`).join("")}`;
  panel.hidden = false;
  draw();
  // Scroll only if the card would be under the panel.
  const card = $(`.card[data-id="${x.id}"]`), box = card.getBoundingClientRect(), edge = panel.getBoundingClientRect().left;
  if (innerWidth > 900 && box.right > edge) board.scrollLeft += box.right - edge + 12;
  panel.focus({ preventScroll: true });
};
const closePanel = () => {
  const id = opened;
  opened = null;
  panel.hidden = true;
  draw();
  $(`.card[data-id="${id}"] h3 a`)?.focus({ preventScroll: true });
};
const go = (hash) => { history.pushState(null, "", hash || location.pathname + location.search); follow(); };
const follow = () => (/^#\d+$/.test(location.hash) ? openPanel(location.hash.slice(1)) : opened && closePanel());
addEventListener("popstate", follow);

// New: a message when something starts to need the operator. It goes by itself, unless it's pointed at.
const tell = (html, seconds = 10) => {
  const message = document.createElement("div");
  message.className = "message";
  message.innerHTML = `${html}<button type="button" aria-label="Close this message">${icon("close")}</button>`;
  $(".messages").append(message);
  const end = () => (message.matches(":hover, :focus-within") ? setTimeout(end, 2000) : message.remove());
  if (seconds) setTimeout(end, seconds * 1000);
};
const notice = () => {
  for (const x of cards.filter((x) => needs(x) && !noted.has(x.id))) tell(`<div><b>${x.note}</b><span>#${x.id} ${x.title}</span></div><a href="#${x.id}">Open</a>`, still ? 0 : 10);
  noted = new Set(cards.filter(needs).map((x) => x.id));
};

const move = (x, to) => {
  Object.assign(x, { state: to, main: null, note: "", ask: false, spec: false, next: to === "" ? ["Move to Ready", "ready"] : null });
  if (to === "ready") x.note = "Starts when #9 or #10 is merged";
  cards = [x, ...cards.filter((y) => y !== x)];
  if (opened === x.id) openPanel(x.id, tab); else draw();
};
const letAsk = () => {
  Object.assign(cardOf(11), { state: "blocked", note: "Its agent asks you 2 questions", main: ["Answer", "open"], next: null, ask: true });
  draw();
  notice();
};

document.addEventListener("click", (event) => {
  const at = (selector) => event.target.closest(selector);
  const id = at(".card")?.dataset.id ?? opened;
  const does = at("[data-do]")?.dataset.do;
  if (does === "open") go(`#${id}`);
  else if (does !== undefined) move(cardOf(id), does);
  else if (at("[data-away]")) { event.preventDefault(); tell("<div><b>Prototype</b><span>This would open T3, the tracker or GitHub.</span></div>", 4); }
  else if (at(".message a")) { event.preventDefault(); go(at("a").getAttribute("href")); at(".message").remove(); }
  else if (at(".message button")) at(".message").remove();
  else if (at(".card h3 a") && !event.ctrlKey && !event.metaKey) { event.preventDefault(); go(at("a").getAttribute("href")); }
  else if (at(".close")) go("");
  else if (at("[data-more]")) {
    const button = at("[data-more]"), menu = $(".controls", button.closest(".card, .panel"));
    menu.hidden = !menu.hidden;
    button.setAttribute("aria-expanded", !menu.hidden);
  } else if (at("[data-tab]")) pick(at("[data-tab]").dataset.tab);
  else if (at("[data-recommended]")) $$("[data-best]", panel).forEach((x) => { x.checked = true; });
  else if (at("[data-step]")) { limit = Math.max(1, limit + Number(at("[data-step]").dataset.step)); $(".stepper output").textContent = limit; $('[data-step="-1"]').disabled = limit === 1; }
  else if (at(".pause")) $("[data-paused]").innerHTML = '<div class="paused"><p><b>Paused</b> just now, from the board page. Nothing new starts until it’s resumed. Still finishing their steps: #11, #15, #10.</p><button type="button" data-resume>Resume</button></div>';
  else if (at("[data-resume]")) $("[data-paused]").innerHTML = "";
  else if (at("[data-ask]")) letAsk();
});
const pick = (key) => {
  tab = key;
  for (const button of $$("[data-tab]", panel)) { const on = button.dataset.tab === key; button.setAttribute("aria-selected", on); button.tabIndex = on ? 0 : -1; }
  for (const part of $$(".tab", panel)) part.hidden = part.id !== `in-${key}`;
};
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && opened && !event.target.closest("textarea, select")) go("");
  const from = event.target.closest?.("[data-tab]"), step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
  if (!from || !step) return;
  const all = $$("[data-tab]", panel), to = all[(all.indexOf(from) + step + all.length) % all.length];
  pick(to.dataset.tab);
  to.focus();
});
document.addEventListener("submit", (event) => { event.preventDefault(); const x = cardOf(opened); move(x, "ready"); go(""); });
document.addEventListener("change", (event) => {
  const { name, value } = event.target, id = event.target.closest(".card")?.dataset.id ?? opened;
  if (name === "move") move(cardOf(id), value);
  else if (name === "workflow") { cardOf(id).tags = value === "Default" ? [] : [value]; draw(); }
  else if (name === "theme") root.dataset.theme = value;
  else if (name === "mode") { if (value) root.dataset.mode = value; else delete root.dataset.mode; }
  else if (name === "layout") { layout = value; draw(); }
});
let dragged = null;
document.addEventListener("dragstart", (event) => { dragged = event.target.closest(".card"); board.classList.add("dragging"); requestAnimationFrame(() => dragged?.classList.add("dragged")); });
document.addEventListener("dragover", (event) => {
  const to = event.target.closest?.(".column[data-drop]");
  $$(".over").forEach((x) => x.classList.toggle("over", x === to));
  if (!to || to.contains(dragged)) return;
  event.preventDefault();
  to.classList.add("over");
});
document.addEventListener("drop", (event) => { event.preventDefault(); move(cardOf(dragged.dataset.id), event.target.closest(".column").dataset.state); });
document.addEventListener("dragend", () => { dragged = null; board.classList.remove("dragging"); draw(); });
addEventListener("resize", reach);

// The rail, as in base.html.
const ICONS = { Paper: "M4 5h13v14H6a2 2 0 0 1-2-2zM17 9h3v8a2 2 0 0 1-2 2M7 9h7M7 12.5h7M7 16h4", Board: "M4 4.5h4.5v15H4zM10 4.5h4.5v9H10zM16 4.5h4v12h-4z", "Needs you": "M12 3.5a6 6 0 0 0-6 6V14l-1.800 3h15.600L18 14V9.500a6 6 0 0 0-6-6zM10 20h4", Decisions: "M12 3.500v17M8 20.500h8M4.500 7h15M4.500 7 2.500 13a2.500 2.500 0 0 0 4 0zM19.500 7l-2 6a2.500 2.500 0 0 0 4 0z", "Merge requests": "M7 4a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM7 16a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM17 16a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM7 8v8M17 16v-6a3.500 3.500 0 0 0-3.500-3.500H11M13 4l-2.500 2.500L13 9", Done: "M12 3.500a8.500 8.500 0 1 0 0 17 8.500 8.500 0 0 0 0-17zM8 12.200l2.800 2.800L16 9.500", Archive: "M4 5h16v4H4zM5.500 9v10h13V9M10 13h4", Settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 5a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM9 15a2 2 0 1 0 0 4 2 2 0 0 0 0-4z" };
$(".rail").innerHTML = Object.entries(ICONS).map(([name, path]) => `<a href="#away" data-away${name === "Board" ? ' aria-current="page"' : ""}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg><span>${name}</span>${name === "Needs you" ? '<b class="badge"></b>' : ""}</a>`).join("");

// Start as the address says, such as board.html?theme=harbour&mode=light&message#12. `message` stays, for a picture.
const asked = new URLSearchParams(location.search), still = asked.has("message");
const THEMES = { onyx: "Onyx, near-black", harbour: "Harbour, navy", pine: "Pine, green", plum: "Plum, purple", graphite: "Graphite, grey", clay: "Clay, brown", rosewood: "Rosewood, wine red" };
$('[name="theme"]').innerHTML = Object.entries(THEMES).map(([key, name]) => `<option value="${key}">${name}</option>`).join("");
root.dataset.theme = $('[name="theme"]').value = asked.get("theme") ?? "onyx";
if (asked.get("mode")) root.dataset.mode = $('[name="mode"]').value = asked.get("mode");
layout = $('[name="layout"]').value = asked.get("layout") ?? "row";
draw();
noted = new Set(cards.filter(needs).map((x) => x.id));
follow();
if (still) letAsk();
