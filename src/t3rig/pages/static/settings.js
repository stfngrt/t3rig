// The Settings page and the ones behind it: saving a form, a workflow's steps, the tags, and what isn't in
// git yet. Only what was edited is sent, with the values in tasks.yaml that the page showed, so an old page
// can't undo a newer tasks.yaml. Nothing that was typed is lost by an error, or by saving another part.
// It's loaded without `defer`, before the page's body, or a quick press would be lost.

// A field that's disabled, such as the review rounds of a workflow without checks, doesn't count.
const fieldsOf = (form) => [...form.querySelectorAll("[name]:enabled")];
const original = (field) =>
  field.matches("select") ? ([...field.options].find((x) => x.defaultSelected) ?? field.options[0])?.value : field.defaultValue;
const same = (field, text) => (field.dataset.type === "json" ? JSON.stringify(JSON.parse(text)) : text); // However it's spaced.
const isEdited = (field) => same(field, field.value) !== same(field, original(field));
const edited = (form) => fieldsOf(form).filter(isEdited);
const valueOf = (field) => {
  if (field.dataset.type === "json" || field.dataset.type === "flag") return JSON.parse(field.value);
  if (field.value.trim() === "") return null;
  return field.dataset.type === "number" ? Number(field.value) : field.value;
};
const seenIn = (element) => (element.dataset.seen === undefined ? undefined : JSON.parse(element.dataset.seen));
const forms = () => [...document.querySelectorAll("[data-settings], [data-new], [data-tag]")];
const say = (form, text, wrong = false) => {
  const output = [...form.querySelectorAll("output")].at(-1);
  output.textContent = text;
  output.classList.toggle("error", wrong);
};

// Leaving with something that isn't saved asks first.
let leaving = false;
window.addEventListener("beforeunload", (event) => {
  if (!leaving && forms().some((form) => edited(form).length)) event.preventDefault();
});
const go = (address) => {
  leaving = true;
  location.assign(address);
};

// What a form shows of its own values: the sentence of a choice, what "More" has that isn't usual, the models
// of a provider, and a workflow's steps.
const redraw = (form) => {
  for (const select of form.querySelectorAll("select")) {
    const says = select.closest(".setting")?.querySelector("[data-says]");
    if (says) says.textContent = select.selectedOptions[0]?.dataset.hint ?? "";
    if ("lists" in select.dataset)
      for (const field of fieldsOf(form)) if (field.list || field.hasAttribute("list")) field.setAttribute("list", field.getAttribute("list").replace(/-.*/, `-${select.value}`));
  }
  for (const summary of form.querySelectorAll("[data-summary]")) {
    const more = [...summary.closest("details").querySelectorAll("option:checked")].map((x) => x.dataset.more).filter(Boolean);
    summary.textContent = more.join(", ") || summary.dataset.nothing || "nothing special";
  }
  if (stepsOf(form)) drawSteps(form);
  if (form.querySelector("[data-color]")) drawColor(form);
};

// The main colour. A hidden field has it, or nothing for the theme's own.
const drawColor = (form) => {
  const [color, whose, picker] = ["color", "whose", "picker"].map((x) => form.querySelector(`[data-${x}]`));
  whose.value = color.value ? "own" : "";
  picker.hidden = !color.value;
  if (color.value) picker.value = color.value;
};
document.addEventListener("input", (event) => {
  if (!event.target.matches("[data-whose], [data-picker]")) return;
  const [color, whose, picker] = ["color", "whose", "picker"].map((x) => event.target.form.querySelector(`[data-${x}]`));
  color.value = whose.value && picker.value;
});

