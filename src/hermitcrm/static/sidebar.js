// Copyright 2026 Gijs Bos
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

/* The Collapse button at the foot of the left navigation, and the "[" key.
 *
 * Collapsed, the menu is a 56 px column of icons; pointing at it (or tabbing into
 * it) slides the names out over the page, without moving the page. The state is
 * <html data-sidebar="expanded|collapsed">, which style.css and sidebar.css read.
 *
 * Where the state comes from, in base.html's <head> before anything is drawn:
 * Settings > Appearance (config `sidebar`), beaten by --sidebar-start in the data
 * folder's theme.css, beaten by what this browser remembers. The memory is
 * localStorage "hermit-sidebar" = {state, start}; it counts only while `start`
 * is still the start state it was saved under, so picking another start in
 * Settings (or theme.css) wins again on the next page.
 *
 * Below 760 px the menu is one swipeable row (style.css) and the button is
 * hidden; the key does nothing there. Without this script the button stays
 * hidden and the menu starts as Settings says. No dependencies. */
(function () {
  "use strict";

  var KEY = "hermit-sidebar";
  var html = document.documentElement;
  var button = document.querySelector("[data-sidebar-toggle]");
  var nav = document.getElementById("main-nav");
  if (!button || !nav) return;
  var label = button.querySelector("span");
  var phone = window.matchMedia ? window.matchMedia("(max-width: 760px)") : { matches: false };

  function collapsed() { return html.dataset.sidebar === "collapsed"; }

  function show() {
    var shut = collapsed();
    button.setAttribute("aria-expanded", shut ? "false" : "true");
    if (label) label.textContent = shut ? t("Expand menu") : t("Collapse menu");
    button.title = (shut ? t("Expand") : t("Collapse")) + t(" the menu ([)");
  }

  function toggle() {
    var state = collapsed() ? "expanded" : "collapsed";
    html.dataset.sidebar = state;
    try {
      localStorage.setItem(KEY, JSON.stringify({ state: state, start: html.dataset.sidebarStart || "expanded" }));
    } catch (e) { /* private window or storage off: it holds for this page only */ }
    // Collapsing with the pointer still on the menu would slide the names straight
    // back out; hold them in until the pointer has left once.
    if (state === "collapsed" && nav.matches(":hover")) nav.classList.add("sidebar-settling");
    show();
  }

  function typing(el) {
    if (!el || el === document.body) return false;
    var tag = el.tagName;
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
  }

  nav.addEventListener("mouseleave", function () { nav.classList.remove("sidebar-settling"); });
  button.addEventListener("click", toggle);
  document.addEventListener("keydown", function (e) {
    if (e.key !== "[" || e.defaultPrevented || e.isComposing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (phone.matches || typing(document.activeElement) || document.querySelector("dialog[open]")) return;
    e.preventDefault();
    toggle();
  });
  button.hidden = false;
  show();
})();
