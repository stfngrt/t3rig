// Moving cards and choosing their workflow. The board's HTML gets replaced, so every listener is on
// the document. `post` comes from app.js.
{
  const board = document.querySelector('[sse-swap="board"]');
  const messages = document.querySelector(".messages");
  const inUse = (message) => message.matches(":hover, :focus-within");
  const tell = (title, line = "", href = "", id = "") => {
    const message = document.createElement("div");
    message.className = "message";
    message.innerHTML = '<div><b></b><span></span></div><button type="button" aria-label="Close this message"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button>';
    message.querySelector("b").textContent = title;
    message.querySelector("span").textContent = line;
    const close = message.querySelector("button");
    close.onclick = () => message.remove();
    if (href) {
      const open = document.createElement("a");
      open.href = href;
      if (id) open.dataset.open = id;
      open.textContent = "Open";
      close.before(open);
    }
    messages.append(message);
    let timer;
    const end = () => {
      if (inUse(message)) timer = setTimeout(end, 2000);
      else message.remove();
    };
    message.stay = () => {
      clearTimeout(timer);
      timer = setTimeout(end, 10000);
    };
    message.stay();
    return message;
  };
  // What cards.js and write.js have to say. On other pages they show it themselves.
  document.addEventListener("tell", (event) => {
    event.preventDefault();
    tell(...event.detail);
  });
  let status;
  const say = (text) => {
    status?.remove();
    if (text) {
      status = tell(text);
      status.classList.add("board-status");
    }
  };

  // A message about one need has its key in `needs`, and the one for many has all of theirs.
  let noted;
  let group;
  const singles = () => [...messages.children].filter((x) => x.needs && x !== group);
  const regroup = (needs) => {
    group.needs = needs;
    const count = needs.length;
    const title = `${count} ${singles().length ? "more " : ""}${count === 1 ? "needs" : "need"} you`;
    if (count) group.querySelector("b").textContent = title;
    else group.remove();
  };
  document.addEventListener("card:opened", ({ detail: id }) => {
    for (const item of singles()) if (item.needs[0] === id) item.remove();
    if (group?.isConnected) regroup(group.needs.filter((x) => x !== id));
  });
  const notice = () => {
    const list = document.querySelector("[data-notices]");
    if (!list) return; // No successful poll yet.
    const all = [...list.children];
    const key = (item) => item.dataset.ask ?? item.dataset.open;
    const fresh = all.filter((x) => noted && !noted.has(key(x)) && x.dataset.open !== panelView.opened());
    noted = new Set(all.map(key));
    if (!group?.isConnected) group = null;
    if (group) regroup(group.needs.filter((x) => noted.has(x)));
    if (!fresh.length) return;
    if (group?.isConnected || singles().length + fresh.length > 3) {
      // One that's pointed at or focused stays, so that its link doesn't go away under the operator.
      const joining = singles().filter((item) => !inUse(item));
      for (const item of joining) item.remove();
      if (!group?.isConnected) group = tell("", "", "/needs");
      regroup([...new Set([...(group.needs ?? []), ...joining.flatMap((x) => x.needs), ...fresh.map(key)])]);
      group.stay();
    } else for (const item of fresh) {
      const id = item.dataset.open;
      const href = id ? `/cards/${encodeURIComponent(id)}` : "/needs";
      tell(item.dataset.need, item.textContent, href, id).needs = [key(item)];
    }
  };

  // Several clicks edit one value. Keep the value we saw at the first click for the settings check.
  const stepper = document.querySelector(".stepper");
  const output = stepper.querySelector("output");
  const summary = document.querySelector('[sse-swap="summary"]');
  const parallel = () => Number(summary.querySelector("[data-parallel]").dataset.parallel);
  let saved = Number(output.value);
  let timer;
  let saving = false;
  const display = (number) => {
    output.value = number;
    stepper.querySelector('[data-step="-1"]').disabled = saving || number <= 1;
    stepper.querySelector('[data-step="1"]').disabled = saving;
  };
  const save = async () => {
    timer = null;
    const value = Number(output.value);
    if (value === saved) return update();
    const before = parallel();
    saving = true;
    display(value);
    const response = await post("/api/settings", {
      changes: { max_parallel: value }, seen: { max_parallel: saved },
    }).catch(() => null);
    if (response?.ok) saved = value;
    else say(`At once wasn’t saved: ${await refusal(response)}`);
    saving = false;
    if (!response?.ok || before !== parallel()) saved = parallel();
    display(saved);
  };
  stepper.addEventListener("click", (event) => {
    const step = event.target.dataset.step;
    if (!step || saving) return;
    display(Math.max(1, Number(output.value) + Number(step)));
    clearTimeout(timer);
    timer = setTimeout(save, 350);
  });
  const update = () => {
    if (!timer && !saving) {
      saved = parallel();
      display(saved);
    }
    notice();
  };
  new MutationObserver(update).observe(summary, { childList: true });
  update();

  let dragged = null; // The card being dragged,
  let dropped = null; // and the column it was dropped on.
  let pending = 0; // Requests that will change the board when they end.
  let held = false; // The board shown is out of date: an update came at a bad moment.
  let typed = null; // The select being changed with the keyboard.
  let refocus = null; // The card that gets the focus back, by id.

  const cardOf = (element) => element.closest(".panel") ? panelView.current() : element.closest(".card");
  const boardSelect = (event) => event.target.closest?.(".controls select");
  const busy = () => dragged || pending || document.activeElement?.matches(".controls select");

  const reset = (select) => {
    for (const option of select.options) option.selected = option.defaultSelected;
  };

  // Replace the board, keeping its scroll positions, open menus and focus.
  const show = (html) => {
    const cards = () => [...board.querySelectorAll(".card")];
    const lists = () => [...board.querySelectorAll(".cards")];
    const across = board.scrollLeft;
    const scrolled = lists().map((list) => list.scrollTop);
    const open = cards().filter((card) => card.querySelector('.dots[aria-expanded="true"]')).map((card) => card.dataset.id);
    const focused = refocus ?? (board.contains(document.activeElement) && cardOf(document.activeElement)?.dataset.id);
    refocus = null;
    board.innerHTML = html;
    panelView.refresh();
    board.scrollLeft = across;
    lists().forEach((list, index) => { list.scrollTop = scrolled[index]; });
    for (const card of cards()) {
      if (open.includes(card.dataset.id)) card.querySelector(".dots")?.click();
      // The title, not the select: a focused select would hold up the next update.
      if (card.dataset.id === focused && !document.activeElement.closest(".panel")) card.querySelector("h3 a").focus({ preventScroll: true });
    }
  };

  // Fetch the board if it's out of date and can be replaced now.
  const settle = async () => {
    if (!held || busy()) return;
    held = false;
    pending++;
    let html = null;
    try {
      const response = await fetch("/fragments/board");
      if (response.ok) html = await response.text();
    } catch { /* The event stream sends the board when it's back. */ }
    pending--;
    if (html === null) held = true;
    else if (held || busy()) {
      held = true;
      settle();
    } else show(html);
  };

  document.addEventListener("htmx:sseBeforeMessage", (event) => {
    if (event.target !== board) return;
    event.preventDefault();
    if (busy()) held = true;
    else {
      held = false;
      show(event.detail.data);
    }
  });

  const count = (list) => {
    list.closest(".column").querySelector(".count").textContent = list.querySelectorAll(".card").length;
  };

  // Show the card in its new column. Returns what puts it back.
  const place = (card, to) => {
    const [before, next] = [card.parentElement, card.nextElementSibling];
    const column = [...board.querySelectorAll(".column")].find((x) => x.dataset.state === to);
    const after = column.querySelector(".cards");
    after.prepend(card);
    after.scrollTop = 0;
    [before, after].forEach(count);
    return () => {
      before.insertBefore(card, next?.parentElement === before ? next : null);
      [before, after].forEach(count);
    };
  };

  const change = async (card, action, body, to) => {
    const controls = [...card.querySelectorAll("select, button")];
    if (card === panelView.current()) {
      controls.push(...document.querySelectorAll(".panel-top select, .panel-top [data-ready]"));
    }
    const lock = (locked) => {
      card.setAttribute("aria-busy", locked);
      card.draggable = !locked;
      for (const control of controls) control.disabled = locked;
    };
    if (card.contains(document.activeElement)) document.activeElement.blur();
    pending++;
    say("");
    lock(true);
    const undo = to === undefined ? () => {} : place(card, to);
    let html = null;
    let problem = "";
    let link = "";
    try {
      const response = await post(`/api/cards/${encodeURIComponent(card.dataset.id)}/${action}`, body);
      if (response.ok) html = await response.text();
      else {
        const { detail } = await response.json().catch(() => ({}));
        problem = detail?.text ?? (typeof detail === "string" ? detail : `t3rig answered ${response.status}`);
        link = detail?.to;
      }
    } catch {
      problem = "Can't reach t3rig, so nothing may have changed";
    }
    pending--;
    // The panel has its own stream. Its controls may still be the originals.
    for (const control of controls) if (control.closest(".panel")) control.disabled = false;
    if (problem) {
      undo();
      lock(false);
      controls.filter((x) => x.matches("select")).forEach(reset);
      say(problem);
      if (link) {
        const to = document.createElement("a");
        to.href = link;
        to.textContent = "Answer them on its page";
        status.querySelector("div").append(". ", to);
      }
    } else if (!held && !busy()) {
      show(html);
      return;
    }
    held = true; // An update that came meanwhile can be newer than this answer.
    settle();
  };

  const move = (card, to, approve = false) => {
    const from = card.closest(".column").dataset.state;
    const question = `t3rig is working on ${card.dataset.ref}. Moving it stops its agent. Move it?`;
    if (from === to || (card.hasAttribute("data-working") && !confirm(question))) return false;
    change(card, "move", { from, to, approve }, to);
    return true;
  };

  const choose = (select) => {
    const card = cardOf(select);
    if (!card || card.ariaBusy === "true") return;
    typed = null;
    if (select.closest(".panel")) select.closest(".panel-top").querySelector(".dots").focus();
    else refocus = card.dataset.id;
    if (select.name === "workflow") change(card, "workflow", { choice: select.value });
    else if (!move(card, select.value)) {
      refocus = null;
      reset(select);
      say("");
    }
  };

  // With the keyboard, some browsers change a closed select at every arrow key. Moving to Ready
  // approves work, so what was chosen that way counts only after Enter.
  document.addEventListener("keydown", (event) => {
    const select = boardSelect(event);
    if (!select) return;
    if (event.key === "Enter" && typed === select && !select.selectedOptions[0]?.defaultSelected) {
      event.preventDefault();
      choose(select);
    } else if (event.key === "Enter" || event.key === " ") typed = null;
    else if (event.key === "Escape") {
      reset(select);
      say("");
    } else typed = select;
  });

  document.addEventListener("pointerdown", (event) => {
    if (boardSelect(event)) typed = null;
  });

  document.addEventListener("change", (event) => {
    const select = boardSelect(event);
    if (!select) return;
    if (typed !== select) choose(select);
    else say(`${cardOf(select).dataset.ref}: press Enter to choose ${select.selectedOptions[0].text}`);
  });

  document.addEventListener("focusout", (event) => {
    const select = boardSelect(event);
    if (!select) return;
    if (typed === select) {
      typed = null;
      reset(select);
      say("");
    }
    setTimeout(settle); // Once the focus has moved on.
  });

  document.addEventListener("click", (event) => {
    const dots = event.target.closest(".dots");
    if (dots) {
      const controls = dots.closest(".card, .panel-top").querySelector(".controls");
      controls.hidden = !controls.hidden;
      dots.setAttribute("aria-expanded", !controls.hidden);
    }
    const button = event.target.closest("[data-approve], [data-ready]");
    if (!button) return;
    const card = cardOf(button);
    if (!card || card.ariaBusy === "true") return;
    const approve = button.matches("[data-approve]");
    if (approve && card === panelView.current() && panelView.unsent()) {
      tell("Not approved", "Approving doesn’t send your text.");
      return;
    }
    if (!button.closest(".panel")) refocus = card.dataset.id;
    move(card, "ready", approve);
  });

  const target = (event) => {
    const column = event.target.closest?.(".column[data-drop]");
    return dragged && column && !column.contains(dragged) ? column : null;
  };

  const mark = (column) => {
    for (const other of board.querySelectorAll(".over")) if (other !== column) other.classList.remove("over");
    column?.classList.add("over");
  };

  // Scroll sideways while a card is held near the board's edge, faster the nearer it is.
  let speed = 0;
  const scroll = () => {
    if (!dragged) return;
    board.scrollLeft += speed;
    requestAnimationFrame(scroll);
  };
  const steer = (x) => {
    const { left, right } = board.getBoundingClientRect();
    const edge = document.querySelector(".panel:not([hidden])")?.getBoundingClientRect().left ?? right;
    const near = (distance) => Math.min(1, Math.max(0, 1 - distance / 70));
    speed = Math.round(16 * (near(edge - x) - near(x - left)));
  };

  document.addEventListener("dragstart", (event) => {
    const card = event.target.closest?.('.card[draggable="true"]');
    if (!card) return;
    dragged = card;
    dropped = null;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", card.dataset.ref);
    // The browser takes its picture of the lifted card right after this event.
    card.classList.add("lifted");
    board.classList.add("dragging");
    speed = 0;
    requestAnimationFrame(() => {
      card.classList.remove("lifted");
      if (dragged === card) card.classList.add("dragged");
      scroll();
    });
  });

  document.addEventListener("dragover", (event) => {
    if (!dragged) return;
    steer(event.clientX);
    const column = target(event);
    mark(column);
    if (!column) return;
    event.preventDefault(); // Allows the drop.
    event.dataTransfer.dropEffect = "move";
  });

  document.addEventListener("drop", (event) => {
    dropped = target(event);
    if (dropped) event.preventDefault();
  });

  // Not in "drop", where a confirm would hold up the browser's drag.
  document.addEventListener("dragend", () => {
    if (!dragged) return;
    const [card, column] = [dragged, dropped];
    dragged = dropped = null;
    mark(null);
    card.classList.remove("dragged");
    board.classList.remove("dragging");
    if (column) move(card, column.dataset.state);
    settle();
  });
}
