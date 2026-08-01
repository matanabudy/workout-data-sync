const importButton = document.getElementById("import-btn");
const confirmation = document.getElementById("dedup-check");

confirmation.addEventListener("change", () => {
  importButton.disabled = !confirmation.checked;
});

document.getElementById("apply-form").addEventListener("submit", () => {
  importButton.disabled = true;
  importButton.textContent = "Importing…";
});

document.getElementById("back-link").addEventListener("click", (event) => {
  if (history.length > 1) {
    event.preventDefault();
    history.back();
  }
});
