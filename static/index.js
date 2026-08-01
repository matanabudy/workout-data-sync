document.addEventListener("DOMContentLoaded", () => {
  const dropZone = document.getElementById("drop-zone");
  const csvInput = document.getElementById("csv_file");
  const dropZoneText = document.getElementById("drop-zone-text");

  function showFile(name) {
    dropZone.classList.add("has-file");
    dropZoneText.textContent = `✓ ${name}`;
  }

  dropZone.addEventListener("dragover", (event) => {
    event.preventDefault();
    dropZone.classList.add("dragging");
  });

  dropZone.addEventListener("dragleave", (event) => {
    if (!dropZone.contains(event.relatedTarget)) {
      dropZone.classList.remove("dragging");
    }
  });

  dropZone.addEventListener("drop", (event) => {
    event.preventDefault();
    dropZone.classList.remove("dragging");
    const file = event.dataTransfer.files[0];
    if (!file) {
      return;
    }
    const transfer = new DataTransfer();
    transfer.items.add(file);
    csvInput.files = transfer.files;
    showFile(file.name);
  });

  csvInput.addEventListener("change", () => {
    if (csvInput.files[0]) {
      showFile(csvInput.files[0].name);
    }
  });

  document.getElementById("importForm").addEventListener("submit", () => {
    const button = document.getElementById("submit-btn");
    button.textContent = "Processing…";
    button.disabled = true;
  });

  ["visibility", "convert_rir_to_rpe", "weight_unit"].forEach((field) => {
    const input = document.getElementById(field);
    const storageKey = `workout_data_sync_${field}`;
    const saved = localStorage.getItem(storageKey);
    if (saved !== null) {
      if (input.type === "checkbox") {
        input.checked = saved === "true";
      } else {
        input.value = saved;
      }
    }
    input.addEventListener("change", () => {
      const value = input.type === "checkbox" ? input.checked : input.value;
      localStorage.setItem(storageKey, value);
    });
  });
});
