const themeButton = document.getElementById("theme");
function updateThemeButton() {
  const dark = document.documentElement.dataset.bsTheme === "dark";
  const label = dark ? themeButton.dataset.light : themeButton.dataset.dark;
  themeButton.setAttribute("aria-label", label);
  themeButton.title = label;
  const icon = themeButton.querySelector("use");
  icon.setAttribute("href", icon.getAttribute("href").split("#")[0] +
    (dark ? "#i-sun" : "#i-moon-stars"));
}
updateThemeButton();
themeButton.addEventListener("click", () => {
  const next = document.documentElement.dataset.bsTheme === "dark"
    ? "light" : "dark";
  document.documentElement.dataset.bsTheme = next;
  updateThemeButton();
  try {
    localStorage.setItem("nabweb-theme", next);
  } catch (error) {
    console.warn("Could not save the theme preference", error);
  }
});

fetch("/upgrade/status", {cache: "no-store"})
  .then((response) => {
    if (!response.ok) throw new Error("Update status request failed");
    return response.json();
  })
  .then((data) => {
    const badge = document.getElementById("update-badge");
    if (data.status !== "ok") {
      badge.textContent = "!";
      badge.title = data.message;
      badge.hidden = false;
    } else if (data.commits_count > 0) {
      badge.textContent = data.commits_count;
      badge.hidden = false;
    }
  })
  .catch((error) => {
    console.warn("Could not check updates", error);
    const badge = document.getElementById("update-badge");
    badge.textContent = "!";
    badge.hidden = false;
  });
