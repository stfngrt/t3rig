// Moving cards and choosing their workflow. The board's HTML gets replaced, so every listener is on
// the document. `post` comes from app.js.
{
  const board = document.querySelector('[sse-swap="board"]');
  const status = document.createElement("div");
  status.className = "board-status";
  status.setAttribute("role", "status");
  document.body.append(status);

  let dragged = null; // The card being dragged,
  let dropped = null; // and the column it was dropped on.
  let pending = 0; // Requests that will change the board when they end.
  let held = false; // The board shown is out of date: an update came at a bad moment.
  let typed = null; // The select being changed with the keyboard.
  let refocus = null; // The card that gets the focus back, by id.

  const say = (text) => { status.textContent = text; };
  const cardOf = (element) => element.closest(".card");
  const boardSelect = (event) => event.target.closest?.(".board select");
  const busy = () => dragged || pending || board.contains(document.activeElement?.closest("select"));

  const reset = (select) => {
    for (const option of select.options) option.selected = option.defaultSelected;
  };

  // Replace the board, keeping its scroll positions, open details and focus.
  const show = (html) => {
    const cards = () => [...board.querySelectorAll(".card")];
    const lists = () => [...board.querySelectorAll(".cards")];
    const across = board.scrollLeft;
    const scrolled = lists().map((list) => list.scrollTop);
    const open = cards().filter((card) => card.querySelector("details[open]")).map((card) => card.dataset.id);
    const focused = refocus ?? (board.contains(document.activeElement) && cardOf(document.activeElement)?.dataset.id);
    refocus = null;
    board.innerHTML = html;
    board.scrollLeft = across;
    lists().forEach((list, index) => { list.scrollTop = scrolled[index]; });
    for (const card of cards()) {
      const details = card.querySelector("details");
      if (details) details.open = open.includes(card.dataset.id);
      // The title, not the select: a focused select would hold up the next update.
      if (card.dataset.id === focused) card.querySelector("h3 a").focus({ preventScroll: true });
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
    const controls = card.querySelectorAll("select, button");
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
    if (problem) {
      undo();
      lock(false);
      card.querySelectorAll("select").forEach(reset);
      say(problem);
      if (link) {
        const to = document.createElement("a");
        to.href = link;
        to.textContent = "Answer them on its page";
        status.append(". ", to);
      }
    } else if (!held && !busy()) {
      show(html);
      return;
    }
    held = true; // An update that came meanwhile can be newer than this answer.
    settle();
  };

  const move = (card, to) => {
    const from = card.closest(".column").dataset.state;
    const question = `t3rig is working on ${card.dataset.ref}. Moving it stops its agent. Move it?`;
    if (from === to || (card.hasAttribute("data-working") && !confirm(question))) return false;
    change(card, "move", { from, to }, to);
    return true;
  };

  const choose = (select) => {
    const card = cardOf(select);
    if (card.ariaBusy === "true") return;
    typed = null;
    refocus = card.dataset.id;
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
    const button = event.target.closest("[data-approve]");
    if (!button) return;
    refocus = cardOf(button).dataset.id;
    move(cardOf(button), "ready");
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
    const near = (distance) => Math.min(1, Math.max(0, 1 - distance / 70));
    speed = Math.round(16 * (near(right - x) - near(x - left)));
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
