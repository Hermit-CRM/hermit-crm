# Copyright 2026 Gijs Bos
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""What keeps the website fast: one inline stylesheet the policy allows, pictures in
the size they are shown, and how long browsers keep a file (maintainer tooling, not
part of the package or the download).
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "website" / "site"
_spec = importlib.util.spec_from_file_location("website_build", ROOT / "website" / "build.py")
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

CONF = (ROOT / "website" / "nginx.conf").read_text(encoding="utf-8")
PAGES = sorted(SITE.rglob("*.html"))


def test_every_page_has_the_one_style_the_policy_allows():
    # A page whose <style> does not match the hash shows without any styling.
    assert len(PAGES) > 10
    allowed = re.findall(r"'sha256-[^']+'", CONF)
    assert allowed == [build.csp_hash(build.page_css())], "run website/build.py"
    for page in PAGES:
        text = page.read_text(encoding="utf-8")
        styles = re.findall(r"<style>(.*?)</style>", text, re.S)
        assert [build.csp_hash(s) for s in styles] == allowed, page
        assert 'rel="stylesheet"' not in text, page


def test_the_build_updates_the_hash_and_refuses_a_policy_it_cannot_find():
    assert build.csp_hash("a{b:c}") in build.allow_style(CONF, "a{b:c}")
    with pytest.raises(build.BuildError):
        build.allow_style("style-src 'self'", "a{b:c}")


def test_minify_css_keeps_what_means_something():
    css = """/* gone */
    .a  .b, .c > li::before { content: " + ; } "; margin: calc(1px + 2px) 0; }
    @media (max-width: 640px) and (pointer: coarse) { a:hover { color: red; } }"""
    assert build.minify_css(css) == (
        '.a .b,.c > li::before{content:" + ; } ";margin:calc(1px + 2px) 0}'
        "@media (max-width:640px) and (pointer:coarse){a:hover{color:red}}")


def test_every_picture_on_a_page_offers_copies_that_exist():
    seen = 0
    for page in PAGES:
        for tag in re.findall(r"<img[^>]*>", page.read_text(encoding="utf-8")):
            seen += 1
            srcset = re.search(r'srcset="([^"]+)"', tag)
            assert srcset, f"{page}: run website/images.py, then build.py: {tag[:120]}"
            for entry in srcset.group(1).split(", "):
                assert (page.parent / entry.split()[0]).is_file(), entry
            # Lazy first, or `sizes="auto"` is ignored.
            assert tag.index('loading="lazy"') < tag.index('sizes="auto')
    assert seen > 30


def test_copies_of_an_older_picture_do_not_count(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "IMG", tmp_path)
    monkeypatch.setattr(build, "COPIES", tmp_path / "w")
    (tmp_path / "w").mkdir()
    (tmp_path / "shot.png").write_bytes(b"old")
    for width in (1280, 720):
        build.copy_path("shot.png", width).write_bytes(b"")
    assert [w for w, _ in build.copies("shot.png")] == [720, 1280]
    (tmp_path / "shot.png").write_bytes(b"new")
    assert build.copies("shot.png") == []
    assert "srcset" not in build.picture("", "shot.png", "A shot", "home")


@pytest.mark.parametrize("address, kept", [
    ("|/index.html", "no-cache"),
    ("|/img/w/thumbs/home-0123abcd-256.webp", "public, max-age=31536000, immutable"),
    ("0123abcd|/home.js", "public, max-age=31536000, immutable"),
    ("|/home.js", "no-cache"),
    ("|/img/feature-home.png", "public, max-age=86400"),
    ("|/download/hermitcrm-1.0.0.tar.gz", ""),
])
def test_how_long_browsers_keep_a_file(address, kept):
    block = re.search(r'map "\$arg_v\|\$uri" \$cache_control \{(.*?)\n\}', CONF, re.S).group(1)
    rules = re.findall(r'^\s*"?~(\S+?)"?\s+"([^"]*)";', block, re.M)
    assert len(rules) == 4
    default = re.search(r'default\s+"([^"]*)"', block).group(1)
    assert next((v for pattern, v in rules if re.search(pattern, address)), default) == kept
