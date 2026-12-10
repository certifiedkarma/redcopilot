#!/usr/bin/env python3
"""Rebuild docs/ (the GitHub Pages site) and the guide list in README.md.

Usage:
    python3 scripts/sync.py /path/to/certifiedkarma-web

Sources:
1. certifiedkarma.com blog: every src/blog/content/<slug>.md that is
   listed in src/blog/posts.json. Converted with the site's own src/blog/build.py.
   Canonical: https://certifiedkarma.com/blog/<slug>
2. RedCopilot blog (if the folder exists): redcopilot/src/content/blog/*.md(x).
   Canonical: https://redcopilot.certifiedkarma.com/blog/<slug>/
   If a slug is in both, the RedCopilot blog copy wins.

Every page is canonical to its original, so the copies here never compete with it.
"""

import html
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

REPO = Path(__file__).resolve().parent.parent
DOCS = REPO / "docs"
README = REPO / "README.md"
PAGES = "https://certifiedkarma.github.io/redcopilot"
CK = "https://certifiedkarma.com"
RC = "https://redcopilot.certifiedkarma.com"
OG_IMAGE = "https://certifiedkarma.com/assets/img/og-cover.png"
START, END = "<!-- guides:start -->", "<!-- guides:end -->"


def load_builder(src: Path):
    """Import the site's own blog converter (read only, nothing in the source is changed)."""
    sys.dont_write_bytecode = True  # leave no __pycache__ in the source repo
    sys.path.insert(0, str(src / "src" / "blog"))
    import build  # noqa: E402
    return build


def esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def rc_link(url: str, slug: str) -> str:
    """RedCopilot links: tag them as coming from GitHub Pages."""
    raw = html.unescape(url)
    parts = urlsplit(raw)
    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
         if k not in ("utm_source", "utm_medium", "utm_campaign")]
    q = [("utm_source", "github"), ("utm_medium", "pages"), ("utm_campaign", slug)] + q
    return esc(urlunsplit((parts.scheme or "https", parts.netloc, parts.path or "/", urlencode(q), parts.fragment)))


def fix_urls(body: str, slug: str, base: str) -> str:
    """Relative links and images to absolute URLs on the original site; RedCopilot links get GitHub tags."""
    def one(m):
        attr, url = m.group(1), m.group(2)
        plain = html.unescape(url)
        if plain.startswith("/") and not plain.startswith("//"):
            url = esc(base + plain)
            plain = base + plain
        elif plain.startswith(("./", "../", "img/")) and attr == "src":
            url = esc(f"{RC}/blog/img/{plain.rsplit('/', 1)[-1]}")
            plain = html.unescape(url)
        if attr == "href" and urlsplit(plain).netloc.endswith("redcopilot.certifiedkarma.com"):
            url = rc_link(plain, slug)
        return f'{attr}="{url}"'
    body = re.sub(r'\b(href|src)="([^"]*)"', one, body)
    body = re.sub(r'\sdata-track="[^"]*"', "", body)
    return body


def md_images(md: str) -> str:
    """The site converter has no image syntax; turn ![alt](src) into a figure first."""
    def one(m):
        alt, src = m.group(1), m.group(2).split(" ")[0]
        if not src.startswith(("http", "/")):
            src = f"/blog/img/{src.rsplit('/', 1)[-1]}"
        return f'<figure class="post-figure"><img src="{esc(src)}" alt="{esc(alt)}" loading="lazy"></figure>'
    return re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", one, md)


def frontmatter(text: str) -> tuple[dict, str]:
    fm, body = {}, text
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            body = parts[2].strip()
            for line in parts[1].splitlines():
                if ":" in line and not line.startswith((" ", "-")):
                    k, v = line.split(":", 1)
                    fm[k.strip()] = v.strip().strip('"').strip("'")
    return fm, body


def ck_posts(src: Path, b) -> list[dict]:
    meta = {p["slug"]: p for p in json.loads((src / "src/blog/posts.json").read_text())}
    out = []
    for f in sorted((src / "src/blog/content").glob("*.md")):
        text = f.read_text()
        if f.stem not in meta:
            continue  # only live posts (listed in posts.json); all Certified Karma posts, owner request 9 Dec 2026
        p = meta[f.stem]
        fm, md = b.parse_markdown(text)
        fm = {k: v.strip().strip('"') for k, v in fm.items()}
        out.append({
            "slug": p["slug"], "title": p["title"], "description": p["description"],
            "answer": fm.get("answer") or p.get("answer") or p["description"],
            "date": p["date"], "updated": fm.get("reviewed") or p.get("updated"),
            "questions": p.get("seo", {}).get("questions", []),
            "md": md, "base": CK, "canonical": f"{CK}/blog/{p['slug']}",
            "home": "certifiedkarma.com",
        })
    return out


