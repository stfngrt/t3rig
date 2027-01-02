// The prototype's made-up cards and what happens on a click. In t3rig, the HTML comes from the templates, and moving
// and dragging stay as they are in static/board.js. What's new there is marked with "New:". What belongs to the second
// card (writing a card, changes to a spec, the result) is marked with "Second card:".
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const root = document.documentElement;

const COLUMNS = [["", "Not started"], ["ready", "Ready"], ["running", "In progress"], ["review", "In review"], ["blocked", "Needs answer"], ["approve", "Approve"], ["done", "Done"]];
const TARGETS = ["", "ready", "blocked", "done"];
const ASKS = {
  12: [
    ["How late can a customer still cancel?", "You plan the next day in the evening.", [
      ["Until the evening before", "someone else can still book a time that gets free", true],
      ["Until 2 hours before", "easier for customers, but the time mostly stays empty"]]],
    ["What happens to the deposit for a rental bike?", "The terms on the website promise it back.", [
      ["Pay it back", "it happens by itself, with the cancellation", true],
      ["Ask us first", "you get a mail and decide each time"]]]],
  11: [
    ["How many photos can a customer send?", "More photos make the mail to you bigger.", [
      ["Up to 3", "enough to see most damage", true],
      ["Up to 10", "the mail can get too big for some mailboxes"]]],
    ["How long are the photos kept?", "They can show a customer's home.", [
      ["Until the repair is paid", "then they're deleted by themselves", true],
      ["For good", "you can look at them again at the next repair"]]]],
  story: [
    ["Who can see the ratings?", "Your card says “so that I see what people think”.", [
      ["Only us", "nothing changes on the website", true],
      ["Everybody, on the website", "new customers see them, also the bad ones"]]]],
};
const done = (...lines) => `<h3>Done when</h3><ul>${lines.map((x) => `<li>${x}</li>`).join("")}</ul>`;
const TEXTS = {
  12: `<p>Customers phone us to cancel an appointment, often while we have a bike on the stand. They should be able to do it themselves.</p>
    <p><b>In my words:</b> “I want people to cancel online, so that the phone rings less.”</p>
    ${done("The confirmation mail has a link that cancels the appointment.", "The time is free again for others at once.", "We get a mail that says who cancelled and when.")}
    <h3>Not included</h3><p>Moving an appointment to another day.</p>`,
  18: `<h3>Summary</h3><p>Eleven months after a service, a customer gets one mail that suggests the next one, with a link to the booking form. Decided for you: one mail a year at most, and none to customers who sold their bike.</p>
    <h3>Intent</h3><p>“People forget the yearly service, and then the repair is expensive.”</p>
    <h3>What to build</h3><ul><li>Each morning, find the services from eleven months ago and send the mail.</li><li>The mail has a link “No more reminders”, which works without signing in.</li><li>A customer who has booked already gets none.</li></ul>
    ${done("A service from eleven months ago brings one mail, and running it twice sends no second one.", "After “No more reminders”, that address gets none.")}
    <h3>Not included</h3><p>Reminders by text message.</p>`,
  9: `<p>People forget their appointment, and the stand stays empty. Send them a mail the day before.</p>${done("The mail has the day, the time and our address.", "Who booked today for tomorrow gets none.")}`,
};
const text = (x) => x.text ?? TEXTS[x.id] ?? `<p>${x.title}, please.</p>`;
// Second card: what a finished card says of itself. In t3rig, `different`, `findings` and `open` are parts of its
// builder's last report, and `checks` comes from the code host.
const CHECKS = "All 4 passed: lint, test, browser, docs";
const RESULTS_OF = {
  9: { different: "Customers get a mail at 17:00 the day before, with the day, the time and the address. Who books on the same day gets none.", picture: ["Tomorrow at 10:30", "Your repair at the workshop, 4 Mill Lane"], checks: CHECKS, review: "Found nothing to fix", open: "Mails were only sent to a test address." },
  story: { different: "Three days after a repair, the customer gets a mail with five stars. One click rates it, and “Ratings” shows them all, the newest first.", picture: ["How was your repair?", ""], checks: CHECKS, review: "Sent it back once. What was done about it:", findings: "A second click counted as a second rating. Now it changes the first one, and a test checks that.", again: "Not checked again: the builder changed something after review ran.", open: "Not tried in Outlook." },
};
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
let layout = "row", limit = 4, opened = null, tab = "now", noted = new Set(), stage = 0;

