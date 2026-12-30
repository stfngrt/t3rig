// The Settings page and the ones behind it: saving a form, a workflow's steps, the tags, and what isn't in
// git yet. Only what was edited is sent, with the values in tasks.yaml that the page showed, so an old page
// can't undo a newer tasks.yaml. Nothing that was typed is lost by an error, or by saving another part.
// It's loaded without `defer`, before the page's body, or a quick press would be lost.

// A field that's disabled, such as the review rounds of a workflow without checks, doesn't count.
const fieldsOf = (form) => [...form.querySelectorAll("[name]:enabled")];
const original = (field) =>
  field.matches("select") ? ([...field.options].find((x) => x.defaultSelected) ?? field.options[0])?.value : field.defaultValue;
const isEdited = (field) => field.value !== original(field);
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
};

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
  const target = found.hidden ? place.querySelector("select, button") : found;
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
  const detail = await refusal(response);
  showError(form, { ...answer, detail });
  return null;
};

// Each part that's shown as it was before, new. One with something that isn't saved stays, or if it's the form
// that was just `saved`, gets back what was typed since.
const refresh = async (saved = null, sent = {}) => {
  const load = async (address) => new DOMParser().parseFromString(await (await fetch(address)).text(), "text/html");
  const parts = [];
  try {
    for (const address of [location.href, ...[...document.querySelectorAll("[data-source]")].map((x) => x.dataset.source)])
      parts.push(...(await load(address)).querySelectorAll("[data-fresh]"));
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
  if (!(await send("/api/settings", { changes, seen }, form))) return;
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

// A workflow's steps. The hidden field has them, and everything here is drawn from it.
const stepsOf = (form) => fieldsOf(form).find((x) => x.name.split(".").at(-1) === "steps");
const make = (tag, properties = {}, ...inside) => {
  const element = Object.assign(document.createElement(tag), properties);
  element.append(...inside);
  return element;
};
const drawSteps = (form) => {
  const field = stepsOf(form);
  const steps = JSON.parse(field.value);
  const returns = JSON.parse(form.dataset.returns);
  const list = form.querySelector(".steps");
  list.replaceChildren(
    ...steps.map((name, i) => {
      const back = steps.lastIndexOf(returns[name], i - 1);
      const early = i > 0 && back >= 0;
      const about = !returns[name] ? "" : early ? `check, back to ${back + 1}` : `check, but ${returns[name]} isn't an earlier step`;
      const button = (act, sign, label, disabled) => {
        const made = make("button", { type: "button", textContent: sign, disabled });
        made.dataset.act = act;
        made.setAttribute("aria-label", label);
        return made;
      };
      const handle = make("span", { className: "handle", textContent: "::", title: "Drag" });
      handle.setAttribute("aria-hidden", "true");
      const what = make("span", { className: "what" }, make("b", { textContent: name }), " ", make("small", { textContent: about, className: returns[name] && !early ? "error" : "" }));
      return make(
        "li",
        {},
        handle,
        make("span", { className: "place", textContent: `${i + 1}` }),
        what,
        make("span", { className: "acts" }, button("up", "↑", `Move step ${i + 1}, ${name}, up`, i === 0), button("down", "↓", `Move step ${i + 1}, ${name}, down`, i === steps.length - 1), button("out", "×", `Take step ${i + 1}, ${name}, out`, false)),
      );
    }),
  );
  if (!steps.length) list.append(make("li", { className: "fact", textContent: "No steps yet." }));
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
  const then = fieldsOf(form).find((x) => x.name.split(".").at(-1) === "then").value;
  form.querySelector("[data-line]").textContent = `${steps.map((x) => (returns[x] ? `${x}*` : x)).join(" → ") || "No steps yet"}${checks ? ` · ${rounds || "?"} review round${rounds === "1" ? "" : "s"}` : ""}${then ? ` => your yes, then ${then}` : ""}`;
};
const setSteps = (form, steps, said) => {
  const field = stepsOf(form);
  field.value = JSON.stringify(steps);
  field.dispatchEvent(new Event("input", { bubbles: true }));
  form.querySelector("[data-moved]").textContent = said;
};
const moveStep = (form, from, to) => {
  const steps = JSON.parse(stepsOf(form).value);
  const [name] = steps.splice(from, 1);
  steps.splice(to, 0, name);
  setSteps(form, steps, `${name} is now step ${to + 1} of ${steps.length}`);
};

document.addEventListener("click", (event) => {
  const button = event.target.closest(".steps [data-act]");
  if (!button) return;
  const form = button.closest("form");
  const list = button.closest(".steps");
  const at = [...list.children].indexOf(button.closest("li"));
  const act = button.dataset.act;
  if (act === "out") {
    const steps = JSON.parse(stepsOf(form).value);
    const [name] = steps.splice(at, 1);
    setSteps(form, steps, `${name} is out. ${steps.length} steps are left`);
    (list.children[Math.min(at, steps.length - 1)]?.querySelector("[data-act=out]") ?? form.querySelector("[data-role]")).focus();
    return;
  }
  const to = act === "up" ? at - 1 : at + 1;
  moveStep(form, at, to);
  const now = list.children[to]; // The focus stays on the step that moved.
  (now.querySelector(`[data-act=${act}]:enabled`) ?? now.querySelector("[data-act]:enabled")).focus();
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-add]");
  if (!button) return;
  const form = button.closest("form");
  const name = form.querySelector("[data-role]").value;
  const steps = [...JSON.parse(stepsOf(form).value), name];
  setSteps(form, steps, `${name} is step ${steps.length} of ${steps.length}`);
});

// Dragging, with a mouse or a finger. The others move out of the way, and the dragged one never leaves the
// page, or a finger would lose it.
document.addEventListener("pointerdown", (event) => {
  const handle = event.target.closest(".steps .handle");
  if (!handle || event.button) return;
  event.preventDefault();
  const form = handle.closest("form");
  const step = handle.closest("li");
  const list = step.parentElement;
  const from = [...list.children].indexOf(step);
  step.classList.add("dragged");
  const place = () => [...list.children].indexOf(step);
  const move = (now) => {
    if (now.pointerId !== event.pointerId) return;
    for (let before = step.previousElementSibling; before && now.clientY < middle(before); before = step.previousElementSibling) step.after(before);
    for (let after = step.nextElementSibling; after && now.clientY > middle(after); after = step.nextElementSibling) step.before(after);
  };
  const middle = (element) => {
    const box = element.getBoundingClientRect();
    return box.top + box.height / 2;
  };
  const end = (now) => {
    if (now.pointerId !== event.pointerId) return;
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", end);
    document.removeEventListener("pointercancel", end);
    step.classList.remove("dragged");
    const to = place();
    if (now.type === "pointerup" && to !== from) moveStep(form, from, to);
    else drawSteps(form);
  };
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", end);
  document.addEventListener("pointercancel", end);
});

// Or the browser takes a step that's flicked into place for a scroll, and swallows the next tap.
document.addEventListener("touchstart", (event) => event.target.closest(".steps .handle") && event.preventDefault(), { passive: false });

document.addEventListener("DOMContentLoaded", () => forms().forEach(redraw));
document.addEventListener("htmx:afterSwap", () => forms().filter((x) => x.matches("[data-tag]")).forEach(redraw));