// Error messages, beside the field they're about.
const clearErrors = (form) => {
  form.querySelectorAll(".wrong").forEach((x) => x.remove());
  form.querySelectorAll("[aria-invalid]").forEach((x) => {
    x.removeAttribute("aria-invalid");
    x.removeAttribute("aria-describedby");
  });
};
const showError = (form, { detail, field, now }) => {
  const last = field?.split(".").at(-1);
  const found = field && (fieldsOf(form).find((x) => x.name === field) ?? (form.matches("[data-new]") && fieldsOf(form).find((x) => x.name === last)));
  if (!found) return say(form, `Not saved: ${detail}`, true);
  const place = found.closest(".setting, .look");
  const error = Object.assign(document.createElement("p"), { className: "error wrong", id: "wrong", textContent: detail });
  place.append(error);
  if (now !== undefined) {
    found.dataset.seen = JSON.stringify(now); // It's shown now, so the next save is meant.
    if (typeof now === "string" && now.includes("\n")) {
      const whole = document.createElement("details");
      whole.append(Object.assign(document.createElement("summary"), { textContent: "What tasks.yaml has now" }), Object.assign(document.createElement("pre"), { textContent: now }));
      error.append(whole);
    }
  }
  const more = found.closest("details");
  if (more) more.open = true;
  const target = found.hidden ? place.querySelector("[tabindex='0'], select, button") : found;
  target.setAttribute("aria-invalid", "true");
  target.setAttribute("aria-describedby", "wrong");
  target.focus();
  say(form, "Not saved", true);
};

// Sending. A second click while the first one is under way does nothing.
const send = async (path, body, form) => {
  if (form.dataset.sending) return null;
  form.dataset.sending = "1";
  clearErrors(form);
  say(form, "Saving…");
  const response = await post(path, body).catch(() => null);
  delete form.dataset.sending;
  if (response?.ok) return response.json();
  const answer = (await response?.clone().json().catch(() => null)) ?? {};
  // What comes with it is asked once. If that has changed by the time it's sent again, it asks again.
  if (response?.status === 409 && answer.asks && confirm(`This also changes:\n\n${answer.asks.map((x) => `• ${x}.`).join("\n")}\n\nDo it?`)) return send(path, { ...body, agreed: answer.agreed }, form);
  const detail = await refusal(response);
  showError(form, { ...answer, detail });
  return null;
};

// The look as another copy of this page has it, on <html>: see _look.html.
const showLook = (other) => {
  const root = document.documentElement;
  for (const name of ["data-theme", "data-own", "data-mode", "data-text", "style"])
    if (other.hasAttribute(name)) root.setAttribute(name, other.getAttribute(name));
    else root.removeAttribute(name);
};

// Each part that's shown as it was before, new. One with something that isn't saved stays, or if it's the form
// that was just `saved`, gets back what was typed since.
const refresh = async (saved = null, sent = {}) => {
  const load = async (address) => new DOMParser().parseFromString(await (await fetch(address)).text(), "text/html");
  const parts = [];
  try {
    const now = await load(location.href);
    showLook(now.documentElement);
    parts.push(...now.querySelectorAll("[data-fresh]"));
    for (const other of document.querySelectorAll("[data-source]")) parts.push(...(await load(other.dataset.source)).querySelectorAll("[data-fresh]"));
  } catch {
    return; // It's saved all the same. The next load shows it.
  }
  if (!parts.length) return;
  for (const old of document.querySelectorAll("[data-fresh]")) {
    const typed = old.matches("form") ? edited(old).filter((x) => old !== saved || !(x.name in sent) || x.value !== sent[x.name]) : [];
    if (typed.length && old !== saved) continue;
    const fresh = parts.find((x) => x.dataset.fresh === old.dataset.fresh);
    if (!fresh) {
      old.remove();
      continue;
    }
    const active = old.contains(document.activeElement) ? document.activeElement : null;
    const at = active && [active.name, active.getAttribute("aria-label"), active.selectionStart, active.selectionEnd];
    const open = [...old.querySelectorAll("details")].map((x) => x.open);
    const text = old === saved ? "" : [...old.querySelectorAll("output")].at(-1)?.textContent;
    const next = document.importNode(fresh, true);
    old.replaceWith(next);
    if (next.matches("form")) {
      for (const field of typed) {
        const now = fieldsOf(next).find((x) => x.name === field.name);
        if (!now) continue;
        now.value = field.value;
        if (!(field.name in sent) && field.dataset.seen !== undefined) now.dataset.seen = field.dataset.seen;
      }
      redraw(next);
    }
    next.querySelectorAll("details").forEach((x, i) => (x.open = open[i] ?? x.open));
    if (text && next.matches("form")) say(next, text);
    if (at) {
      const same = [...next.querySelectorAll("input, select, textarea, button, a")].find((x) => (at[0] ? x.name === at[0] : at[1] ? x.getAttribute("aria-label") === at[1] : x.textContent === active.textContent));
      same?.focus({ preventScroll: true });
      if (at[2] != null && same?.matches("input:not([type]), textarea")) same.setSelectionRange(at[2], at[3]);
    }
  }
  window.htmx?.process(document.body);
};