def rc_posts(src: Path) -> list[dict]:
    folder = src / "redcopilot/src/content/blog"
    if not folder.is_dir():
        print("  RedCopilot blog folder not found, skipped")
        return []
    out = []
    for f in sorted(list(folder.rglob("*.md")) + list(folder.rglob("*.mdx"))):
        fm, md = frontmatter(f.read_text())
        if fm.get("draft", "").lower() == "true":
            continue
        slug = fm.get("slug") or (f.parent.name if f.stem == "index" else f.stem)
        md = "\n".join(l for l in md.splitlines() if not re.match(r"^(import|export)\s", l))
        d = str(fm.get("pubDate") or fm.get("date") or date.today().isoformat())[:10]
        upd = fm.get("updatedDate") or fm.get("updated") or fm.get("reviewed")
        out.append({
            "slug": slug, "title": fm.get("title", slug), "description": fm.get("description", ""),
            "answer": fm.get("answer") or fm.get("description", ""),
            "date": d, "updated": str(upd)[:10] if upd else None, "questions": [],
            "md": md, "base": RC, "canonical": f"{RC}/blog/{slug}/", "home": "redcopilot.certifiedkarma.com",
            "type": fm.get("type", ""),
        })
    return out


def nice_date(d: str) -> str:
    try:
        return datetime.strptime(d[:10], "%Y-%m-%d").strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return d


CSS = """*{box-sizing:border-box}body{margin:0;background:#fff;color:#17231e;font:17px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Arial,sans-serif}
main{max-width:760px;margin:0 auto;padding:24px 18px 64px}a{color:#16794d}h1{font-size:2rem;line-height:1.2;margin:.4em 0 .3em}
h2{font-size:1.4rem;line-height:1.3;margin:1.8em 0 .5em}h3{font-size:1.15rem;margin:1.5em 0 .4em}img,svg{max-width:100%;height:auto}
.top{font-size:.9rem;color:#4b5b54}.top a{color:#4b5b54}.meta{color:#5b6b64;font-size:.92rem;margin:0 0 18px}
.answer{background:#f2f8f5;border:1px solid #c9ddd3;border-radius:12px;padding:14px 18px;margin:18px 0}.answer p{margin:.3em 0}
.lbl0{font-size:.78rem;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#16794d;margin:0}
.qs{margin:0 0 18px;padding-left:20px;color:#33433c;font-size:.95rem}
.try{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;border:2px solid #1f8a5b;border-radius:12px;padding:16px 18px;margin:28px 0}
.try p{margin:0;flex:1 1 260px}.btn,.btn2{display:inline-block;background:#1f8a5b;color:#fff!important;text-decoration:none;font-weight:600;padding:10px 16px;border-radius:8px}
.fromus{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between;background:#f2f8f5;border:1px solid #c9ddd3;border-radius:12px;padding:14px 18px;margin:24px 0}
.fromus .tx{flex:1 1 260px}.fromus p{margin:.2em 0}.fromus .lb{font-size:.78rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:#16794d}
.tbl{overflow-x:auto;-webkit-overflow-scrolling:touch;margin:18px 0;border:1px solid #dde5e1;border-radius:10px}
table{border-collapse:collapse;width:100%;font-size:.93rem}th,td{text-align:left;vertical-align:top;padding:9px 12px;border-bottom:1px solid #e6ece9;min-width:8em}
th{background:#f5f8f7}tr:last-child td{border-bottom:0}figure{margin:22px 0}figure svg{width:100%;height:auto}
figcaption{font-size:.88rem;color:#5b6b64;margin-top:6px}blockquote{margin:18px 0;padding:4px 16px;border-left:4px solid #c9ddd3;color:#33433c}
.lbl{font-weight:700;margin-bottom:.2em}h3.num{display:flex;gap:10px;align-items:baseline}h3.num .n{color:#16794d}
.list{list-style:none;padding:0}.list li{border-bottom:1px solid #e6ece9;padding:14px 0}.list a{font-weight:600;font-size:1.08rem}
.list p{margin:.25em 0 0;color:#33433c}.list small{color:#5b6b64}.orig{font-size:.95rem;color:#33433c;border-top:1px solid #e6ece9;padding-top:16px;margin-top:32px}
footer{font-size:.85rem;color:#5b6b64;margin-top:24px}code{background:#f2f5f4;padding:1px 5px;border-radius:4px}
@media(max-width:480px){body{font-size:16px}h1{font-size:1.6rem}main{padding:16px 14px 48px}}"""


