// Runs before the page is drawn (a classic script in <head>), so that a chosen theme does not flash.
(function () {
  let theme = "";
  try { theme = localStorage.getItem("theme") || ""; } catch { /* storage blocked: follow the system */ }
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
})();
