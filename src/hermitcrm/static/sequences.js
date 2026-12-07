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

/* Sequences pages (pages/sequences.py), linked from their templates only.
   Progressive: every form works without it. The enrol preview runs again when
   the sequence or an Enrol anyway box changes; the Library editor updates its
   form when a step's type, mode or text kind changes, back at that step. A
   review card's text that was typed but not saved asks before the page is left
   another way than its own Save or Approve (which post it). */
(function () {
  "use strict";
  document.addEventListener("change", function (event) {
    var form = event.target.form;
    // The Library editor: a new step type, mode or text kind shows its own fields,
    // and the form comes back at that step (its buttons carry #step-N themselves).
    if (form && event.target.hasAttribute("data-refresh")) {
      var refresh = form.querySelector('button[name="action"][value="refresh"]');
      var step = event.target.closest(".sequence-edit-step");
      // getAttribute: the form's buttons are named "action", so form.action is one of them.
      if (step && step.id) {
        form.setAttribute("action", form.getAttribute("action").split("#")[0] + "#" + step.id);
      }
      if (refresh && form.requestSubmit) form.requestSubmit(refresh);
      return;
    }
    if (!form || !form.hasAttribute("data-autosubmit")) return;
    if (event.target.name === "sequence" || event.target.name === "anyway") form.submit();
  });

  var dirty = false;
  document.addEventListener("input", function (event) {
    var owner = event.target.getAttribute && event.target.getAttribute("form");
    if (owner && owner.indexOf("card-") === 0) dirty = true;
  });
  document.addEventListener("submit", function () { dirty = false; });
  window.addEventListener("beforeunload", function (event) {
    if (!dirty) return;
    event.preventDefault();
    event.returnValue = "";
  });
})();
