function syncUnmappedInput(input) {
  const hidden = document.querySelector(`input[name="res_${input.dataset.idx}"]`);
  hidden.value = input.value.trim() || "__skip__";
}

document.querySelectorAll(".pre-mapped-input").forEach((input) => {
  const updateState = () => {
    input
      .closest("tr")
      .classList.toggle("pre-mapped-modified", input.value.trim() !== input.dataset.original);
  };
  input.addEventListener("input", updateState);
  updateState();
});

document.querySelectorAll(".unmapped-input").forEach((input) => {
  input.addEventListener("input", () => syncUnmappedInput(input));
});

document.getElementById("resolve-form").addEventListener("submit", () => {
  document.querySelectorAll(".unmapped-input").forEach(syncUnmappedInput);
});
