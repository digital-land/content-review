#!/usr/bin/env python3
"""Build the content review pages from the source repositories."""

import argparse
import csv
import datetime
import re
import subprocess
from collections import defaultdict
from pathlib import Path

import yaml
from markupsafe import Markup, escape
from jinja2 import Environment, FileSystemLoader, select_autoescape

ORG = "https://github.com/digital-land"
SITE = "https://www.planning.data.gov.uk"
DESIGN = "https://design.planning.data.gov.uk"
PROVIDE = "https://provide.planning.data.gov.uk/"
VIEWER = "https://digital-land.github.io/planning-application-specification-viewer"


# ---------------------------------------------------------------- loading


def read_md(path):
    """Return (frontmatter dict, body) for a markdown file."""
    text = path.read_text(encoding="utf-8")
    meta, body = {}, text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            try:
                meta = yaml.safe_load(parts[1]) or {}
            except yaml.YAMLError:
                meta = {}
            body = parts[2]
    return meta, body.strip()


class Repo:
    def __init__(self, root, name):
        self.root = root / name
        self.name = name
        self.branch = self.git("rev-parse", "--abbrev-ref", "HEAD") or "main"
        self.commit = self.git("rev-parse", "--short", "HEAD")

    def git(self, *args):
        try:
            return subprocess.run(
                ["git", "-C", str(self.root), *args],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
        except (subprocess.CalledProcessError, FileNotFoundError):
            return ""

    def url(self, path):
        rel = Path(path).relative_to(self.root)
        return f"{ORG}/{self.name}/blob/{self.branch}/{rel}"

    def files(self, pattern):
        return sorted(self.root.glob(pattern))


def as_list(value):
    if not value:
        return []
    return value if isinstance(value, list) else [value]


def link(item):
    """Normalise a {text, url} mapping (or bare string) from the design repo."""
    if isinstance(item, dict) and item.get("url"):
        return {"text": item.get("text") or item["url"], "url": item["url"]}
    return None


def load_review(path):
    """Content designer's review table, keyed by dataset slug."""
    if not Path(path).exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {r["dataset"]: r for r in csv.DictReader(f)}


MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")


def inline_md(text):
    """Render links and line breaks from review text; everything else is escaped."""
    out, last = [], 0
    for m in MD_LINK.finditer(text or ""):
        out.append(str(escape(text[last : m.start()])))
        out.append(f'<a href="{escape(m.group(2))}">{escape(m.group(1))}</a>')
        last = m.end()
    out.append(str(escape((text or "")[last:])))
    return Markup("".join(out).replace("\n", "<br>"))


QUOTE = re.compile(r"[“\"]([^”\"]{40,}?)[”\"]")
URL = re.compile(r"https?://[^\s)\]>\"”]+")


def find_quotations(body):
    """Quotations of 40+ characters, each with the nearest preceding link in its paragraph."""
    found, section = [], ""
    for para in re.split(r"\n\s*\n", body):
        heading = re.match(r"\s*#+\s*(.+)", para)
        if heading:
            section = heading.group(1).strip()
        links = [(m.start(), m.group(1), m.group(2)) for m in MD_LINK.finditer(para)]
        for q in QUOTE.finditer(para):
            before = [x for x in links if x[0] < q.start()]
            src = before[-1] if before else (links[0] if links else None)
            found.append(
                {
                    "text": " ".join(q.group(1).split()),
                    "source_text": src[1] if src else "",
                    "source_url": src[2] if src else "",
                    "section": section,
                }
            )
    return found


def load_link_status(repo):
    path = repo.root / "links/status.csv"
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {r["url"]: r for r in csv.DictReader(f)}


# ---------------------------------------------------------------- style checks

LATIN = re.compile(r"\b(e\.g\.|i\.e\.|etc\.?|via|et al)\b", re.I)
VAGUE = re.compile(r"\b(click here|please|simply|just|obviously|very)\b", re.I)


def style_issues(text, kind):
    """Return a list of short GOV.UK style flags for a piece of text."""
    issues = []
    if not text:
        return issues
    t = text.strip()
    if LATIN.search(t):
        issues.append("Latin abbreviation (use 'for example', 'that is', 'and so on')")
    if VAGUE.search(t):
        issues.append("filler or vague wording")
    if "&" in t:
        issues.append("ampersand (use 'and')")
    if re.search(r"\s{2,}", t):
        issues.append("double spaces")
    if re.search(r"[“”‘’]", t) is None and re.search(r"[\"']", t) and kind != "code":
        issues.append("straight quotation marks (use curly quotes)")
    if len(t) > 280 and kind == "description":
        issues.append("long description (over 280 characters)")
    return issues


def sentence_case_issue(name):
    """Flag names in Title Case: more than one capitalised word after the first."""
    words = (name or "").split()
    caps = [w for w in words[1:] if w[:1].isupper() and not w.isupper()]
    return len(caps) >= 2


# ---------------------------------------------------------------- collectors


def collect_design(repo):
    considerations = {}
    for path in repo.files("content/consideration/*.md"):
        meta, body = read_md(path)
        slug = path.stem
        considerations[slug] = {
            "quotations": find_quotations(body),
            "body_links": sorted(set(URL.findall(body))),
            "slug": slug,
            "title": meta.get("title") or slug,
            "description": meta.get("description") or "",
            "stage": meta.get("stage") or "",
            "datasets": as_list(meta.get("datasets")),
            "legislation": [
                x for x in map(link, as_list(meta.get("legislation"))) if x
            ],
            "useful_links": [
                x for x in map(link, as_list(meta.get("useful_links"))) if x
            ],
            "synonyms": as_list(meta.get("synonyms")),
            "url": f"{DESIGN}/planning-consideration/{slug}",
            "github": repo.url(path),
        }
    return considerations


def collect_specifications(repo):
    specs = {}
    for path in repo.files("content/specification/*.md"):
        meta, _ = read_md(path)
        slug = path.stem
        datasets = [d.get("dataset") for d in as_list(meta.get("datasets")) if d]
        field_guidance = sum(
            1
            for d in as_list(meta.get("datasets"))
            for f in as_list(d.get("fields"))
            if f.get("guidance")
        )
        specs[slug] = {
            "slug": slug,
            "name": meta.get("name") or slug,
            "consideration": meta.get("consideration") or "",
            "datasets": datasets,
            "field_guidance": field_guidance,
            "url": meta.get("documentation-url")
            or f"{SITE}/guidance/specifications/{slug}",
            "github": repo.url(path),
            "govuk_template": repo.url(repo.root / "templates/govuk.md"),
        }
    return specs


def collect_datasets(repo, considerations, specs, review):
    by_consideration_dataset = defaultdict(list)
    for c in considerations.values():
        for d in c["datasets"]:
            by_consideration_dataset[d].append(c)
    by_spec_dataset = defaultdict(list)
    for s in specs.values():
        for d in s["datasets"]:
            by_spec_dataset[d].append(s)

    datasets = []
    for path in repo.files("content/dataset/*.md"):
        meta, _ = read_md(path)
        slug = path.stem
        cons = list(by_consideration_dataset.get(slug, []))
        named = considerations.get(meta.get("consideration") or "")
        if named and named not in cons:
            cons.append(named)
        if not cons:
            # fall back to a consideration named like the dataset
            for guess in (slug, slug + "s", slug.removesuffix("s")):
                if guess in considerations:
                    cons.append(considerations[guess])
                    break
        legislation = []
        for c in cons:
            for item in c["legislation"]:
                if item not in legislation:
                    legislation.append(item)
        description = meta.get("description") or ""
        issues = style_issues(description, "description")
        if not description:
            issues.append("no description")
        if sentence_case_issue(meta.get("name")):
            issues.append("name not in sentence case")
        if not legislation:
            issues.append("no legislation or policy citation")
        datasets.append(
            {
                "slug": slug,
                "name": meta.get("name") or slug,
                "description": description,
                "phase": meta.get("phase") or "",
                "typology": meta.get("typology") or "",
                "themes": as_list(meta.get("themes")),
                "live": f"{SITE}/dataset/{slug}",
                "github": repo.url(path),
                "considerations": cons,
                "legislation": legislation,
                "specifications": by_spec_dataset.get(slug, []),
                "issues": issues,
                "review": review.get(slug),
            }
        )
    return datasets


def collect_simple(repo, folder, live_base=None):
    """Fields, datatypes and typologies: name plus description."""
    rows = []
    for path in repo.files(f"content/{folder}/*.md"):
        meta, body = read_md(path)
        slug = path.stem
        text = meta.get("description") or body
        issues = style_issues(text, "description")
        if not text:
            issues.append("no description")
        if sentence_case_issue(meta.get("name")):
            issues.append("name not in sentence case")
        guidance = meta.get("guidance") or ""
        issues += [f"guidance: {i}" for i in style_issues(guidance, "guidance")]
        rows.append(
            {
                "slug": slug,
                "name": meta.get("name") or slug,
                "description": text,
                "guidance": guidance,
                "datatype": meta.get("datatype") or "",
                "live": f"{SITE}/{live_base}/{slug}" if live_base else "",
                "github": repo.url(path),
                "issues": issues,
            }
        )
    return rows


def collect_pages(repo):
    """Hand-written guidance and site pages in digital-land.info."""
    root = repo.root / "application/templates/pages"
    pages = []
    for path in sorted(root.rglob("*.md")):
        meta, body = read_md(path)
        rel = path.relative_to(root).with_suffix("")
        url_path = "/".join(rel.parts)
        if rel.name == "index":
            url_path = "/".join(rel.parts[:-1])
        heading = re.search(r"^#\s+(.+)$", body, re.M)
        title = meta.get("title") or (heading.group(1) if heading else rel.name)
        issues = style_issues(body, "body")
        words = len(body.split())
        if words and words > 800:
            issues.append("long page (over 800 words)")
        pages.append(
            {
                "title": title,
                "path": "/" + url_path,
                "words": words,
                "live": f"{SITE}/{url_path}".rstrip("/"),
                "github": repo.url(path),
                "issues": issues,
                "links": sorted(
                    set(re.findall(r"https?://(?:www\.)?gov\.uk[^\s)\"']*", body))
                    | set(re.findall(r"https?://www\.gov\.uk[^\s)\"']*", body))
                ),
            }
        )
    return pages


def collect_application_spec(repo, main_fields):
    """Elements of the planning application data specification."""
    kinds = {
        "application": ("application", "application-type"),
        "module": ("module", "module"),
        "component": ("component", "component"),
        "codelist": ("codelist", "codelist"),
        "dataset": ("dataset", "dataset"),
        "field": ("field", "field"),
    }
    elements = {k: [] for k in kinds}
    used_by = defaultdict(list)
    for kind, (_, viewer) in kinds.items():
        for path in repo.files(f"specification/{kind}/*.md"):
            meta, body = read_md(path)
            slug = path.name.split(".")[0]
            text = (meta.get("description") or "").strip()
            fields = [
                f.get("field") if isinstance(f, dict) else f
                for f in as_list(meta.get("fields"))
            ]
            for f in fields:
                if f:
                    used_by[f].append((kind, slug))
            issues = style_issues(text, "description")
            if not text:
                issues.append("no description")
            if sentence_case_issue(meta.get("name")):
                issues.append("name not in sentence case")
            elements[kind].append(
                {
                    "slug": slug,
                    "name": meta.get("name") or slug,
                    "description": text,
                    "datatype": meta.get("datatype") or "",
                    "fields": [f for f in fields if f],
                    "legislation": [
                        {"text": u, "url": u}
                        for u in map(
                            lambda x: x.get("url") if isinstance(x, dict) else x,
                            as_list(meta.get("legislation")),
                        )
                        if u
                    ],
                    "viewer": f"{VIEWER}/{viewer}/{slug}/",
                    "github": repo.url(path),
                    "issues": issues,
                }
            )
    main = {f["slug"]: f for f in main_fields}
    for f in elements["field"]:
        f["used_by"] = [
            {"kind": k, "slug": s, "viewer": f"{VIEWER}/{kinds[k][1]}/{s}/"}
            for k, s in used_by.get(f["slug"], [])
        ]
        m = main.get(f["slug"])
        f["main"] = m
        if (
            m
            and m["description"]
            and f["description"]
            and m["description"] != f["description"]
        ):
            f["issues"].append("description differs from main specification")
    return elements


def collect_services(repo):
    """Check and provide service views, plus the issue messages it shows."""
    views = []
    root = repo.root / "src/views"
    for path in sorted(root.rglob("*.html")):
        rel = path.relative_to(root)
        if "components" in rel.parts or "layouts" in rel.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.S)
        title = re.sub(r"<[^>]+>|\{[%{].*?[%}]\}", "", h1.group(1)) if h1 else ""
        title = " ".join(title.split()) or rel.stem
        views.append(
            {
                "title": title,
                "area": rel.parts[0] if len(rel.parts) > 1 else "service",
                "path": str(rel),
                "github": repo.url(path),
            }
        )
    messages = []
    for name in ("fieldIssueMessages", "entityIssueMessages", "allRowsIssueMessages"):
        path = repo.root / f"src/content/{name}.csv"
        if not path.exists():
            continue
        with path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f, skipinitialspace=True):
                row = {k: (v or "").strip() for k, v in row.items() if k}
                row["github"] = repo.url(path)
                row["issues"] = style_issues(
                    row.get("singular_message", "")
                    + " "
                    + row.get("plural_message", ""),
                    "message",
                )
                messages.append(row)
    return {"views": views, "messages": messages, "live": PROVIDE}


