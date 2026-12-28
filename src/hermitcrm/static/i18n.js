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

/*
  t("...") — the strings the static scripts print, in the language of the page.

  The page carries the dictionary: base.html renders js_catalog() (hermitcrm.i18n)
  into a JSON script tag, and this file turns it into a lookup with the English
  string as the fallback. Load it before any script that calls t().
*/
(function () {
  'use strict';
  var node = document.getElementById('i18n');
  var dictionary = {};
  try { dictionary = JSON.parse((node && node.textContent) || '{}'); } catch (err) {}
  window.t = function (text) {
    return Object.prototype.hasOwnProperty.call(dictionary, text) ? dictionary[text] : text;
  };
})();
