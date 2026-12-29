// Answering a card on its own page and on "Needs you". Both update by themselves, so what's written in
// a box is kept, together with the round it's meant for. `post` comes from app.js.
{
  const region = document.querySelector("[data-units]");
  const sent = document.querySelector("[data-sent]");
  let pending = 0; // Answers on their way.
  let composing = false; // A character is being put together with several keys.
  let held = null; // The newest update that came meanwhile.

  const unitOf = (element) => element.closest("[data-unit]");
  const unitIn = (root, id) => [...root.querySelectorAll("[data-unit]")].find((unit) => unit.dataset.unit === id);
  const inUse = (form) =>
    form.elements.text?.value || form.querySelector("output").textContent || form.contains(document.activeElement);

  // A form whose question is gone from the page. Its text stays, but can't be sent any more.
  const retire = (form) => {
    const output = form.querySelector("output");
    if (!output.textContent) output.textContent = "This card has moved on, so this can't be sent any more. Your text stays here until you leave the page.";
    for (const button of form.querySelectorAll("button")) button.disabled = true;
    if (form.elements.text) form.elements.text.readOnly = true;
  };

  const show = (html) => {
    const next = document.createElement("div");
    next.innerHTML = html;
    const focused = region.contains(document.activeElement) ? document.activeElement : null;
    const selection = focused?.name === "text" ? [focused.selectionStart, focused.selectionEnd, focused.scrollTop] : null;
    const gone = [];
    for (const old of region.querySelectorAll("[data-unit]")) {
      const unit = unitIn(next, old.dataset.unit);
      const open = [...old.querySelectorAll("details")].map((details) => details.open);
      unit?.querySelectorAll("details").forEach((details, index) => { details.open = open[index] ?? false; });
      let keep = false;
      for (const form of old.querySelectorAll("form[data-answer]")) {
        if (!inUse(form)) continue;
        const same = [...(unit?.querySelectorAll("form[data-answer]") ?? [])].find((x) => x.dataset.key === form.dataset.key);
        if (same) same.replaceWith(form);
        else if (form.elements.text?.value || form.querySelector("output").textContent) {
          retire(form);
          if (unit) unit.append(form);
          else keep = true;
        }
      }
      if (keep) gone.push(old);
    }
    if (gone.length) {
      const list = document.createElement("ul");
      list.className = "needs";
      list.append(...gone);
      next.prepend(list);
    }
    region.replaceChildren(...next.childNodes);
    if (focused?.isConnected) {
      focused.focus({ preventScroll: true });
      if (selection) {
        focused.setSelectionRange(selection[0], selection[1]);
        focused.scrollTop = selection[2];
      }
    }
  };

  const settle = () => {
    if (held === null || pending || composing) return;
    const html = held;
    held = null;
    show(html);
  };

  document.addEventListener("htmx:sseBeforeMessage", (event) => {
    if (event.target !== region) return;
    event.preventDefault();
    held = event.detail.data;
    settle();
  });
  // The comments arrive after the page, so a link to the questions in them has to wait.
  document.addEventListener("htmx:afterSettle", () => {
    if (location.hash === "#questions" && !pending) document.querySelector("#questions")?.scrollIntoView();
  }, { once: true });
  document.addEventListener("compositionstart", () => { composing = true; });
  document.addEventListener("compositionend", () => {
    composing = false;
    setTimeout(settle); // Once the box has the character.
  });

  const send = async (form, accept) => {
    const output = form.querySelector("output");
    const box = form.elements.text;
    if (accept && box?.value.trim()) {
      output.textContent = "Accepting doesn't send your text. Send it, or empty the box first.";
      return;
    }
    const buttons = form.querySelectorAll("button");
    const lock = (locked) => {
      for (const button of buttons) button.disabled = locked;
      if (box) box.readOnly = locked;
    };
    pending++;
    lock(true);
    output.textContent = "";
    sent.textContent = "";
    const body = { key: form.dataset.key, text: box?.value ?? "", accept };
    try {
      const response = await post(`/api/cards/${encodeURIComponent(form.dataset.answer)}/answer`, body);
      if (response.ok) {
        sent.textContent = await response.text();
        if (box) box.value = "";
        const comments = document.querySelector("[data-comments]");
        if (comments) htmx.trigger(comments, "reload");
      } else {
        const { detail } = await response.json().catch(() => ({}));
        output.textContent = typeof detail === "string" ? detail : `t3rig answered ${response.status}`;
      }
    } catch {
      output.textContent = "Can't reach t3rig, so it may not have been sent. Try again: it's never posted twice.";
    }
    lock(false);
    pending--;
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
