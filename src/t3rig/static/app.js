// Pausing, the side list and the paper's options. Changes carry a header that other websites can't send here.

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
