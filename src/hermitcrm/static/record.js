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

/* The company and contact pages (record.html), made quicker. All of it is
 * optional comfort: without this script every chip is a link, every box a
 * <details> and every button a form, and the pages work with reloads.
 *
 * 1. The activity filter: a click on a chip in .feed-filter hides the entries
 *    of other kinds in place, and writes ?show= into the address with
 *    replaceState (no reload, no new history entry). After live.js swaps the
 *    feed in again (hermit:swap), the same filter is applied once more, so
 *    ticking a task off keeps the Notes filter.
 * 2. Collapsed groups: the browser remembers which details[data-collapse] you
 *    closed or opened (localStorage "hermit-groups"). A group you never
 *    touched keeps what the server gave it; a group holding an open Edit box
 *    or an error is never closed. A browser that refuses storage changes
 *    nothing. record.html's groups_boot() does the left column before first
 *    paint; this does the rest.
 * 3. The log box: #quick-add in the address opens it; Add note opens it on the
 *    note channel and puts the cursor in the text, Log interaction on the
 *    channel list; a[data-focus] puts the cursor where it says.
 * No dependencies. */
(function () {
  "use strict";

  var KEY = "hermit-groups";

  // ------------------------------------------------------------ the groups

  function saved() {
    try {
      var value = JSON.parse(window.localStorage.getItem(KEY) || "{}");
      return value && typeof value === "object" ? value : {};
    } catch (e) {
      return {};
    }
  }

  function remember(key, open) {
    try {
      var all = saved();
      all[key] = open;
      window.localStorage.setItem(KEY, JSON.stringify(all));
    } catch (e) { /* storage refused: nothing is remembered */ }
  }

  function restore() {
    var all = saved();
    document.querySelectorAll("details[data-collapse]").forEach(function (group) {
      var key = group.getAttribute("data-collapse");
      if (!Object.prototype.hasOwnProperty.call(all, key)) return;
      if (group.querySelector(".edit-box[open], .errors")) return;   // never hide a form in use
      group.open = !!all[key];
    });
  }

  // "toggle" does not bubble: listen while it is captured.
  document.addEventListener("toggle", function (event) {
    var group = event.target;
    if (group && group.matches && group.matches("details[data-collapse]")) {
      remember(group.getAttribute("data-collapse"), group.open);
    }
  }, true);

  // ------------------------------------------------------------ the filter

  var kind = null;   // the kind shown; null until the page says

  function withShow(href, value) {
    var url = new URL(href, window.location.href);
    if (value) url.searchParams.set("show", value);
    else url.searchParams.delete("show");
    return url.pathname + url.search + url.hash;
  }

  function apply(value) {
    var feed = document.getElementById("timeline");
    if (!feed) return;
    kind = value;
    feed.querySelectorAll("li.interaction[data-kind]").forEach(function (entry) {
      entry.hidden = !!value && entry.getAttribute("data-kind") !== value;
    });
    feed.querySelectorAll(".feed-group").forEach(function (group) {
      group.hidden = !group.querySelector("li.interaction[data-kind]:not([hidden])");
    });
    var tasks = document.getElementById("tasks");
    if (tasks) tasks.hidden = !!value && value !== "task";
    feed.querySelectorAll(".feed-filter a[data-show]").forEach(function (chip) {
      var on = (chip.getAttribute("data-show") || "") === value;
      chip.classList.toggle("on", on);
      if (on) chip.setAttribute("aria-current", "true");
      else chip.removeAttribute("aria-current");
    });
    // The person / everyone links keep the filter, as the server writes them.
    feed.querySelectorAll(".feed-scope a[href]").forEach(function (link) {
      link.setAttribute("href", withShow(link.getAttribute("href"), value));
    });
    try {
      window.history.replaceState(window.history.state, "", withShow(window.location.href, value));
    } catch (e) { /* a sandboxed page: the address stays as it was */ }
  }

  function fromPage() {
    var chip = document.querySelector("#timeline .feed-filter a.on[data-show]");
    return chip ? chip.getAttribute("data-show") || "" : "";
  }

  // ------------------------------------------------------------ the log box

  function compose(mode) {
    var box = document.getElementById("compose-log");
    if (!box) return false;
    box.open = true;
    var form = box.querySelector("form");
    if (!form) return true;
    var channel = form.elements.channel;
    if (mode === "note" && channel) {
      channel.value = "note";
      // The form's own handler hides the direction for a note.
      channel.dispatchEvent(new Event("change", { bubbles: true }));
    }
    var target = mode === "note" ? form.querySelector("textarea[name=body]") : channel;
    box.scrollIntoView({ block: "nearest" });
    if (target) target.focus({ preventScroll: true });
    return true;
  }

  document.addEventListener("click", function (event) {
    if (event.defaultPrevented || event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;   // a new tab
    var target = event.target;
    if (!target || !target.closest) return;

    var chip = target.closest("#timeline .feed-filter a[data-show]");
    if (chip) {
      event.preventDefault();
      apply(chip.getAttribute("data-show") || "");
      return;
    }
    var opener = target.closest("a[data-compose]");
    if (opener && compose(opener.getAttribute("data-compose"))) {
      event.preventDefault();
      return;
    }
    var focus = target.closest("a[data-focus]");
    if (focus) {
      var tasks = document.getElementById("tasks");
      if (tasks && tasks.hidden && focus.getAttribute("href") === "#tasks") apply("");
      setTimeout(function () {
        var field = document.querySelector(focus.getAttribute("data-focus"));
        if (field) field.focus({ preventScroll: true });
      }, 0);
    }
  });

  // ------------------------------------------------------------ start

  function start() {
    restore();
    if (document.getElementById("timeline")) {
      kind = fromPage();
      // Also rewrites an address whose ?show= the server ignored (a junk kind).
      if (kind || /[?&]show=/.test(window.location.search)) apply(kind);
    }
    if (window.location.hash === "#quick-add") {
      var note = /[?&]channel=note(&|$)/.test(window.location.search);
      compose(note ? "note" : "log");
    }
  }

  // live.js swapped the feed (and Upcoming) in from a fresh render: it shows
  // everything again, so the filter is applied once more.
  document.addEventListener("hermit:swap", function () {
    if (kind !== null && document.getElementById("timeline")) apply(kind);
  });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
