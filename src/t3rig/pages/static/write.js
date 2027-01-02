// Writing a card in the board's panel. `post` and `refusal` come from app.js, `panelView` from panel.js.
{
  const lock = (form, locked) => {
    for (const control of form.elements) {
      if (control.matches("button, select")) control.disabled = locked;
      else if (control.matches("input, textarea")) control.readOnly = locked;
    }
  };

  const create = async (form, to) => {
    const { title, body, flow } = form.elements;
    const output = form.querySelector("output");
    // What a try that failed made of this can't be known here, so the next one looks for it first.
    const asked = { title: title.value, text: body.value, choice: flow.value, to, again: "again" in form.dataset };
    output.textContent = "";
    lock(form, true);
    const response = await post("/api/cards", asked).catch(() => null);
    const made = response?.ok ? await response.json().catch(() => null) : null;
    lock(form, false);
    if (!made) {
      if (!response || response.ok || response.status >= 500) form.dataset.again = "";
      const unsure = "Can't reach t3rig, so it may not have been created. Try again: it's never created twice.";
      output.textContent = !response || response.ok ? unsure : await refusal(response);
      output.scrollIntoView({ block: "nearest" });
      return;
    }
    form.reset();
    if (form.isConnected) panelView.go(made.id);
    if (made.problem) document.dispatchEvent(new CustomEvent("tell", { detail: [made.ref, made.problem], cancelable: true }));
  };

  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-new]")) panelView.write();
  });
  document.addEventListener("submit", (event) => {
    const form = event.target.closest(".new-card");
    if (!form) return;
    event.preventDefault();
    create(form, event.submitter?.value ?? "");
  });
  document.addEventListener("change", ({ target }) => {
    if (target.matches(".new-card select")) target.form.querySelector("[data-flow]").textContent = target.selectedOptions[0].dataset.runs;
  });
}
