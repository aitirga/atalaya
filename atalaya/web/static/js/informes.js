// The list of published reports (reports.py): taking one off, with a second tap to confirm.
for (const button of document.querySelectorAll("button[data-id]")) {
  let timer;
  button.addEventListener("click", async () => {
    if (!button.dataset.sure) {
      button.dataset.sure = "1";
      button.textContent = "¿?";
      timer = setTimeout(() => {
        delete button.dataset.sure;
        button.textContent = "×";
      }, 3000);
      return;
    }
    clearTimeout(timer);
    button.disabled = true;
    const done = await fetch(`/api/informes/${button.dataset.id}`, { method: "DELETE" }).then((r) => r.ok, () => false);
    if (done) button.closest("li").remove();
    else {
      button.disabled = false;
      delete button.dataset.sure;
      button.textContent = "!";
    }
  });
}
