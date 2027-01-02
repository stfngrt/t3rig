// Writing a card in the board's panel. `post` and `refusal` come from app.js, `panelView` from panel.js.
{
  const lock = (form, locked) => {
    for (const control of form.elements) {
      if (control.matches("button, select")) control.disabled = locked;
      else if (control.matches("input, textarea")) control.readOnly = locked;
    }
  };

  // Tries that may have made a card without this browser hearing of it. They're kept until one is answered,
  // also when the panel is closed or the page is left, so that the next try with the same text looks for it.
  const UNSURE = "t3rig-unsure-cards";
  const unsure = () => JSON.parse(localStorage.getItem(UNSURE) ?? "[]");
  const note = (texts) => localStorage.setItem(UNSURE, JSON.stringify(texts.slice(-9)));

  const create = async (form, to) => {
    const { title, body, flow } = form.elements;
    const output = form.querySelector("output");
    const words = JSON.stringify([title.value.trim(), body.value.trim()]);
    const again = unsure().includes(words);
    const asked = { title: title.value, text: body.value, choice: flow.value, to, again };
    if (!again) note([...unsure(), words]); // Before it's sent: the page can be left meanwhile.
    output.textContent = "";
    lock(form, true);
    const response = await post("/api/cards", asked).catch(() => null);
    const made = response?.ok ? await response.json().catch(() => null) : null;
    lock(form, false);
    // A refusal made nothing, but says nothing about an earlier try.
    if (made || (!again && response?.status < 500 && !response.ok)) note(unsure().filter((x) => x !== words));
    if (!made) {
      const lost = "Can't reach t3rig, so it may not have been created. Try again: it's never created twice.";
      output.textContent = !response || response.ok ? lost : await refusal(response);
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
