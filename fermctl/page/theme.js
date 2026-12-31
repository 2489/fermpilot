/* From BrewCalc's theme.js (D173): dark or light, following the system until the button is pressed.
   This page has an address of its own, so it cannot read the wiki's setting and keeps its own under KEY. */
(function () {
  "use strict";
  var KEY = "fermenter:palette";
  var MODES = [
    { media: "(prefers-color-scheme)", scheme: null, icon: "◐", next: "light" },
    { media: "(prefers-color-scheme: light)", scheme: "default", icon: "☀", next: "dark" },
    { media: "(prefers-color-scheme: dark)", scheme: "slate", icon: "☾", next: "system preference" }
  ];
  var dark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function read() {
    try {
      var p = JSON.parse(localStorage.getItem(KEY) || "null");
      if (p && p.color) {
        if (p.color.media === MODES[0].media) return 0;
        if (p.color.scheme === "default") return 1;
        if (p.color.scheme === "slate") return 2;
      }
      if (p && p.index >= 0 && p.index < MODES.length) return p.index;
    } catch (e) { /* storage blocked or unreadable: follow the system */ }
    return 0;
  }

  function write(i) {
    var m = MODES[i];
    var scheme = m.scheme || (dark && dark.matches ? "slate" : "default");
    try {
      localStorage.setItem(KEY, JSON.stringify({
        index: i,
        color: { media: m.media, scheme: scheme }
      }));
    } catch (e) { /* not kept; this page still switches */ }
  }

  var mode = read();

  function apply() {
    var light = mode === 1 || (mode === 0 && !(dark && dark.matches));
    document.documentElement.setAttribute("data-theme", light ? "light" : "dark");
    var b = document.getElementById("theme");
    if (b) {
      b.textContent = MODES[mode].icon;
      var now = mode === 0 ? "System" : mode === 1 ? "Light" : "Dark";
      b.title = now + " theme; switch to " + MODES[mode].next;
      b.setAttribute("aria-label", b.title);
    }
  }

  apply();
  if (dark) {
    var onChange = function () { if (mode === 0) apply(); };
    if (dark.addEventListener) dark.addEventListener("change", onChange);
    else if (dark.addListener) dark.addListener(onChange);
  }
  // Another tab changed the setting.
  window.addEventListener("storage", function (e) {
    if (e.key === KEY) { mode = read(); apply(); }
  });

  function addButton() {
    var engine = document.getElementById("engine");      // beside it, on whichever line of the bar it is
    var bar = engine ? engine.parentNode : document.querySelector("#bar .bar1");
    if (!bar || document.getElementById("theme")) return;
    var b = document.createElement("button");
    b.id = "theme";
    b.type = "button";
    b.className = "theme";
    b.addEventListener("click", function () {
      mode = (mode + 1) % MODES.length;
      write(mode);
      apply();
    });
    bar.appendChild(b);
    apply();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", addButton);
  else addButton();
})();