# ---------------------------------------------------------------- build


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="var/src")
    ap.add_argument("--templates", default="templates")
    ap.add_argument("--out", default="docs")
    ap.add_argument("--data", default="data")
    args = ap.parse_args()

    src, out = Path(args.src), Path(args.out)
    repos = {
        n: Repo(src, n)
        for n in (
            "specification",
            "digital-land.info",
            "planning-data-design",
            "submit",
            "planning-application-data-specification",
        )
    }

    considerations = collect_design(repos["planning-data-design"])
    status = load_link_status(repos["planning-data-design"])
    used = defaultdict(list)
    for c in considerations.values():
        urls = {x["url"] for x in c["legislation"] + c["useful_links"]}
        urls |= set(c["body_links"])
        for u in urls:
            used[u].append(c)
    links = [
        {**row, "considerations": used.get(url, [])}
        for url, row in sorted(status.items())
        if url != "url"
    ]
    problems = [x for x in links if x["status"] != "ok"]
    specs = collect_specifications(repos["specification"])
    review = load_review(Path(args.data) / "review.csv")
    govuk = defaultdict(list)
    gpath = Path(args.data) / "govuk.csv"
    if gpath.exists():
        with open(gpath, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                govuk[r["specification"]].append(r)
    for slug, spec in specs.items():
        spec["govuk"] = govuk.get(slug, [])
    datasets = collect_datasets(repos["specification"], considerations, specs, review)
    known = {d["slug"] for d in datasets}
    unmatched = [r for k, r in review.items() if k not in known]
    fields = collect_simple(repos["specification"], "field")
    datatypes = collect_simple(repos["specification"], "datatype")
    pages = collect_pages(repos["digital-land.info"])
    services = collect_services(repos["submit"])
    appspec = collect_application_spec(
        repos["planning-application-data-specification"], fields
    )

    datasets.sort(key=lambda d: (bool(d["legislation"]), d["name"].lower()))
    cited = [d for d in datasets if d["legislation"]]
    flagged = lambda rows: [r for r in rows if r["issues"]]  # noqa: E731
    summary = {
        "datasets": len(datasets),
        "cited": len(cited),
        "described": sum(1 for d in datasets if d["description"]),
        "in_spec": sum(1 for d in datasets if d["specifications"]),
        "fields": len(fields),
        "fields_described": sum(1 for f in fields if f["description"]),
        "fields_guidance": sum(1 for f in fields if f["guidance"]),
        "datatypes": len(datatypes),
        "specs": len(specs),
        "pages": len(pages),
        "considerations": len(considerations),
        "quotations": sum(len(c["quotations"]) for c in considerations.values()),
        "links": len(links),
        "link_problems": len(problems),
        "considerations_cited": sum(
            1 for c in considerations.values() if c["legislation"]
        ),
        "views": len(services["views"]),
        "messages": len(services["messages"]),
        "flagged": sum(
            len(flagged(x))
            for x in (datasets, fields, datatypes, pages, services["messages"])
        ),
    }

    env = Environment(
        loader=FileSystemLoader(args.templates),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["inline_md"] = inline_md
    env.globals["link_status"] = lambda url: status.get(url, {}).get("status", "")
    context = {
        "built": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%-d %B %Y at %H:%M UTC"
        ),
        "repos": list(repos.values()),
        "org": ORG,
        "site": SITE,
        "summary": summary,
        "datasets": datasets,
        "fields": fields,
        "datatypes": datatypes,
        "specs": sorted(specs.values(), key=lambda s: s["name"]),
        "considerations": sorted(considerations.values(), key=lambda c: c["title"]),
        "pages": pages,
        "unmatched": unmatched,
        "links": links,
        "problems": problems,
        "status": status,
        "services": services,
        "appspec": appspec,
        "viewer": VIEWER,
    }
    out.mkdir(exist_ok=True)
    for name in (
        "index",
        "datasets",
        "fields",
        "datatypes",
        "guidance",
        "services",
        "applications",
        "design",
        "links",
        "style",
    ):
        html = env.get_template(f"{name}.html").render(page=name, **context)
        (out / f"{name}.html").write_text(html, encoding="utf-8")
    print(f"built {len(datasets)} datasets, {len(fields)} fields into {out}/")


if __name__ == "__main__":
    main()
