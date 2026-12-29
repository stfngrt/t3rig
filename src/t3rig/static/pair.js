// The page for the code. A device without pairing gets this script and no other.
{
  // Open the page that was asked for. A new load from here, so the browser sends the cookie. With
  // the same address, one with a # would only scroll.
  const open = () => {
    const page = location.href;
    history.replaceState(null, "", "/pair");
    location.replace(page);
  };

  // After a link on another website, the browser leaves the cookie out, so a paired device gets this
  // page too. Ask once: a load from t3rig's own page isn't one of those.
  if (!document.referrer.startsWith(`${location.origin}/`)) {
    fetch("/api/pair").then((response) => { if (response.ok) open(); }, () => {});
  }

  document.addEventListener("submit", async (event) => {
    event.preventDefault();
    const [button, output] = [event.target.querySelector("button"), event.target.querySelector("output")];
    button.disabled = true;
    output.textContent = "";
    const response = await fetch("/api/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-T3rig": "1" },
      body: JSON.stringify({ code: document.querySelector("#code").value }),
    }).catch(() => null);
    if (response?.ok) return open();
    const { detail } = (await response?.json().catch(() => null)) ?? {};
    output.textContent = detail ?? (response ? `t3rig answered ${response.status}` : "Can't reach t3rig");
    button.disabled = false;
  });
}
