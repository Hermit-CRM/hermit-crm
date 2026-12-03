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

"""website/build.py: /docs/ and llms-full.txt, built from the app's Help pages
(maintainer tooling, not part of the package or the download).

Nothing here writes into website/site/: the pages are rendered to strings.
"""

from __future__ import annotations

import importlib.util
import io
import re
import tarfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("website_build", ROOT / "website" / "build.py")
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

HELP = ROOT / "src" / "hermitcrm" / "help"


def content() -> dict:
    return tomllib.loads(build.CONTENT.read_text(encoding="utf-8"))


def tree_docs() -> dict:
    return build.read_help(HELP, "0.7.0", date=None, source="working tree", path="src/hermitcrm/help/")


def make_tarball(tmp_path: Path, version: str, changes: dict[str, str] | None = None) -> Path:
    """A tarball shaped like scripts/release.sh's: one top folder, the package
    under src/, every file stamped with the commit time."""
    out = tmp_path / f"hermitcrm-{version}.tar.gz"
    stamp = 1_791_000_000  # 2026-10-03 UTC
    files = {f"src/hermitcrm/help/{f.name}": f.read_bytes()
             for f in sorted(HELP.iterdir()) if f.suffix in (".md", ".py")}
    files["src/hermitcrm/__init__.py"] = f'"""Hermit CRM."""\n\n__version__ = "{version}"\n'.encode()
    files["README.md"] = b"# Hermit CRM\n"
    for name, text in (changes or {}).items():
        files[name] = text.encode()
    with tarfile.open(out, "w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"hermitcrm-{version}/{name}")
            info.size, info.mtime = len(data), stamp
            tar.addfile(info, io.BytesIO(data))
    return out


def test_help_links_become_anchors_and_app_links_plain_text():
    names = {"settings", "adjust", "cli"}
    text = ("See [Settings](/help/settings#bcc-capture), [Make it yours](/help/adjust), "
            "[all topics](/help), [Getting started](/welcome), [Feedback](/help/feedback) "
            "and [the site](https://example.com/x).")
    assert build.docs_links(text, names, "") == (
        "See [Settings](#settings-bcc-capture), [Make it yours](#adjust), "
        "[all topics](#contents), Getting started, Feedback "
        "and [the site](https://example.com/x).")
    assert build.docs_links("[CLI](/help/cli)", names, "https://example.org/docs/") == \
        "[CLI](https://example.org/docs/#cli)"


def test_demote_leaves_code_fences_alone():
    text = "# Title\n\n## Part\n\n```toml\n# a comment\n```\n"
    assert build.demote(text) == "## Title\n\n### Part\n\n```toml\n# a comment\n```"


def test_first_paragraph_joins_its_lines():
    assert build.first_paragraph("# T\n\nOne line\nand the next.\n\nLater.\n") == "One line and the next."


def test_docs_page_has_every_topic_and_no_links_into_the_app():
    c, docs = content(), tree_docs()
    hub, _ = build.load_compare()
    page = build.render_docs(c, hub, docs)
    topics = [t for t, *_ in docs["topics"]]
    assert "index" not in topics and "feedback" not in topics
    assert "ai-agents" in topics and "settings" in topics and "adjust-fields" in topics
    ids = re.findall(r' id="([^"]+)"', page)
    assert len(ids) == len(set(ids)), "an id is used twice"
    for t in topics:
        assert f'<h2 id="{t}">' in page
    missing = set(re.findall(r'href="#([^"]+)"', page)) - set(ids)
    assert not missing, f"links to anchors that do not exist: {sorted(missing)}"
    assert not re.findall(r'href="/(?!/)', page), "a link into the app was left on the page"
    assert page.count("<h1") == 1
    assert "For version 0.7.0" in page
    assert '"@type": "TechArticle"' in page and '"softwareHelp"' in page


def test_docs_come_from_the_release_tarball(tmp_path):
    tarball = make_tarball(tmp_path, "9.9.0", {
        "src/hermitcrm/help/pipeline.md": "# Pipeline as released\n\nThe released text.\n"})
    docs = build.docs_from_tarball(tarball)
    assert docs["source"] == "download" and docs["version"] == "9.9.0"
    assert docs["date"].isoformat() == "2026-10-03"
    titles = dict((t, title) for t, title, *_ in docs["topics"])
    assert titles["pipeline"] == "Pipeline as released"
    c = content()
    assert "For version 9.9.0" in build.render_docs(c, build.load_compare()[0], docs)
    full = build.llms_full_txt(c, docs)
    assert "## Pipeline as released" in full and "9.9.0, 2026-10-03" in full


def test_check_refuses_docs_that_are_not_the_released_ones(tmp_path):
    c = content()
    c["release"]["version"] = "9.9.0"

    def docs_problems(docs):
        problems, _ = build.check(c, docs=docs)
        return [p for p in problems if p.startswith("docs:")]

    assert docs_problems(build.docs_from_tarball(make_tarball(tmp_path, "9.9.0"))) == []
    unreleased = docs_problems(tree_docs())
    assert any("not from the download" in p for p in unreleased)
    assert any("[release].version is 9.9.0" in p for p in unreleased)
    old = docs_problems(build.docs_from_tarball(make_tarball(tmp_path, "9.8.0")))
    assert old == ["docs: hermitcrm-9.8.0.tar.gz is version 9.8.0, [release].version is 9.9.0"]


def test_llms_txt_lists_every_topic_and_llms_full_has_them_all():
    c, docs = content(), tree_docs()
    hub, pages = build.load_compare()
    site = c["page"]["site_url"].rstrip("/")
    llms = build.llms_txt(c, hub, pages, build.load_about(), docs)
    full = build.llms_full_txt(c, docs)
    assert llms.index("## Docs") < llms.index("## Pages")
    assert f"({site}/llms-full.txt)" in llms
    for t, title, summary, _ in docs["topics"]:
        assert f"- [{title}]({site}/docs/#{t}): " in llms
        assert f"\n## {title}\n" in full
    assert full.startswith("# Hermit CRM docs\n")
    assert "](/" not in full, "a site-relative link was left in llms-full.txt"


def test_changelog_has_its_own_page_from_the_download(tmp_path):
    tarball = make_tarball(tmp_path, "9.9.0", {
        "src/hermitcrm/help/changelog.md": "# Changelog\n\nNewest first.\n\n"
                                           "Related: [Settings](/help/settings)\n\n"
                                           "## 9.9.0 (2026-10-03)\n\n- See [Playbook](/help/playbook).\n"})
    docs = build.docs_from_tarball(tarball)
    assert "changelog" not in [t for t, *_ in docs["topics"]], "the changelog is not a docs topic"
    c = content()
    hub, pages = build.load_compare()
    page = build.render_changelog(c, hub, docs)
    assert page.count("<h1") == 1 and '<h2 id="9-9-0-2026-10-03">' in page
    assert 'href="../docs/#playbook"' in page and 'href="../docs/#settings"' in page
    assert not re.findall(r'href="/(?!/)', page), "a link into the app was left on the page"
    assert 'aria-label="Breadcrumb"' in page and '"dateModified": "2026-10-03"' in page
    site = c["page"]["site_url"].rstrip("/")
    assert f"- [Changelog]({site}/changelog/): " in build.llms_txt(c, hub, pages, build.load_about(), docs)
    assert 'href="../changelog/"' in build.render_docs(c, hub, docs)
    # A download from before the changelog was a Help page gets no page (and
    # nothing is written).
    assert build.build_changelog(c, hub, build.Docs(docs, changelog=None)) is False


def test_docs_text_wraps_long_words_on_a_phone():
    """A bare URL in a Help page (no spaces to break at) must wrap, not widen /docs/
    past a 320 px screen; code blocks scroll inside their own box instead."""
    css = (ROOT / "website" / "site" / "style.css").read_text(encoding="utf-8")
    rule = re.search(r"^\.doc \{([^}]*)\}", css, re.M).group(1)
    assert "overflow-wrap: break-word" in rule
    assert re.search(r"\.doc pre \{[^}]*overflow-x: auto", css)


def test_every_page_tells_ai_tools_what_a_visitor_can_do():
    """The product node, which every page carries, lists the actions a person
    sees as buttons (download, install, docs, GitHub), and llms.txt says them too."""
    c = content()
    hub, pages = build.load_compare()
    site = c["page"]["site_url"].rstrip("/")
    node = build.software(c, hub)
    kinds = [a["@type"] for a in node["potentialAction"]]
    assert kinds[0] == "DownloadAction" and "InstallAction" in kinds and "ReadAction" in kinds
    assert node["downloadUrl"] == f"{site}/{c['links']['download']}"
    assert all(a["target"].startswith("https://") for a in node["potentialAction"])
    assert node["installUrl"] == f"{site}/#install"
    assert 'id="install"' in build.render(c)  # the anchor installUrl points at
    llms = build.llms_txt(c, hub, pages, build.load_about(), tree_docs())
    assert llms.index("## What you can do here") < llms.index("## Docs")
    assert f"]({site}/{c['links']['download']})" in llms


def test_feature_tiles_describe_their_screenshots():
    """The tiles on the home page and /features/ are screenshots too: none is left
    without alt text, and each takes the words of the shot it was cut from."""
    _, pages = build.load_features()
    tiles = build.feature_tiles(pages, "", "features/")
    assert 'alt=""' not in tiles
    shots = build.load_shots()
    for shot in shots.values():
        if shot.get("thumb"):
            assert build.attr(build.flat(shot["alt"])) in tiles
