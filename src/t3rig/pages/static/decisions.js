// Correcting and removing what the lead wrote down. "I see it differently" is in questions.js, and the list in
// lists.js. `post` and `refusal` come from app.js.
{
  const change = async (form, what, body, done) => {
    const output = form.querySelector("output");
    const lock = (locked) => { for (const control of form.elements) control.disabled = locked; };
    output.textContent = "";
    lock(true);
    const response = await post(`/api/decisions/${form.dataset.correct}/${what}`, body).catch(() => null);
    lock(false);
    if (response?.ok) return done(form.closest(".decision"), await response.text());
    output.textContent = `Not changed: ${await refusal(response)}. Your text is still here.`;
  };

  document.addEventListener("submit", (event) => {
    const form = event.target.closest("form[data-correct]");
    if (!form) return;
    event.preventDefault();
    change(form, "correct", { text: form.elements.text.value }, (row, html) => {
      row.outerHTML = html;
      document.querySelector(`#D${form.dataset.correct} > details > summary`).focus();
    });
  });
  document.addEventListener("click", (event) => {
    const form = event.target.closest("[data-remove]")?.form;
    if (!form || !confirm(`Remove D${form.dataset.correct}? What it says is gone for good. Its number stays used.`)) return;
    change(form, "remove", {}, (row) => {
      if (!document.querySelector("[data-list]")) return location.reload(); // Its own page says that it's removed.
      const next = row.nextElementSibling ?? row.previousElementSibling;
      row.remove(); // The other rows stay as they are: something may be written there.
      next?.querySelector("summary").focus({ preventScroll: true });
      document.dispatchEvent(new Event("decisions:removed"));
    });
  });
}
