// j/k move selection, x mark done, e snooze (prompt), / focus search
(function () {
  const itemsSelector = "ul.items li.item";
  let selectedIdx = -1;

  function items() { return Array.from(document.querySelectorAll(itemsSelector)); }
  function select(idx) {
    const all = items();
    if (all.length === 0) return;
    selectedIdx = Math.max(0, Math.min(idx, all.length - 1));
    all.forEach((li, i) => li.classList.toggle("selected", i === selectedIdx));
    all[selectedIdx].scrollIntoView({block: "nearest"});
  }
  function currentId() {
    const all = items();
    return selectedIdx >= 0 ? all[selectedIdx].dataset.id : null;
  }
  async function post(url, body) {
    return fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: body ? JSON.stringify(body) : null
    });
  }
  document.addEventListener("keydown", async (e) => {
    if (e.target.matches("input, textarea, [contenteditable]")) return;
    if (e.key === "j") { e.preventDefault(); select(selectedIdx + 1); }
    else if (e.key === "k") { e.preventDefault(); select(selectedIdx - 1); }
    else if (e.key === "x") {
      e.preventDefault();
      const id = currentId(); if (!id) return;
      await post(`/api/items/${id}/done`); location.reload();
    } else if (e.key === "e") {
      e.preventDefault();
      const id = currentId(); if (!id) return;
      const until = prompt("snooze until (e.g. 'tomorrow 9am'):");
      if (until) { await post(`/api/items/${id}/snooze`, {until}); location.reload(); }
    } else if (e.key === "/") {
      e.preventDefault();
      const input = document.querySelector("input[name=q]");
      if (input) input.focus();
    }
  });
})();
