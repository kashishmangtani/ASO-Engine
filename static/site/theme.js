/* Loaded in <head> without defer, so the saved theme applies before the page paints (no flash).
   Order: the visitor's saved choice, else their device setting, else dark (the brand's home). */
(function () {
  try {
    var saved = localStorage.getItem("tnl-theme");
    var theme = saved || (window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
    document.documentElement.setAttribute("data-theme", theme);
  } catch (e) {
    document.documentElement.setAttribute("data-theme", "dark");
  }
})();
