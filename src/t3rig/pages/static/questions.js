// Agents' questions, one by one: on "Needs you", in the panel and on card pages. What's
// chosen and written stays when the page updates: see `keepRound`, which cards.js calls. `post` and
// `refusal` come from app.js.
const rounds = (() => {
  // Forms on their way. An update waits for those still shown: see `settle` in cards.js.
  const sending = new Set();
  const sent = () => document.querySelector("[data-sent]");
  const say = (form, text) => { form.querySelector(":scope > output").textContent = text; };
  const chosen = (set) => set.querySelector("input:checked");
  const box = (set) => set.querySelector("textarea");
  const inUse = (set) => chosen(set) || box(set).value || set.dataset.changed !== undefined || set.contains(document.activeElement);
  const open = (form) => [...form.querySelectorAll("fieldset:not([data-taken])")];

  // How many answers would be sent, and how many questions stay open then.
  const tally = (form) => {
    const sets = open(form);
    const count = sets.filter(chosen).length;
    const left = sets.length - count;
    form.querySelector("[data-send]").textContent = count === 1 ? "Send 1 answer" : count ? `Send ${count} answers` : sets.length === 1 ? "Send answer" : "Send answers";
    form.querySelector("[data-left]").textContent = count && left ? `${left} ${left === 1 ? "is" : "are"} still open` : "";
    form.querySelector(".send").hidden = !sets.length;
  };

  // Someone else answered it, or it isn't asked any more. What's written stays readable.
  const take = (set, why) => {
    if (set.dataset.taken === undefined) {
      set.dataset.taken = "";
      set.querySelector("output").textContent = `${why} What you chose or wrote stays here until you leave the page.`;
    }
    for (const control of set.querySelectorAll("input, button")) control.disabled = true;
    box(set).readOnly = true;
  };

  // It's asked again: a card can be away for a moment, such as with two column labels.
  const release = (set) => {
    delete set.dataset.taken;
    set.querySelector("output").textContent = "";
    for (const control of set.querySelectorAll("input, button")) control.disabled = false;
    box(set).readOnly = false;
  };

  // The lead changed the question while it was being answered. What was chosen may mean something else
  // now, so nothing is, but what was written stays.
  const carry = (set, next) => {
    box(next).value = box(set).value;
    if (box(set).value) next.dataset.noted = ""; // Keeps the box in sight.
    next.dataset.changed = "";
    next.querySelector("output").textContent = `This question has changed since you saw it, so nothing is chosen any more.${box(set).value ? " What you wrote is still here." : ""}`;
  };
  const looked = (set) => {
    if (set.dataset.changed === undefined) return;
    delete set.dataset.changed;
    set.querySelector("output").textContent = "";
  };

  // Where the focus belongs after an update that replaced its button, for the keyboard.
  const placeOf = (element) => {
    const fold = element.matches("summary") && element.parentElement.dataset.fold;
    if (fold) return `[data-fold="${CSS.escape(fold)}"] > summary`;
    const set = element.closest("fieldset[data-question]");
    if (set) return `fieldset[data-question="${set.dataset.question}"] ${element === box(set) ? "textarea" : "input"}`;
    const form = element.closest("form.round");
    const button = element.matches("[data-send]") ? "[data-send]" : element.matches("[data-recommended]") ? "[data-recommended]" : "";
    return form && button ? `[data-round="${CSS.escape(form.dataset.round)}"] ${button}` : "";
  };

  // Put what's in use of the old part of the page into the new one, before that is shown. `next` is
  // the new part, and the result is what has no place there any more.
  const keepRound = (old, next, everywhere) => {
    const lost = [];
    for (const set of old.querySelectorAll("fieldset[data-question]")) {
      if (!inUse(set)) continue;
      const id = set.dataset.question;
      const same = everywhere.querySelector(`fieldset[data-question="${id}"]`);
      if (same && same.dataset.seen !== set.dataset.seen) {
        carry(set, same);
        continue;
      }
      if (same) {
        if (set.dataset.taken !== undefined) release(set);
        same.replaceWith(set); // Also if it's with someone else now.
        continue;
      }
      if (!chosen(set) && !box(set).value) continue;
      const by = everywhere.querySelector(`[data-given="${id}"]`)?.dataset.by;
      take(set, by ? `Answered meanwhile. ${by}.` : "This was answered meanwhile, or it isn't asked any more.");
      const form = next?.querySelector("form.round");
      if (form) form.querySelector(".send").before(set);
      else {
        const part = document.createElement("div"); // It has no round any more, only its looks.
        part.className = "round";
        part.append(set);
        lost.push(part);
      }
    }
    for (const form of old.querySelectorAll("form.round")) {
      const text = form.querySelector(":scope > output").textContent;
      const same = [...everywhere.querySelectorAll("form.round")].find((x) => x.dataset.round === form.dataset.round);
      if (same && text) say(same, text);
    }
    for (const form of old.querySelectorAll("form[data-object]")) {
      if (!form.elements.text.value && !form.querySelector("output").textContent && !form.contains(document.activeElement)) continue;
      const same = [...everywhere.querySelectorAll("form[data-object]")].find((x) => x.dataset.round === form.dataset.round);
      if (same) same.replaceWith(form);
      else if (form.elements.text.value) lost.push(form);
    }
    return lost;
  };

  const send = async (form) => {
    const picked = open(form).filter(chosen);
    if (!picked.length) return say(form, "Choose an answer first.");
    const empty = picked.find((set) => chosen(set).dataset.else !== undefined && !box(set).value.trim());
    if (empty) {
      say(form, "Write your answer first, or choose another one.");
      return box(empty).focus();
    }
    const answers = picked.map((set) => {
      const input = chosen(set);
      return { id: Number(set.dataset.question), seen: set.dataset.seen, choice: input.dataset.else === undefined ? input.value : null, text: box(set).value };
    });
    const button = form.querySelector("[data-send]");
    say(form, "");
    sent().textContent = "";
    button.disabled = true;
    for (const set of picked) set.toggleAttribute("inert", true); // What's sent is what's shown.
    sending.add(form);
    const response = await post("/api/questions/answers", { answers }).catch(() => null);
    const found = response?.ok ? await response.json().catch(() => null) : null;
    sending.delete(form);
    if (!form.isConnected) return; // The panel has switched to another card.
    for (const set of picked) set.toggleAttribute("inert", false);
    button.disabled = false;
    if (!found) {
      button.focus();
      const why = response && !response.ok ? await refusal(response) : "Can't reach t3rig, so it may not have been sent";
      return say(form, `${why}. Everything is still here. Try again: an answer never counts twice.`);
    }
    for (const set of picked) {
      const refused = found.refused.find((x) => String(x.id) === set.dataset.question);
      if (refused?.taken) take(set, `${refused.text}.`);
      else if (refused) set.querySelector("output").textContent = `${refused.text}.`;
      else set.remove(); // The next update shows it as answered.
    }
    tally(form);
    const count = found.sent.length;
    const left = open(form).length;
    sent().textContent = count ? `Sent ${count === 1 ? "1 answer" : `${count} answers`}. ${left ? `${left} still open here.` : "Nothing is open here any more."}` : "";
    // The one with the focus is gone, so the keyboard goes on at the next one, or at the top.
    const next = open(form)[0]?.querySelector("input");
    if (next) next.focus({ preventScroll: true });
    else {
      sent().tabIndex = -1;
      sent().focus();
    }
  };

  const object = async (form) => {
    const output = form.querySelector("output");
    if (!form.elements.text.value.trim()) {
      output.textContent = "Write something first.";
      return;
    }
    output.textContent = "";
    form.elements.text.readOnly = true;
    form.querySelector("button").disabled = true;
    const path = `/api/questions/${form.dataset.object}/objection`;
    sending.add(form);
    const response = await post(path, { text: form.elements.text.value }).catch(() => null);
    sending.delete(form);
    if (response?.ok) {
      const note = document.createElement("p");
      note.textContent = `${await response.text()}.`;
      note.setAttribute("role", "status");
      form.replaceWith(note);
      return;
    }
    form.elements.text.readOnly = false;
    form.querySelector("button").disabled = false;
    const why = response ? await refusal(response) : "Can't reach t3rig";
    output.textContent = `${why}. Your text is still here. Try again: it's never posted twice.`;
  };

  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("form.round, form[data-object]");
    if (!form) return;
    event.preventDefault();
    await (form.dataset.object ? object(form) : send(form));
    document.dispatchEvent(new Event("rounds:done"));
  });
  document.addEventListener("change", (event) => {
    const form = event.target.closest("form.round");
    if (!form) return;
    say(form, "");
    const set = event.target.closest("fieldset");
    if (set && box(set).value) set.dataset.noted = ""; // It would be sent, so it stays in sight.
    if (set) looked(set);
    tally(form);
  });
  document.addEventListener("click", (event) => {
    const all = event.target.closest("[data-recommended]");
    if (all) {
      for (const set of open(all.form)) set.querySelector("[data-best]").checked = true;
      for (const set of open(all.form)) if (box(set).value) set.dataset.noted = "";
      open(all.form).forEach(looked);
      tally(all.form);
    }
    const note = event.target.closest("[data-note]");
    if (note) {
      const set = note.closest("fieldset");
      set.dataset.noted = "";
      box(set).focus();
    }
  });
  document.querySelectorAll("form.round").forEach(tally);
  return { busy: () => [...sending].some((form) => form.isConnected), keepRound, placeOf, tally };
})();