def head(title, desc, canonical, og_type, og_url):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(og_url)}">
<meta property="og:image" content="{OG_IMAGE}">
<meta property="og:site_name" content="RedCopilot guides">
<meta name="twitter:card" content="summary_large_image">
<style>{CSS}</style>
</head>
<body>
<main>
"""


def try_box(slug, text="RedCopilot shows what people on Reddit are talking about and what is trending, inside Claude, ChatGPT and Cursor. Free to try."):
    url = esc(f"{RC}/?utm_source=github&utm_medium=pages&utm_campaign={slug}")
    return (f'<aside class="try" aria-label="Try RedCopilot"><p><strong>Try RedCopilot.</strong> {text}</p>'
            f'<a class="btn" href="{url}">Try RedCopilot free</a></aside>')


def page(p, b) -> str:
    slug = p["slug"]
    # Guard "_" inside raw HTML href/src, or the converter turns utm_a=..._b into <em> tags
    md = re.sub(r'\b(href|src)="([^"]*)"', lambda m: f'{m.group(1)}="{m.group(2).replace("_", "&#95;")}"', md_images(p["md"]))
    # Same for snake_case words in text (find_subreddits), but leave markdown link targets alone
    md = re.sub(r"(\]\([^)]*\))|(?<=[A-Za-z0-9])_(?=[A-Za-z0-9])", lambda m: m.group(1) or "&#95;", md)
    body = b.markdown_to_html(md)
    body = b.polish_content_html(body)
    body = fix_urls(body, slug, p["base"])
    answer = esc(p["answer"])
    answer = answer.replace("RedCopilot", f'<a href="{rc_link(RC + "/?utm_content=answer", slug)}">RedCopilot</a>', 1)
    shown = p["updated"] or p["date"]
    label = "Updated" if p["updated"] else "Published"
    qs = "".join(f"<li>{esc(q)}</li>" for q in p["questions"])
    qs_html = f'<p class="lbl0">This guide answers</p><ul class="qs">{qs}</ul>' if qs else ""
    out = head(f'{p["title"]} | RedCopilot guides', p["description"], p["canonical"], "article", p["canonical"])
    out += f"""<p class="top"><a href="../">RedCopilot guides</a> · <a href="{esc(RC)}/?utm_source=github&amp;utm_medium=pages&amp;utm_campaign={slug}&amp;utm_content=nav">redcopilot.certifiedkarma.com</a></p>
<article>
<h1>{esc(p["title"])}</h1>
<p class="meta">By Certified Karma team · {label} <time datetime="{esc(shown)}">{nice_date(shown)}</time></p>
<section class="answer" aria-label="Short answer"><p class="lbl0">Short answer</p><p>{answer}</p></section>
{qs_html}
{try_box(slug)}
<div class="prose">
{body}
</div>
{try_box(slug)}
<p class="orig">Originally published on <a href="{esc(p["canonical"])}">{esc(p["home"])}</a>. Read the original at <a href="{esc(p["canonical"])}">{esc(p["canonical"])}</a>.</p>
</article>
<footer><a href="../">All RedCopilot guides</a> · RedCopilot is made by Certified Karma and is not affiliated with Reddit. Content © Certified Karma.</footer>
</main>
</body>
</html>
"""
    return out


def index_page(posts) -> str:
    out = head("RedCopilot guides: live Reddit data in Claude, ChatGPT and Cursor",
               "Guides and comparisons from RedCopilot by Certified Karma: Reddit MCP servers, Reddit research with AI, subreddit rules and more.",
               f"{PAGES}/", "website", f"{PAGES}/")
    items = "".join(
        f'<li><a href="{esc(p["slug"])}/">{esc(p["title"])}</a><p>{esc(p["description"])}</p>'
        f'<small>{nice_date(p["updated"] or p["date"])} · <a href="{esc(p["canonical"])}">Original</a></small></li>'
        for p in posts)
    out += f"""<h1>RedCopilot and Certified Karma guides</h1>
