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

/* Click to call: after a click on a number in the Call menu (a[data-call]),
 * the log form on the page gets ready for the call: channel call, direction
 * out, the subject filled in, the call outcome and call type showing, and the
 * cursor in the notes a moment later. The link itself is left alone: the
 * browser hands the tel: (or app) link to the phone app as usual, and this
 * script never navigates or reloads, which would close the browser's "open
 * this app?" prompt. Nothing is saved until you press save.
 * The page works without this script: each number also has a "Log this call"
 * link. No dependencies. */
(function () {
  "use strict";

  var FOCUS_DELAY_MS = 800;  // keeps the browser's prompt for the phone app in front

  function ready(form, subject) {
    var channel = form.elements.channel;
    if (channel) channel.value = "call";
    var out = form.querySelector("input[name=direction][value=out]");
    if (out) out.checked = true;
    var field = form.elements.subject;
    // Fill the subject only if you have not typed one of your own.
    if (field && subject && (!field.value || field.value === field.dataset.callSubject)) {
      field.value = subject;
      field.dataset.callSubject = subject;
    }
    // The form's own change handler shows the call outcome and call type.
    if (channel) channel.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // On document, so a form live.js swaps in needs nothing more (hermit:swap).
  document.addEventListener("click", function (event) {
    var link = event.target.closest && event.target.closest("a[data-call]");
    if (!link) return;
    var form = document.querySelector("#quick-add form.interaction-form");
    if (!form) return;  // no log form on this page (hidden in the layout)
    ready(form, link.getAttribute("data-subject") || "");
    if (form.closest("details")) form.closest("details").open = true;   // the closed log box
    var menu = link.closest("details.call-menu");
    if (menu) menu.open = false;
    setTimeout(function () {
      form.scrollIntoView({ behavior: "smooth", block: "center" });
      var notes = form.querySelector("textarea[name=body]");
      if (notes) notes.focus({ preventScroll: true });
    }, FOCUS_DELAY_MS);
  });
})();