const cardOf = (id) => cards.find((x) => x.id === Number(id));
const about = (x) => (x.story ? "story" : x.id);
const NEW = "new"; // `opened`, while a card is being written.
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
const ask = (x) => `<form class="round"><button type="button" data-recommended>Take all recommendations</button>${ASKS[about(x)].map(([title, why, options], n, all) => `
  <fieldset><legend><span class="fact">${n + 1} of ${all.length}</span> <span>${title}</span></legend><div><p class="why">${why}</p></div>
  ${options.map(([text, meaning, best]) => `<label class="option"><input type="radio" name="q${n}"${best ? " data-best" : ""}> <span><b>${text}</b>${best ? " <small>recommended</small>" : ""}<span class="meaning">${meaning}</span></span></label>`).join("")}
  <label class="option"><input type="radio" name="q${n}"> <span><b>Something else</b></span></label></fieldset>`).join("")}
  <p class="send"><button>Send answers</button></p></form>`;
// Second card: the result at a glance. The picture is drawn here, and in t3rig it's one from the report.
const STARS = [0, 1, 2, 3, 4].map((n) => `<path transform="translate(${60 + n * 24} 61) scale(.9)" fill="#d3a048" d="M10 0l3 6.500 7 .9-5.200 4.800 1.400 7L10 15.800 3.800 19.200l1.400-7L0 7.400l7-.9z"/>`).join("");
const picture = ([big, small]) => `<a ${away} class="shot"><svg viewBox="0 0 360 120" role="img" aria-label="The mail: ${big}"><rect width="360" height="120" fill="#e9ebf0"/><rect x="40" y="16" width="280" height="104" rx="6" fill="#fff"/><text x="60" y="52" font-size="17" font-weight="700" fill="#22242c">${big}</text>${small ? `<text x="60" y="76" font-size="13" fill="#5b5f6b">${small}</text>` : STARS}<rect x="60" y="92" width="90" height="16" rx="4" fill="#4f49cb"/></svg></a>`;
const glance = (x) => {
  const r = ["approve", "done"].includes(x.state) && !x.waits && RESULTS_OF[about(x)];
  return r ? `<section class="result"><h3 class="part">What’s different</h3><p>${r.different}</p>${picture(r.picture)}
    <dl><dt>Checks</dt><dd class="good">${r.checks}</dd>
    <dt>Review</dt><dd>${r.review}${r.findings ? `<span>${r.findings}</span>` : ""}${r.again ? `<b>${r.again}</b>` : ""}</dd>
    <dt>Still open</dt><dd>${r.open}</dd>
    ${x.size ? `<dt>Code</dt><dd><span class="size">${size(x.size)}</span> · <a ${away}>See the changes</a></dd>` : ""}</dl></section>` : "";
};
const now = (x) => `
  ${x.note ? `<div class="act"><p class="need">${x.long ?? x.note}</p>${x.ask ? `<p class="fact">It has waited ${x.id === 12 ? "12 min" : "less than a minute"}</p>${ask(x)}` : ""}</div>` : ""}
  ${glance(x)}
  <section><h3 class="part">Steps</h3><ol class="way">${x.steps.map(([name, result, round]) => `<li class="${result}">${result === "next" ? name : `<a ${away}>${name}</a>`}${round ? ` (round ${round})` : ""} <span>${x.ask && result === "current" ? "waits for your answer" : RESULTS[result]}</span></li>`).join("")}</ol></section>
  ${x.size && !glance(x) ? `<section><h3 class="part">Change</h3><p><span class="size">${size(x.size)}</span></p></section>` : ""}`;
// Second card: one box for a spec and for a merge request, below every tab.
const back = (x) => x.spec || (x.state === "approve" && !x.waits) ? `<form class="answer back"><label>What should change<textarea name="text" rows="1"></textarea></label>
  <p><span class="fact">${x.spec ? "It goes back to the spec’s author. Nothing gets built." : "It goes back to its builder."}</span><button>Send back with changes</button></p></form>` : "";

