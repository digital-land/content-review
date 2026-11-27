#!/usr/bin/env python3
"""One-off: convert the content designer's review table (markdown) to data/review.csv."""

import csv
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")


def unwrap(url):
    """Undo the Microsoft Defender proxy wrapper around a link."""
    if "mcas-proxyweb" not in url:
        return url
    original = parse_qs(urlparse(url).query).get("originalUrl", [""])[0]
    p = urlparse(original)
    host = p.netloc.replace(".mcas.ms", "")
    query = "&".join(
        q
        for q in p.query.split("&")
        if q and not q.startswith(("McasTsid", "McasCSRF"))
    )
    return f"{p.scheme}://{host}{p.path}" + (f"?{query}" if query else "")


def clean(text):
    text = LINK.sub(lambda m: f"[{m.group(1)}]({unwrap(m.group(2))})", text)
    text = re.sub(r"\\(.)", r"\1", text)
    text = re.sub(r"\s{3,}", "\n", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


# slugs that differ from the dataset name in the review table
ALIASES = {"greenbelt-core": "green-belt-core"}


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def main(src, out):
    rows = []
    for line in Path(src).read_text(encoding="utf-8").splitlines():
        if not line.startswith("| **"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(cells) != 4:
            print("skipped:", line[:80], file=sys.stderr)
            continue
        name_cell, description, reference, added = cells
        name_cell = clean(name_cell)
        m = re.search(r"/dataset/([a-z0-9-]+)", name_cell)
        slug = m.group(1) if m else ""
        name = re.match(r"\*\*(.+?)\*\*", name_cell).group(1).strip()
        name = re.sub(r"\s*[\[(]?https?://\S*", "", name).strip(" —")
        if any(r["name"] == name for r in rows):
            continue  # the source table is repeated
        rows.append(
            {
                "dataset": ALIASES.get(slug or slugify(name), slug or slugify(name)),
                "name": name,
                "suggested_description": clean(description),
                "reference": clean(reference),
                "added": clean(added),
            }
        )
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {len(rows)} rows to {out}")


if __name__ == "__main__":
    main(*(sys.argv[1:3] or ["tmp/descriptions.md", "data/review.csv"]))