<p><a href="{RC}/?utm_source=github&amp;utm_medium=pages&amp;utm_campaign=index">RedCopilot</a> is an AI chat and hosted MCP server for live Reddit marketing data, made by Certified Karma. Ask what people on Reddit are talking about, which subreddits fit your product, and what their rules say, right inside Claude, ChatGPT and Cursor.</p>
{try_box("index")}
<p>Browse RedCopilot guides by type: {type_links()}</p>
<h2>All guides ({len(posts)})</h2>
<p>Every guide from the <a href="https://certifiedkarma.com/blog/">Certified Karma blog</a>, with RedCopilot guides for Reddit research and marketing.</p>
<ul class="list">{items}</ul>
<footer>Each guide is a copy of the original. The original page is the main version. RedCopilot is made by Certified Karma and is not affiliated with Reddit. Content © Certified Karma. <a href="https://github.com/certifiedkarma/redcopilot">Source on GitHub</a>.</footer>
</main>
</body>
</html>
"""
    return out


TYPES = {"how-to": "How-to guides", "list": "Best-of lists", "comparison": "Comparisons",
         "alternative": "Alternatives", "explainer": "Explainers", "question": "Questions answered"}


def type_links(prefix="") -> str:
    return " · ".join(f'<a href="{prefix}type/{k}/">{v}</a>' for k, v in TYPES.items())


def type_page(kind, posts) -> str:
    name = TYPES[kind]
    out = head(f"RedCopilot {name.lower()}: Reddit marketing and research",
               f"All RedCopilot {name.lower()} on Reddit marketing, Reddit research and Reddit MCP servers, from the Certified Karma team.",
               f"{RC}/blog/type/{kind}/", "website", f"{PAGES}/type/{kind}/")
    items = "".join(
        f'<li><a href="../../{esc(p["slug"])}/">{esc(p["title"])}</a><p>{esc(p["description"])}</p>'
        f'<small>{nice_date(p["updated"] or p["date"])} · <a href="{esc(p["canonical"])}">Original</a></small></li>'
        for p in posts)
    out += f"""<p class="top"><a href="../../">All guides</a></p>
<h1>RedCopilot {esc(name.lower())} ({len(posts)})</h1>
<p>Browse by type: {type_links("../../")}</p>
{try_box("type-" + kind)}
<ul class="list">{items}</ul>
<footer>Each guide is a copy of the original on <a href="{RC}/blog/type/{kind}/">redcopilot.certifiedkarma.com</a>. RedCopilot is made by Certified Karma and is not affiliated with Reddit. Content © Certified Karma.</footer>
</main>
</body>
</html>
"""
    return out


def readme_list(posts) -> str:
    lines = [f'- **[{p["title"]}]({PAGES}/{p["slug"]}/)**: {p["description"]} ([original]({p["canonical"]}))'
             for p in posts]
    return "\n".join(lines)


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 scripts/sync.py /path/to/certifiedkarma-web")
    src = Path(sys.argv[1]).expanduser().resolve()
    b = load_builder(src)
    posts = {p["slug"]: p for p in ck_posts(src, b)}
    for p in rc_posts(src):
        posts[p["slug"]] = p
    posts = sorted(posts.values(), key=lambda p: (p["updated"] or p["date"], p["date"], p["title"]), reverse=True)

    # Fresh docs/ each run, so removed posts disappear too
    if DOCS.exists():
        for f in sorted(DOCS.rglob("*"), reverse=True):
            if not re.fullmatch(r"[0-9a-f]{32}\.txt|google[0-9a-f]+\.html", f.name):
                f.unlink() if f.is_file() else (f.rmdir() if not any(f.iterdir()) else None)
    DOCS.mkdir(exist_ok=True)
    for p in posts:
        d = DOCS / p["slug"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(b.no_em_dashes(page(p, b)))
    (DOCS / "index.html").write_text(b.no_em_dashes(index_page(posts)))
    type_urls = []
    for kind in TYPES:
        group = [p for p in posts if p.get("type") == kind]
        if group:
            (DOCS / "type" / kind).mkdir(parents=True, exist_ok=True)
            (DOCS / "type" / kind / "index.html").write_text(b.no_em_dashes(type_page(kind, group)))
            type_urls.append(f"{PAGES}/type/{kind}/")
    (DOCS / ".nojekyll").write_text("")
    (DOCS / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {PAGES}/sitemap.xml\n")
    today = max([(p["updated"] or p["date"])[:10] for p in posts] or [date.today().isoformat()])
    urls = [f"  <url><loc>{u}</loc><lastmod>{today}</lastmod></url>" for u in [f"{PAGES}/"] + type_urls] + [
        f"  <url><loc>{PAGES}/{p['slug']}/</loc><lastmod>{(p['updated'] or p['date'])[:10]}</lastmod></url>" for p in posts]
    (DOCS / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                                      '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                                      + "\n".join(urls) + "\n</urlset>\n")

    text = README.read_text()
    if START in text and END in text:
        pre, rest = text.split(START, 1)
        post = rest.split(END, 1)[1]
        text = f"{pre}{START}\n{readme_list(posts)}\n{END}{post}"
        README.write_text(b.no_em_dashes(text))
    print(f"  {len(posts)} guides written to docs/")


if __name__ == "__main__":
    main()
