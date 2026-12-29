// Pausing, the settings, the paired devices, the side list and the paper's options. Changes carry a header that other websites can't send here.

const post = (path, body = {}) =>
  fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-T3rig": "1" },
    body: JSON.stringify(body),
  });

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-write]");
  if (!button) return;
  button.disabled = true;
  if (!(await post("/api/paper")).ok) button.disabled = false;
});

// Pause and Resume. The banner follows by itself.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-post]");
  if (!button) return;
  button.disabled = true;
  const response = await post(button.dataset.post).catch(() => null);
  button.disabled = false;
  if (!response?.ok) alert(`${button.textContent} didn't work: ${response ? `t3rig answered ${response.status}` : "can't reach t3rig"}`);
});

document.addEventListener("change", async (event) => {
  const form = event.target.closest("[data-schedule]");
  if (!form || !form.reportValidity()) return;
  const response = await post("/api/paper/schedule", { at: form.on.checked ? form.at.value : "" });
  form.querySelector("output").textContent = response.ok ? "Saved" : "Not saved";
});

// Why a request failed, in t3rig's words if it gave any.
const refusal = async (response) => {
  if (!response) return "can't reach t3rig";
  const { detail } = await response.json().catch(() => ({}));
  return typeof detail === "string" ? detail : `t3rig answered ${response.status}`;
};

// The settings. Only what was edited is sent, with the values in tasks.yaml that the page showed, so an
// old page can't undo a newer tasks.yaml.
const seen = (elements) => Object.fromEntries(elements.map((x) => [x.name || x.dataset.back || x.dataset.keep, JSON.parse(x.dataset.seen)]));
const store = async (path, body, output) => {
  const response = await post(path, body).catch(() => null);
  if (response?.ok) return location.reload();
  output.textContent = `Not saved: ${await refusal(response)}`;
};

// The T3 sign-in. The key says which one the page showed, so clicking twice renews it once. On "Needs
// you" its entry goes away by itself. The settings don't update, so they're loaded again.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-renew]");
  if (!button) return;
  const output = document.querySelector("[data-renewed]");
  button.disabled = true;
  output.textContent = "Renewing…";
  const response = await post("/api/sign-in/renew", { key: button.dataset.renew }).catch(() => null);
  if (response?.ok && button.closest(".settings")) return location.reload();
  output.textContent = response?.ok ? await response.text() : `Not renewed: ${await refusal(response)}`;
  button.disabled = false;
});

// Someone else renewed it after it failed here: the reason is out of date.
document.addEventListener("htmx:sseBeforeMessage", (event) => {
  if (event.target.getAttribute("sse-swap") !== "renew" || event.detail.data.trim()) return;
  const output = document.querySelector("[data-renewed]");
  if (output.textContent.startsWith("Not renewed")) output.textContent = "";
});

document.addEventListener("submit", (event) => {
  const form = event.target.closest("[data-settings]");
  if (!form) return;
  event.preventDefault();
  const edited = [...form.querySelectorAll("input")].filter((input) => input.value !== input.defaultValue);
  const value = (input) => (input.value.trim() === "" ? null : input.type === "number" ? Number(input.value) : input.value);
  const changes = Object.fromEntries(edited.map((input) => [input.name, value(input)]));
  const output = form.querySelector("output");
  if (edited.length) store("/api/settings", { changes, seen: seen(edited) }, output);
  else output.textContent = "Nothing was changed";
});

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-back]");
  if (button) store("/api/settings/back", { setting: button.dataset.back, seen: seen([button]) }, button.form.querySelector("output"));
});

// The file has another value than the one in use: either one can be saved as it is.
document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-keep]");
  if (!button) return;
  const changes = { [button.dataset.keep]: JSON.parse(button.dataset.value) };
  store("/api/settings", { changes, seen: seen([button]) }, button.form.querySelector("output"));
});

// Removing a paired device.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-remove]");
  if (!button) return;
  button.disabled = true;
  const response = await post("/api/devices/remove", { id: Number(button.dataset.remove) }).catch(() => null);
  if (response?.ok) return location.reload();
  button.closest("section").querySelector("output").textContent = `Not removed: ${await refusal(response)}`;
  button.disabled = false;
});

// This device's own pairing has ended, and so has its stream: load the page again, which asks for a code.
document.addEventListener("htmx:sseError", async () => {
  const response = await fetch("/fragments/badge").catch(() => null);
  if (response?.status === 401) location.reload();
});

// A new paper has been written: show it, unless an older one is being read.
document.addEventListener("htmx:sseBeforeMessage", (event) => {
  if (event.target.getAttribute("sse-swap") !== "writing") return;
  const written = (html) => html.match(/data-written="([^"]*)"/)?.[1];
  const [before, after] = [written(event.target.innerHTML), written(event.detail.data)];
  if (after && after !== before && location.pathname === "/") location.reload();
});

// "/" goes to the search, as in the box's hint.
document.addEventListener("keydown", (event) => {
  const typing = event.target.closest("input, select, textarea");
  if (event.key !== "/" || typing || event.ctrlKey || event.metaKey || event.altKey) return;
  const search = document.querySelector(".find input");
  if (!search) return;
  event.preventDefault();
  search.focus();
});