// Second card: writing a card.
const FLOWS = { Default: "implement, then review", small: "implement, without a review", careful: "implement, review, then try-it", spec: "an agent asks you and writes a spec. You approve it before anything is built" };
const unsent = () => [...panel.querySelectorAll("textarea, [name='title']")].some((x) => x.value.trim()) && !panel.hidden;
const leave = () => !unsent() || confirm("What you wrote isn’t sent yet. Leave it?");
const write = () => {
  opened = NEW;
  panel.dataset.state = "";
  panel.innerHTML = `<header><div class="where"><b class="pill">New card</b><span></span><button type="button" class="close" aria-label="Close">${icon("close")}</button></div></header>
    <form class="tab new-card"><label>Title<input name="title" required maxlength="255" autocomplete="off"></label>
      <label>What do you want, and why?<textarea name="body" rows="9"></textarea></label>
      <p class="fact">An agent knows only what’s here and in the project. Say when it’s done, and what isn’t included.</p>
      <label>Workflow<select name="flow">${Object.keys(FLOWS).map((x) => `<option>${x}</option>`).join("")}</select></label><p class="fact" data-flow>${FLOWS.Default}</p>
      <p class="does"><button class="main" value="ready">Create in Ready</button><button value="">Create in Not started</button></p>
      <p class="fact">Ready is your yes: an agent starts as soon as there’s a place.</p></form>`;
  panel.hidden = false;
  draw();
  $("[name='title']", panel).focus({ preventScroll: true });
};
const create = (form, state) => {
  const flow = form.elements.flow.value, id = Math.max(18, ...cards.map((x) => x.id)) + 1;
  const names = flow === "spec" ? ["spec"] : ["implement", ...(flow === "small" ? [] : ["review"]), ...(flow === "careful" ? ["try-it"] : [])];
  const body = document.createElement("p");
  body.textContent = form.elements.body.value;
  const title = document.createElement("i");
  title.textContent = form.elements.title.value;
  const x = { id, state: "", title: title.innerHTML, text: body.innerText.trim() ? body.outerHTML : "<p>It has none.</p>", tags: flow === "Default" ? [] : [flow], steps: names.map((name) => [name, "next"]), next: ["Move to Ready", "ready"] };
  cards.push(x);
  form.reset();
  if (state) move(x, "ready");
  if (stage === 1) { stage = state ? 2 : 1.5; x.story = true; }
  go(`#${id}`);
  label();
};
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
    ${[["now", now(x)], ["text", `<div class="said">${text(x)}</div>`], ["comments", x.id === 12 ? '<ol class="comments"><li><div class="said"><p>Please keep the phone number on the page too, some people like to call.</p></div><p class="fact"><a href="#away" data-away>Open it in the tracker</a></p></li></ol>' : '<p class="fact">None from people with access to the project.</p>']]
      .map(([key, html]) => `<div class="tab" role="tabpanel" id="in-${key}" aria-labelledby="tab-${key}" data-units${key === tab ? "" : " hidden"}>${html}</div>`).join("")}${back(x)}`;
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
const go = (hash) => {
  if (!leave()) return;
  history.pushState(null, "", hash || location.pathname + location.search);
  follow();
};
const follow = () => (location.hash === "#new" ? write() : /^#\d+$/.test(location.hash) ? openPanel(location.hash.slice(1)) : opened && closePanel());
addEventListener("popstate", follow);

// New: a message when something starts to need the operator. It goes by itself, unless it's pointed at. Not
// for the card in the panel, which shows it already.
const tell = (html, seconds = 10) => {
  const message = document.createElement("div");
  message.className = "message";
  message.innerHTML = `${html}<button type="button" aria-label="Close this message">${icon("close")}</button>`;
  $(".messages").append(message);
  const end = () => (message.matches(":hover, :focus-within") ? setTimeout(end, 2000) : message.remove());
  if (seconds) setTimeout(end, seconds * 1000);
};
const notice = () => {
  for (const x of cards.filter((x) => needs(x) && !noted.has(x.id) && x.id !== opened)) tell(`<div><b>${x.note}</b><span>#${x.id} ${x.title}</span></div><a href="#${x.id}">Open</a>`, still ? 0 : 10);
  noted = new Set(cards.filter(needs).map((x) => x.id));
};

