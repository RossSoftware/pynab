try {
  const savedTheme = localStorage.getItem("nabweb-theme");
  if (savedTheme === "light" || savedTheme === "dark") {
    document.documentElement.dataset.bsTheme = savedTheme;
  }
} catch (error) {
  console.warn("Could not read the theme preference", error);
}
