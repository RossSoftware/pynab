document.querySelectorAll("form[data-confirm]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
});

const copy = document.getElementById("copy-code");
if (copy) {
  copy.addEventListener("click", async () => {
    const code = document.getElementById("warren-code");
    const result = document.getElementById("copy-result");
    try {
      await navigator.clipboard.writeText(code.value);
      result.textContent = result.dataset.copied;
    } catch (error) {
      console.warn("Could not copy Warren code", error);
      code.select();
      result.textContent = result.dataset.failed;
    }
  });
}
