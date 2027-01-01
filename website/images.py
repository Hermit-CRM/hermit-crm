#!/usr/bin/env python3
"""Smaller WebP copies of the site's pictures, for the browser to choose from.

    python3 images.py           make the copies that are missing, drop the old ones

Needs Pillow. screenshots.py runs it after every retake; run it by hand when a
picture in site/img/ changed some other way.

A screenshot is 2400 px wide and a phone shows it at 370, so each one in shots.toml
and each thumbnail gets copies in site/img/w/, named <picture>-<hash>-<width>.webp.
The hash is the PNG's own, so a changed picture gets a new address: browsers may
keep a copy for a year (nginx.conf), and build.py, which writes the copies into the
pages' srcset, notices when they no longer belong to the PNG. The PNG stays: it is
what opens when a screenshot is selected, and what a browser without WebP shows.
"""
from __future__ import annotations

from pathlib import Path

import build

QUALITY = 80
SHOT_WIDTHS = (720, 1280, 2080)       # a phone, a laptop, and the widest window (1040) at 2x
THUMB_WIDTHS = (256, 384, 512, 720)   # the home page's small tiles up to the features page's large ones


def pictures() -> dict[str, tuple[int, ...]]:
    """Every picture that gets copies (its path in site/img/) and their widths."""
    found = {shot["file"]: SHOT_WIDTHS for shot in build.load_shots().values()}
    found |= {f"thumbs/{p.name}": THUMB_WIDTHS for p in sorted((build.IMG / "thumbs").glob("*.png"))}
    return found


def make() -> None:
    from PIL import Image

    keep: set[Path] = set()
    made = 0
    for image, widths in pictures().items():
        source = build.IMG / image
        if not source.is_file():
            continue
        with Image.open(source) as opened:
            picture = opened.convert("RGB")
        # Never wider than the picture itself; its own width when it is a small one.
        for width in sorted({min(w, picture.width) for w in widths}):
            out = build.copy_path(image, width)
            keep.add(out)
            if out.is_file():
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            size = (width, round(picture.height * width / picture.width))
            picture.resize(size, Image.LANCZOS).save(out, "WEBP", quality=QUALITY, method=6)
            made += 1
    old = [p for p in build.COPIES.rglob("*.webp") if p not in keep]
    for path in old:
        path.unlink()
    print(f"site/img/w/: {made} copies made, {len(old)} old ones dropped, "
          f"{sum(p.stat().st_size for p in keep) // 1000} KB in all")


if __name__ == "__main__":
    make()