const move = (x, to) => {
  Object.assign(x, { state: to, main: null, note: "", long: null, ask: false, spec: false, next: to === "" ? ["Move to Ready", "ready"] : null });
  if (to === "ready") x.note = x.tags[0] === "spec" ? "Starts next" : "Starts when #9 or #10 is merged";
  cards = [x, ...cards.filter((y) => y !== x)];
  if (opened === x.id) openPanel(x.id, tab); else draw();
};
// The way of one card, for the button "Next". Each: who acts, what happens, and how the card then is.
const STORY = [
  ["You", "write a card", () => { go("#new"); const f = $(".new-card"); f.elements.title.value = "Ask for a rating after a repair"; f.elements.body.value = "I'd like to know how happy people are with a repair. Ask them for 1 to 5 stars some days after, so that I see what people think.\n\nDone when: a mail with five stars goes out three days after the repair, and I can see all ratings in one list."; }],
  ["You", "create it in Ready", () => create($(".new-card"), "ready")],
  ["t3rig", "starts its agent", { state: "running", note: "", steps: [["implement", "current"], ["review", "next"]], next: ["Open in T3", "t3"] }],
  ["The agent", "asks you something", { state: "blocked", note: "Its agent asks you 1 question", main: ["Answer", "open"], next: null, ask: true }],
  ["You", "answer", { state: "running", note: "", main: null, next: ["Open in T3", "t3"], ask: false }],
  ["The agent", "is done, and the review starts", { state: "review", size: [121, 9, 5], steps: [["implement", "done"], ["review", "current"]] }],
  ["The review", "finds a mistake, and the builder fixes it", { state: "running", size: [134, 9, 5], steps: [["implement", "done"], ["review", "changes"], ["implement", "current", 2]] }],
  ["t3rig", "asks for your yes", { state: "approve", note: "Ready for you", long: "Ready for you. Its checks passed: merge it to approve, or send it back with changes below", steps: [["implement", "done"], ["review", "changes"], ["implement", "done", 2]], main: ["Open merge request", "request"], next: null }],
  ["You", "merge it on GitHub, and it goes live", { state: "done", note: "", long: null, main: null, next: null }],
];
const label = () => {
  const at = Math.ceil(stage), then = STORY[at];
  $("[data-next]").innerHTML = then ? `Next: <b>${then[0]}</b> ${stage === 1.5 ? "move it to Ready" : then[1]}` : "Play it again";
  $("[data-at]").textContent = stage ? `${Math.floor(stage)} of ${STORY.length}` : "One card from start to finish";
};
const next = () => {
  if (stage >= STORY.length) return location.replace(location.pathname + location.search);
  if (stage === 1 && !$(".new-card")) { stage = 0; }
  const x = cards.find((card) => card.story), then = STORY[Math.floor(stage)][2];
  if (stage === 1.5) { stage = 2; move(x, "ready"); }
  else if (typeof then === "function") { if (stage === 0) { stage = 1; then(); } else then(); }
  else {
    stage++;
    Object.assign(x, then);
    cards = [...cards.filter((y) => y !== x), x];
    for (const box of $$("textarea", panel)) box.value = "";
    if (opened === x.id) openPanel(x.id); else draw();
    notice();
  }
  label();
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
  else if (does !== undefined) {
    const x = cardOf(id);
    if (x.spec && opened === x.id && unsent()) tell("<div><b>Not approved</b><span>Approving doesn’t send your text.</span></div>", 6);
    else { if (x.spec) x.tags = []; if (x.spec) x.steps = [["spec", "done"], ["implement", "next"], ["review", "next"]]; move(x, does); if (x.story && stage === 1.5) { stage = 2; label(); } }
  }
  else if (at("[data-write]")) go("#new");
  else if (at("[data-next]")) next();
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
document.addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.target, x = cardOf(opened);
  if (form.matches(".new-card")) return create(form, event.submitter?.value ?? "");
  if (form.matches(".back") && !form.elements.text.value.trim()) return form.elements.text.focus();
  const spec = x.spec;
  form.reset();
  if (x.story && x.ask) return next();
  move(x, "ready");
  if (spec) { x.tags = ["spec"]; x.steps = [["spec", "next", 2]]; }
  if (form.matches(".back")) x.note = spec ? "Goes back to its author" : "Goes back to its builder";
  if (x.story) { stage = 6; label(); }
  openPanel(x.id);
  tell(`<div><b>Sent</b><span>#${x.id} ${spec ? "is in Ready, for the spec’s author" : "goes on"}</span></div>`, 6);
});
document.addEventListener("change", (event) => {
  const { name, value } = event.target, id = event.target.closest(".card")?.dataset.id ?? opened;
  if (name === "move") move(cardOf(id), value);
  else if (name === "flow") $("[data-flow]").textContent = FLOWS[value];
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

// Start as the address says, such as board.html?theme=harbour&mode=light&message#12. `message` stays, for a picture,
// and `step=8` plays the card that far.
const asked = new URLSearchParams(location.search), still = asked.has("message");
const THEMES = { onyx: "Onyx, near-black", harbour: "Harbour, navy", pine: "Pine, green", plum: "Plum, purple", graphite: "Graphite, grey", clay: "Clay, brown", rosewood: "Rosewood, wine red" };
$('[name="theme"]').innerHTML = Object.entries(THEMES).map(([key, name]) => `<option value="${key}">${name}</option>`).join("");
root.dataset.theme = $('[name="theme"]').value = asked.get("theme") ?? "onyx";
if (asked.get("mode")) root.dataset.mode = $('[name="mode"]').value = asked.get("mode");
layout = $('[name="layout"]').value = asked.get("layout") ?? "row";
draw();
noted = new Set(cards.filter(needs).map((x) => x.id));
follow();
label();
for (let n = Number(asked.get("step") ?? 0); n > 0; n--) next();
if (still) letAsk();
