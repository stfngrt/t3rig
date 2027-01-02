// Pausing, the T3 sign-in, the side list and the paper's options. Changes carry a header that other websites can't send here.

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

// The T3 sign-in. The key says which one the page showed, so clicking twice renews it once. On "Needs
// you" its entry goes away by itself. The settings don't update, so settings.js does it.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-renew]");
  if (!button) return;
  const output = document.querySelector("[data-renewed]");
  button.disabled = true;
  output.textContent = "Renewing…";
  const response = await post("/api/sign-in/renew", { key: button.dataset.renew }).catch(() => null);
  if (response?.ok && button.closest(".settings")) return refresh();
  output.textContent = response?.ok ? await response.text() : `Not renewed: ${await refusal(response)}`;
  button.disabled = false;
});

// Someone else renewed it after it failed here: the reason is out of date.
document.addEventListener("htmx:sseBeforeMessage", (event) => {
  if (event.target.getAttribute("sse-swap") !== "renew" || event.detail.data.trim()) return;
  const output = document.querySelector("[data-renewed]");
  if (output.textContent.startsWith("Not renewed")) output.textContent = "";
});

// This device's own pairing has ended, and so has its stream: load the page again, which asks for a code.
document.addEventListener("htmx:sseError", async () => {
  const response = await fetch("/fragments/badge").catch(() => null);
  if (response?.status === 401) location.reload();
});

// A long text of a finished card opens in full and folds again. While it's folded, the keyboard skips what's cut
// off or faded out: the mask in page.css begins at 55%.
const skipFolded = (long) => {
  const said = long.querySelector(":scope > .said"), box = said.getBoundingClientRect();
  const end = long.classList.contains("open") ? Infinity : box.top + box.height * 0.55;
  said.querySelectorAll("a, pre, table").forEach((x) => {
    if (x.getBoundingClientRect().bottom > end) x.tabIndex = -1;
    else x.removeAttribute("tabindex");
  });
};
document.addEventListener("click", (event) => {
  const button = event.target.closest(".long > button"), long = button?.parentElement;
  if (!long) return;
  const open = long.classList.toggle("open");
  button.textContent = open ? "Fold it again" : "Show all of it";
  button.setAttribute("aria-expanded", open);
  skipFolded(long);
  if (!open) long.scrollIntoView({ block: "nearest" });
});
const resized = new ResizeObserver((entries) => entries.forEach((x) => skipFolded(x.target.parentElement)));
const watchFolded = (root) => root.querySelectorAll(".long > .said").forEach((said) => resized.observe(said)); // Calls it at the start too.
document.addEventListener("DOMContentLoaded", () => watchFolded(document));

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