const save = async (form) => {
  const fields = edited(form);
  if (!fields.length) return say(form, "Nothing was changed");
  const questions = fields.map((x) => x.selectedOptions?.[0]?.dataset.ask).filter(Boolean);
  if (questions.length && !confirm(questions.join("\n\n"))) return;
  const sent = Object.fromEntries(fields.map((x) => [x.name, x.value]));
  const changes = Object.fromEntries(fields.map((x) => [x.name, valueOf(x)]));
  const seen = Object.fromEntries(fields.filter((x) => seenIn(x) !== undefined).map((x) => [x.name, seenIn(x)]));
  if (!(await send("/api/settings", { changes, seen, diagram: !!form.querySelector("[data-diagram]") }, form))) return;
  await done(form, sent);
};
const done = async (form, sent) => {
  const key = form.dataset.fresh;
  await refresh(form, sent);
  const now = document.querySelector(`form[data-fresh="${CSS.escape(key)}"]`) ?? form;
  if (now === form) for (const [name, value] of Object.entries(sent)) setOriginal(fieldsOf(form).find((x) => x.name === name), value); // The new page couldn't be read.
  say(now, edited(now).length ? "Saved, but not what you changed since" : "Saved");
};
const setOriginal = (field, value) => {
  if (!field) return;
  if (field.matches("select")) for (const option of field.options) option.defaultSelected = option.value === value;
  else {
    const now = field.value;
    field.defaultValue = value;
    field.value = now;
  }
};

const create = async (form) => {
  const questions = fieldsOf(form).map((x) => x.selectedOptions?.[0]?.dataset.ask).filter(Boolean);
  if (questions.length && !confirm(questions.join("\n\n"))) return;
  const { name, ...fields } = Object.fromEntries(fieldsOf(form).map((x) => [x.name, valueOf(x)]));
  const answer = await send("/api/settings/create", { kind: form.dataset.new, name, fields, like: form.dataset.copy || null }, form);
  if (answer) go(answer.address);
};

const saveTag = async (form) => {
  const sent = Object.fromEntries(fieldsOf(form).map((x) => [x.name, x.value]));
  if (!(await send("/api/settings/tags", { tag: form.dataset.tag, color: sent.color, description: sent.description }, form))) return;
  for (const field of fieldsOf(form)) setOriginal(field, sent[field.name]);
  form.querySelector("h2 i")?.style.setProperty("background", sent.color);
  say(form, edited(form).length ? "Not saved yet" : "Saved");
};

document.addEventListener("submit", (event) => {
  const form = event.target.closest("[data-settings], [data-new], [data-tag]");
  if (!form) return;
  event.preventDefault();
  if (form.matches("[data-settings]")) save(form);
  else if (form.matches("[data-new]")) create(form);
  else saveTag(form);
});

document.addEventListener("input", (event) => {
  const form = event.target.closest("[data-settings], [data-new], [data-tag]");
  if (!form) return;
  redraw(form);
  if (form.dataset.sending) return;
  if (event.target.closest(".setting, .look")?.querySelector(".wrong")) clearErrors(form);
  say(form, edited(form).length ? "Not saved yet" : "");
});

// Buttons that save one thing at once. `ask` is what to confirm first.
const press = (selector, action) =>
  document.addEventListener("click", async (event) => {
    const button = event.target.closest(selector);
    if (!button || (button.dataset.ask && !confirm(button.dataset.ask))) return;
    await action(button, button.closest("form") ?? button.closest("[data-fresh]"));
  });
const one = async (path, body, button, form, name) => {
  if (!(await send(path, body, form))) return;
  const field = form.matches("form") && fieldsOf(form).find((x) => x.name === name);
  if (form.matches("form")) await done(form, field ? { [name]: field.value } : {});
  else await refresh();
};

