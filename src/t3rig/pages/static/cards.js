// Answering a card on the board, its own page and "Needs you". They update by themselves, so what's written in
// a box is kept, together with the round it's meant for. Questions one by one are in questions.js.
// `post` and `watchFolded` come from app.js.
{
  const region = document.querySelector("[data-units]");
  const sent = document.querySelector("[data-sent]");
  const sending = new Set(); // Forms with an answer on its way.
  let composing = false; // A character is being put together with several keys.
  let held = null; // The newest update that came meanwhile.

  const unitOf = (element) => element.closest("[data-unit]");
  const unitIn = (root, id) => [...root.querySelectorAll("[data-unit]")].find((unit) => unit.dataset.unit === id);
  const inUse = (form) =>
    form.elements.text?.value || form.querySelector("output").textContent || form.contains(document.activeElement);

  const lock = (form, locked) => {
    for (const control of form.elements) if (control.matches("button")) control.disabled = locked;
    if (form.elements.text) form.elements.text.readOnly = locked;
  };

  // A form whose question is gone from the page. Its text stays, but can't be sent any more, unless
  // the same question comes back: a card can be away for a moment, such as with two column labels.
  const GONE = "This card has moved on, so this can't be sent any more. Your text stays here until you leave the page.";
  const retire = (form) => {
    const output = form.querySelector("output");
    if (!output.textContent) output.textContent = GONE;
    lock(form, true);
  };
  const bringBack = (form) => {
    const output = form.querySelector("output");
    if (output.textContent === GONE) output.textContent = "";
    lock(form, false);
  };

  const show = (html) => {
    const next = document.createElement("div");
    next.innerHTML = html;
    const focused = region.contains(document.activeElement) ? document.activeElement : null;
    const selection = focused?.name === "text" ? [focused.selectionStart, focused.selectionEnd, focused.scrollTop] : null;
    region.dispatchEvent(new CustomEvent("cards:before", { detail: next }));
    const gone = [];
    // A long report that was opened stays open, as long as it's the same.
    const long = [...region.querySelectorAll(".long.open")].map((x) => x.querySelector(".said").textContent);
    for (const fold of next.querySelectorAll(".long")) {
      if (!long.includes(fold.querySelector(".said").textContent)) continue;
      fold.classList.add("open");
      fold.querySelector(":scope > button").textContent = "Fold it again";
      fold.querySelector(":scope > button").setAttribute("aria-expanded", true);
    }
    const folds = new Map([...region.querySelectorAll("details[data-fold]")].map((details) => [details.dataset.fold, details.open]));
    for (const details of next.querySelectorAll("details[data-fold]")) details.open = folds.get(details.dataset.fold) ?? details.open;
    for (const old of region.querySelectorAll("[data-unit]")) {
      const unit = unitIn(next, old.dataset.unit);
      const open = [...old.querySelectorAll("details:not([data-fold])")].map((details) => details.open);
      unit?.querySelectorAll("details:not([data-fold])").forEach((details, index) => { details.open = open[index] ?? false; });
      let keep = false;
      for (const form of old.querySelectorAll("form[data-answer]")) {
        if (!inUse(form)) continue;
        const same = [...(unit?.querySelectorAll("form[data-answer]") ?? [])].find((x) => x.dataset.key === form.dataset.key);
        if (same) {
          bringBack(form);
          // Whether it can be approved changes with its labels, and the rest of the form doesn't.
          form.id = same.id;
          const [yes, now] = [form, same].map((x) => x.querySelector("[data-yes]"));
          if (yes && !yes.querySelector("button") !== !now.querySelector("button")) yes.replaceWith(now);
          same.replaceWith(form);
        } else if (form.elements.text?.value || form.querySelector("output").textContent) {
          retire(form);
          if (unit && form.matches(".panel .back")) unit.append(form);
          else if (unit) (unit.querySelector("#in-now") ?? unit).append(form);
          else keep = true;
        }
      }
      const lost = rounds.keepRound(old, unit, next);
      const act = unit?.querySelector(".act"); // On a card's page, a long description follows.
      if (lost.length && act) act.append(...lost);
      else if (lost.length && unit) (unit.querySelector("#in-now") ?? unit).append(...lost);
      else if (lost.length) {
        const [title, rest] = [old.querySelector("h1, h2, h3"), document.createElement("li")];
        rest.dataset.unit = old.dataset.unit;
        rest.append(...(title ? [title] : []), ...lost);
        gone.push(rest);
      }
      if (keep) gone.push(old);
    }
    if (gone.length) {
      const list = document.createElement("ul");
      list.className = "needs";
      list.append(...gone);
      next.prepend(list);
    }
    // Pictures that are loaded stay, or the choices below them would jump at each update.
    const pictures = [...region.querySelectorAll(".said img")];
    for (const picture of next.querySelectorAll(".said img")) {
      const same = pictures.findIndex((x) => x.src === picture.src && x.alt === picture.alt);
      if (same >= 0) picture.replaceWith(...pictures.splice(same, 1));
    }
    next.querySelectorAll("form.round").forEach(rounds.tally);
    const again = focused && rounds.placeOf(focused);
    region.replaceChildren(...next.childNodes);
    watchFolded(region);
    region.dispatchEvent(new Event("cards:shown"));
    if (focused?.isConnected) {
      focused.focus({ preventScroll: true });
      if (selection) {
        focused.setSelectionRange(selection[0], selection[1]);
        focused.scrollTop = selection[2];
      }
    } else if (again) {
      const next = region.querySelector(again);
      next?.focus({ preventScroll: true });
      if (selection && next?.name === "text") next.setSelectionRange(selection[0], selection[1]);
    }
  };

  const settle = () => {
    // A form that's gone was in the panel, which shows another card now.
    const pending = [...sending].some((form) => form.isConnected);
    if (held === null || pending || composing || rounds.busy() || region.querySelector("select:focus")) return;
    const html = held;
    held = null;
    show(html);
  };

  region.addEventListener("cards:clear", () => { held = null; });
  region.addEventListener("cards:update", (event) => {
    held = event.detail;
    settle();
  });
  region.addEventListener("focusout", () => setTimeout(settle));
  document.addEventListener("htmx:sseBeforeMessage", (event) => {
    if (event.target !== region) return;
    event.preventDefault();
    held = event.detail.data;
    settle();
  });
  // The comments arrive after the page, so a link to the questions in them has to wait.
  // Other parts of the page settle too, and after an answer they're loaded again.
  const arrived = (event) => {
    if (!event.target.matches?.("[data-comments]")) return;
    document.removeEventListener("htmx:afterSettle", arrived);
    if (location.hash === "#questions") document.querySelector("#questions")?.scrollIntoView();
  };
  document.addEventListener("htmx:afterSettle", arrived);
  document.addEventListener("rounds:done", settle);
  document.addEventListener("compositionstart", () => { composing = true; });
  document.addEventListener("compositionend", () => {
    composing = false;
    setTimeout(settle); // Once the box has the character.
  });

  // On the board, a message. Says whether there was a place for it.
  const tell = (...detail) => !document.dispatchEvent(new CustomEvent("tell", { detail, cancelable: true }));

  const send = async (form, accept) => {
    const output = form.querySelector("output");
    const box = form.elements.text;
    if (accept && box?.value.trim()) {
      if (!tell("Not approved", "Approving doesn’t send your text.")) output.textContent = "Not approved: approving doesn’t send your text.";
      return;
    }
    if (!accept && form.matches(".back") && !box.value.trim()) {
      box.focus();
      return;
    }
    sending.add(form);
    lock(form, true);
    output.textContent = "";
    sent.textContent = "";
    const body = { key: form.dataset.key, text: box?.value ?? "", accept };
    try {
      const response = await post(`/api/cards/${encodeURIComponent(form.dataset.answer)}/answer`, body);
      if (response.ok) {
        const text = await response.text();
        if (form.isConnected && !(form.matches(".back") && !accept && tell(...text.split(": ")))) sent.textContent = text;
        if (box) box.value = "";
        const comments = document.querySelector("[data-comments]");
        if (comments && form.isConnected) htmx.trigger(comments, "reload");
      } else {
        const { detail } = await response.json().catch(() => ({}));
        output.textContent = typeof detail === "string" ? detail : `t3rig answered ${response.status}`;
      }
    } catch {
      output.textContent = "Can't reach t3rig, so it may not have been sent. Try again: it's never posted twice.";
    }
    lock(form, false);
    sending.delete(form);
    settle();
  };

  document.addEventListener("submit", (event) => {
    const form = event.target.closest("form[data-answer]");
    if (!form) return;
    event.preventDefault();
    send(form, false);
  });
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-accept]");
    if (button) send(button.form, true);
  });
}