press("[data-back]", (button, form) => {
  const name = button.dataset.back;
  return one("/api/settings/back", { setting: name, seen: { [name]: seenIn(button) } }, button, form, name);
});
// The file has another value than the one in use: either one can be saved as it is.
press("[data-keep]", (button, form) => {
  const name = button.dataset.keep;
  return one("/api/settings", { changes: { [name]: JSON.parse(button.dataset.value) }, seen: { [name]: seenIn(button) } }, button, form, name);
});
press("[data-restore]", (button, form) => one("/api/settings/restore", { kind: button.dataset.kind, name: button.dataset.restore }, button, form));
press("[data-remove-entry]", async (button, form) => {
  const body = { kind: button.dataset.kind, name: button.dataset.removeEntry, version: button.dataset.version };
  if (!(await send("/api/settings/remove", body, form))) return;
  if ("stay" in button.dataset) await refresh();
  else go("/settings");
});
press("[data-create-tag]", async (button) => {
  const output = button.parentElement.querySelector("output");
  button.disabled = true;
  output.textContent = "Creating…";
  const response = await post("/api/settings/tags/create", { tag: button.dataset.createTag }).catch(() => null);
  button.disabled = false;
  output.textContent = response?.ok ? "Created" : `Not created: ${await refusal(response)}`;
  if (response?.ok) {
    button.remove();
    await refresh();
  }
});
press("[data-remove]", async (button, form) => {
  button.disabled = true;
  const response = await post("/api/devices/remove", { id: Number(button.dataset.remove) }).catch(() => null);
  if (response?.ok) return refresh();
  form.querySelector("output").textContent = `Not removed: ${await refusal(response)}`;
  button.disabled = false;
});

// A workflow's steps, what follows them, and where its checks send a card back. Hidden fields have them, and
// diagram.js draws them and says what was changed.
const named = (form, key) => fieldsOf(form).find((x) => x.name.split(".").at(-1) === key);
const stepsOf = (form) => named(form, "steps");
const drawSteps = (form) => {
  const element = form.querySelector("[data-diagram]");
  const steps = JSON.parse(stepsOf(form).value);
  const then = named(form, "then");
  const returns = JSON.parse(form.dataset.returns);
  const backs = [...form.querySelectorAll("[data-returns-of]")];
  for (const field of backs) returns[field.dataset.returnsOf] = field.value;
  const checks = steps.some((x) => returns[x]);
  form.querySelector("[data-reviews]").hidden = !checks;
  form.querySelector("[data-no-checks]").hidden = checks;
  const number = form.querySelector("[data-reviews] input");
  number.disabled = !checks; // Or it could stop a save while nobody sees it.
  const rounds = number.value;
  form.querySelector("[data-reviews] .hint").textContent =
    rounds === "0"
      ? "No check runs, so nobody reviews the card before you."
      : rounds === "1"
        ? "Each check looks once. Its findings are fixed and not looked at again."
        : "Each check looks again after a fix, up to that many times in all. The findings of its last look aren't looked at again.";
  form.querySelector("[data-line]").textContent = `${steps.map((x) => (returns[x] ? `${x}*` : x)).join(" → ") || "No steps yet"}${checks ? ` · ${rounds || "?"} review round${rounds === "1" ? "" : "s"}` : ""}${then.value ? ` => your yes, then ${then.value}` : ""}`;
  const was = Object.fromEntries(backs.map((x) => [x.dataset.returnsOf, original(x)]));
  window.t3rigDiagram?.(element, { ...JSON.parse(element.dataset.diagram), was }, { steps, then: then.value, returns, reviews: rounds }, (now) => {
    stepsOf(form).value = JSON.stringify(now.steps);
    then.value = now.then;
    for (const field of backs) field.value = now.returns[field.dataset.returnsOf];
    form.querySelector("[data-moved]").textContent = now.said;
    stepsOf(form).dispatchEvent(new Event("input", { bubbles: true }));
  });
};

document.addEventListener("DOMContentLoaded", () => forms().forEach(redraw));
document.addEventListener("htmx:afterSwap", () => forms().filter((x) => x.matches("[data-tag]")).forEach(redraw));
