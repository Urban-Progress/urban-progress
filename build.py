#!/usr/bin/env python3
"""Build the Urban Progress archive into ./dist.

Needs only Python 3.9 or later. No packages to install.

    python3 build.py

Inputs (in ./content):
    articles.csv   Webflow export of the Articles collection
    authors.csv    Webflow export of the Authors collection
    issues.csv     Webflow export of the Blog Categories collection
    site.json      site settings, issue dates and article order
    about.html     text of the About page

Static files (in ./assets) are copied as they are.
"""
import csv
import datetime as dt
import html
import json
import os
import re
import shutil
import struct
import sys
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.abspath(__file__))
CONTENT = os.path.join(ROOT, "content")
ASSETS = os.path.join(ROOT, "assets")
DIST = os.path.join(ROOT, "dist")

csv.field_size_limit(sys.maxsize)
esc = html.escape

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

def read_csv(name):
    with open(os.path.join(CONTENT, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def month_label(yyyy_mm):
    y, m = yyyy_mm.split("-")[:2]
    return f"{MONTHS[int(m) - 1]} {y}"


def text_of(fragment):
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def load():
    site = json.load(open(os.path.join(CONTENT, "site.json"), encoding="utf-8"))
    authors = {a["Slug"]: a for a in read_csv("authors.csv")}
    cats = {c["Slug"]: c for c in read_csv("issues.csv")}
    articles = {a["Slug"]: a for a in read_csv("articles.csv")
                if a["Archived"] != "true"}

    issues = []
    placed = set()
    for cfg in site["issues"]:
        cat = cats[cfg["slug"]]
        name = cat["Name"].strip()
        m = re.match(r"Issue\s+(\d+)\s*:?\s*(.*)", name)
        number, theme = (m.group(1), m.group(2).strip()) if m else (name, "")
        issue = {
            "slug": cfg["slug"], "number": number, "theme": theme,
            "date": month_label(cfg["date"]), "articles": [],
            "join_split_paragraphs": cfg.get("join_split_paragraphs", False),
        }
        for i, slug in enumerate(cfg["articles"], 1):
            if slug not in articles:
                sys.exit(f"site.json lists '{slug}', which is not in articles.csv")
            a = articles[slug]
            if a["Category"] != cfg["slug"]:
                sys.exit(f"'{slug}' is filed under {a['Category']} in Webflow, "
                         f"but site.json puts it in {cfg['slug']}")
            placed.add(slug)
            author = authors.get(a["Author"], {})
            issue["articles"].append({
                "slug": slug,
                "no": f"{number}.{i}",
                "title": clean_inline(a["Name"]),
                "dek": clean_inline(a["Short Info"]),
                "author_slug": a["Author"],
                "author": author.get("Name", ""),
                "bio": author.get("Author Overview", ""),
                "body_html": a["News Details"],
                # The cover is assets/covers/<slug>.jpg (see README).
                # A main image that differs from the cover is kept as the
                # first figure of the article.
                "lead_image": (a["Main Image"]
                               if a["Main Image"] and a["Main Image"] != a["Thumb Image"]
                               else ""),
                "issue": issue,
            })
        issues.append(issue)

    missing = sorted(set(articles) - placed)
    if missing:
        sys.exit("These articles are not in site.json: " + ", ".join(missing))
    return site, issues


def clean_inline(s):
    s = s.replace("​", "").replace("‍", "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


# --------------------------------------------------------------------------
# Images
# --------------------------------------------------------------------------

def find_local_image(url):
    """Map a Webflow CDN URL to the copy in assets/img (by Webflow file id)."""
    name = url.rsplit("/", 1)[-1]
    file_id = name.split("_", 1)[0]
    for f in sorted(os.listdir(os.path.join(ASSETS, "img"))):
        if f.startswith(file_id + "-") or os.path.splitext(f)[0] == file_id:
            return "assets/img/" + f
    sys.exit(f"No local copy of image {url}. Run tools/fetch_images.py.")


def image_size(path):
    """Width and height of a PNG or JPEG, read from its header."""
    with open(os.path.join(ROOT, path), "rb") as f:
        data = f.read(64 * 1024)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    return None


def cover_for(slug):
    """assets/covers/<slug>.jpg (or .png), if there is one."""
    for ext in (".jpg", ".png"):
        path = f"assets/covers/{slug}{ext}"
        if os.path.exists(os.path.join(ROOT, path)):
            return path
    return None


ALT_TEXT = {}  # filled from content/images.json


def img_tag(src, prefix, alt="", eager=False):
    size = image_size(src)
    dims = f' width="{size[0]}" height="{size[1]}"' if size else ""
    loading = "" if eager else ' loading="lazy"'
    return (f'<img src="{prefix}{src}" alt="{esc(alt)}"{dims}'
            f'{loading} decoding="async">')


# --------------------------------------------------------------------------
# Article body clean-up
# --------------------------------------------------------------------------

ALLOWED = {
    "p", "h2", "h3", "h4", "strong", "em", "a", "ul", "ol", "li",
    "blockquote", "figure", "figcaption", "img", "sup", "sub", "br",
}
RENAME = {"h1": "h2", "h5": "h4", "h6": "h4", "b": "strong", "i": "em"}
VOID = {"img", "br"}


class Sanitizer(HTMLParser):
    """Keep a short list of tags and attributes. Drop everything else."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        tag = RENAME.get(tag, tag)
        attrs = dict(attrs)
        if tag not in ALLOWED:
            self.stack.append(None)
            return
        if tag == "a":
            href = (attrs.get("href") or "").strip()
            if not re.match(r"^(https?:|mailto:|#)", href):
                self.stack.append(None)
                return
            rel = ' rel="noopener noreferrer"' if href.startswith("http") else ""
            self.out.append(f'<a href="{esc(href)}"{rel}>')
        elif tag == "img":
            src = attrs.get("src") or ""
            if "website-files.com" in src:
                self.out.append(f"\x00IMG{src}\x00")
            return
        else:
            self.out.append(f"<{tag}>")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        tag = RENAME.get(tag, tag)
        if tag not in VOID and self.stack:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = RENAME.get(tag, tag)
        if tag in VOID or not self.stack:
            return
        top = self.stack.pop()
        if top:
            self.out.append(f"</{top}>")

    def handle_data(self, data):
        self.out.append(esc(data, quote=False))


BLOCK_RE = re.compile(r"<(p|h2|h3|h4|ul|ol|figure|blockquote)>(.*?)</\1>", re.S)
TERMINAL = tuple('.!?:;"”’)…')


def split_blocks(s):
    return [(m.group(1), m.group(2)) for m in BLOCK_RE.finditer(s)]


def render_body(article, prefix):
    p = Sanitizer()
    p.feed(article["body_html"])
    p.close()
    s = "".join(p.out)
    s = s.replace("​", "").replace("‍", "").replace("\xa0", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"<(strong|em)>\s*</\1>", "", s)
    s = re.sub(r"<li>\s+", "<li>", s)

    blocks = []
    for tag, inner in split_blocks(s):
        inner = inner.strip()
        if not text_of(inner) and "\x00IMG" not in inner:
            continue
        blocks.append([tag, inner])

    # The issue 3 text came from a print layout: some paragraphs were split
    # at column breaks, in the middle of a sentence. Join those back up.
    merged = []
    for tag, inner in blocks:
        if (article["issue"]["join_split_paragraphs"]
                and merged and tag == "p" and merged[-1][0] == "p"
                and not text_of(merged[-1][1]).endswith(TERMINAL)
                and not merged[-1][1].startswith("<strong>")
                and not text_of(merged[-1][1]).startswith("Footnotes")):
            merged[-1][1] = merged[-1][1].rstrip() + " " + inner
        else:
            merged.append([tag, inner])
    blocks = merged

    # Footnotes written as plain paragraphs at the end -> a numbered list.
    notes = []
    for i, (tag, inner) in enumerate(blocks):
        if tag == "p" and text_of(inner).startswith("Footnotes"):
            rest = re.sub(r"^\s*Footnotes:?\s*(<br>)*", "", inner)
            parts = [x for x in re.split(r"(?:<br>\s*)+", rest)]
            parts += [b[1] for b in blocks[i + 1:]]
            for part in parts:
                m = re.match(r"\s*(\d+)\s+(.*)", part, re.S)
                if m:
                    notes.append((m.group(1), m.group(2).strip()))
            blocks = blocks[:i]
            break

    out = []
    first_para = True
    for tag, inner in blocks:
        if tag == "p":
            # Print-style capital lead-in ("IN THE AFTERMATH of ...").
            m = re.match(r"((?:[A-Z0-9][A-Z0-9’'\-.,]*\s+){2,})(?=\S)", inner)
            if m and sum(c.isalpha() for c in m.group(1)) >= 6:
                caps = m.group(1).rstrip()
                inner = f'<span class="lead-in">{caps}</span> ' + inner[m.end():]
            first_para = False
        if tag == "figure" or (tag == "p" and inner.startswith("\x00IMG")
                               and inner.endswith("\x00")):
            for src in re.findall(r"\x00IMG(.*?)\x00", inner):
                local = find_local_image(src)
                cap = text_of(re.sub(r"\x00IMG.*?\x00", "", inner))
                cap_html = f"<figcaption>{esc(cap)}</figcaption>" if cap else ""
                out.append(f'<figure>{img_tag(local, prefix, ALT_TEXT.get(os.path.basename(local), ""))}'
                           f"{cap_html}</figure>")
            continue
        inner = re.sub(r"\x00IMG.*?\x00", "", inner)
        if notes and tag in ("p", "li"):
            inner = re.sub(
                r"<sup>(\d+)</sup>",
                r'<sup id="ref-\1"><a href="#note-\1" aria-label="Note \1">\1</a></sup>',
                inner)
        out.append(f"<{tag}>{inner}</{tag}>")

    # The printed issues close each piece with "UP". Use one end mark for all.
    for i in range(len(out) - 1, -1, -1):
        if out[i].startswith("<p>"):
            body = re.sub(r"\s*\bUP\s*</p>$", "</p>", out[i])
            out[i] = '<p class="end">' + body[3:]
            break

    notes_html = ""
    if notes:
        items = "".join(
            f'<li id="note-{n}">{t} <a href="#ref-{n}" class="back" '
            f'aria-label="Back to text">↩</a></li>' for n, t in notes)
        notes_html = (f'<section class="notes" aria-labelledby="notes-h">'
                      f'<h2 id="notes-h">Notes</h2><ol>{items}</ol></section>')
    return "\n".join(out), notes_html


# --------------------------------------------------------------------------
# Page templates
# --------------------------------------------------------------------------

CSP = ("default-src 'none'; style-src 'self'; img-src 'self'; font-src 'self'; "
       "base-uri 'none'; form-action 'none'")


def page(site, *, title, description, path, prefix, body, current="",
         og_type="website", og_image=""):
    full_title = title if title == site["title"] else f"{title} · {site['title']}"
    canonical = site["base_url"].rstrip("/") + "/" + path
    og_img = (f'\n<meta property="og:image" content="{esc(site["base_url"].rstrip("/") + "/" + og_image)}">'
              if og_image else "")
    def nav_link(href, label, key):
        cur = ' aria-current="page"' if key == current else ""
        return f'<a href="{prefix}{href}"{cur}>{label}</a>'
    return f"""<!doctype html>
<html lang="{site['language']}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="strict-origin-when-cross-origin">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:site_name" content="{esc(site['title'])}">
<meta property="og:type" content="{og_type}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}">{og_img}
<meta name="theme-color" content="#f6f3ee">
<link rel="icon" href="{prefix}assets/favicon.ico" sizes="any">
<link rel="icon" href="{prefix}assets/favicon-32.png" type="image/png">
<link rel="apple-touch-icon" href="{prefix}assets/apple-touch-icon.png">
<link rel="preload" href="{prefix}assets/fonts/dmsans-normal-latin.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{prefix}assets/style.css">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="site-header">
  <div class="bar">
    <a class="wordmark" href="{prefix}index.html">{esc(site['title'])}</a>
    <nav aria-label="Main">
      {nav_link('index.html', 'Issues', 'issues')}
      {nav_link('about.html', 'About', 'about')}
    </nav>
  </div>
</header>
<main id="main">
{body}
</main>
<footer class="site-footer">
  <p>{esc(site['title'])} · {esc(site.get('footer_years', ''))}</p>
</footer>
</body>
</html>
"""


def ordered_issues(site, issues):
    return list(reversed(issues)) if site.get("issues_newest_first") else issues


def issue_label(issue, sep=" · "):
    return f"Issue {issue['number']}" + (f"{sep}{issue['theme']}" if issue["theme"] else "")


def render_index(site, issues):
    parts = [f'<p class="intro">{esc(site["description"])}</p>']
    for issue in ordered_issues(site, issues):
        rows = []
        for a in issue["articles"]:
            author = "" if a["author_slug"] == "urban-progress" else esc(a["author"])
            rows.append(
                f'<li><a href="articles/{a["slug"]}.html">'
                f'<span class="no">{a["no"]}</span>'
                f'<span class="title">{esc(a["title"])}</span>'
                f'<span class="author">{author}</span></a></li>')
        theme = f'<span class="theme">{esc(issue["theme"])}</span>' if issue["theme"] else ""
        parts.append(
            f'<section class="issue" id="{issue["slug"]}" aria-labelledby="{issue["slug"]}-h">\n'
            f'<h2 class="issue-head" id="{issue["slug"]}-h">'
            f'<span class="issue-no">Issue {issue["number"]}</span>{theme}'
            f'<span class="issue-date">{issue["date"]}</span></h2>\n'
            f'<ol class="toc">\n' + "\n".join(rows) + "\n</ol>\n</section>")
    return "\n".join(parts)


def render_article(site, a, prev_a, next_a):
    prefix = "../"
    body, notes = render_body(a, prefix)
    issue = a["issue"]

    first_text = text_of(BLOCK_RE.search(body).group(2)) if BLOCK_RE.search(body) else ""
    dek = a["dek"]
    show_dek = dek and not first_text.startswith(dek.rstrip(".…").strip()[:60])

    byline = ""
    if a["author_slug"] != "urban-progress":
        byline = f'By {esc(a["author"])} · '
    cover_path = cover_for(a["slug"])
    cover = ""
    if cover_path:
        cover = (f'<figure class="cover">'
                 f'{img_tag(cover_path, prefix, "", eager=True)}</figure>')
    if a["lead_image"]:
        lead = find_local_image(a["lead_image"])
        body = (f'<figure>{img_tag(lead, prefix, ALT_TEXT.get(os.path.basename(lead), ""))}'
                f'</figure>\n' + body)
    bio = ""
    if a["bio"] and a["author_slug"] != "urban-progress":
        bio = f'<aside class="bio" aria-label="About the author">{a["bio"]}</aside>'

    def pager_link(x, rel, label):
        if not x:
            return "<span></span>"
        return (f'<a href="{x["slug"]}.html" rel="{rel}" class="{rel}">'
                f'<span class="label">{label} · {x["no"]}</span>'
                f'<span class="t">{esc(x["title"])}</span></a>')

    body_html = f"""<article class="article">
<header class="article-head">
  {cover}
  <p class="kicker"><a href="{prefix}index.html#{issue['slug']}">{esc(issue_label(issue))}</a></p>
  <h1>{esc(a['title'])}</h1>
  {f'<p class="dek">{esc(dek)}</p>' if show_dek else ''}
  <p class="byline">{byline}{issue['date']}</p>
</header>
<div class="prose">
{body}
</div>
{notes}
{bio}
</article>
<nav class="pager" aria-label="More articles">
  {pager_link(prev_a, 'prev', 'Previous')}
  {pager_link(next_a, 'next', 'Next')}
</nav>"""
    og_image = cover_path or ""
    return page(site, title=a["title"], description=dek or site["description"],
                path=f"articles/{a['slug']}", prefix=prefix, body=body_html,
                current="", og_type="article", og_image=og_image)


def render_about(site, issues):
    text = open(os.path.join(CONTENT, "about.html"), encoding="utf-8").read()
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()

    issue_rows = "".join(
        f'<li><a href="index.html#{i["slug"]}">{esc(issue_label(i, ": "))}</a>'
        f' <span class="muted">{i["date"]}</span></li>' for i in issues)

    by_author = {}
    for i in issues:
        for a in i["articles"]:
            if a["author_slug"] != "urban-progress":
                by_author.setdefault(a["author"], []).append(a)
    def surname(n):
        return (n.split()[-1].lower(), n.lower())
    people = []
    for name in sorted(by_author, key=surname):
        links = "; ".join(f'<a href="articles/{a["slug"]}.html">{esc(a["title"])}</a>'
                          for a in by_author[name])
        people.append(f"<li><span class=\"who\">{esc(name)}</span> {links}</li>")

    body = f"""<article class="about">
<h1>About</h1>
<div class="prose">
{text}
</div>
<section aria-labelledby="issues-h">
<h2 id="issues-h">Issues</h2>
<ul class="plain">{issue_rows}</ul>
</section>
<section aria-labelledby="contrib-h">
<h2 id="contrib-h">Contributors</h2>
<ul class="plain contributors">{''.join(people)}</ul>
</section>
</article>"""
    return page(site, title="About", description=site["description"],
                path="about", prefix="", body=body, current="about")


def render_404(site):
    body = """<article class="about">
<h1>Page not found</h1>
<div class="prose"><p>There is no page at this address. The <a href="/index.html">list of issues</a> has every article.</p></div>
</article>"""
    # Absolute links: a 404 page can be served at any depth.
    return page(site, title="Page not found", description=site["description"],
                path="404", prefix="/", body=body)


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------

def write(path, text):
    full = os.path.join(DIST, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main():
    site, issues = load()
    years = [i["date"].split()[-1] for i in issues]
    site["footer_years"] = f"Archive of issues, {min(years)}–{max(years)}"
    alt_file = os.path.join(CONTENT, "images.json")
    if os.path.exists(alt_file):
        ALT_TEXT.update(json.load(open(alt_file, encoding="utf-8")))
    if os.path.isdir(DIST):
        shutil.rmtree(DIST)
    shutil.copytree(ASSETS, os.path.join(DIST, "assets"))

    write("index.html", page(site, title=site["title"], description=site["description"],
                             path="", prefix="", body=render_index(site, issues),
                             current="issues"))
    write("about.html", render_about(site, issues))
    write("404.html", render_404(site))

    sequence = [a for i in issues for a in i["articles"]]
    for n, a in enumerate(sequence):
        prev_a = sequence[n - 1] if n > 0 else None
        next_a = sequence[n + 1] if n + 1 < len(sequence) else None
        write(f"articles/{a['slug']}.html", render_article(site, a, prev_a, next_a))

    base = site["base_url"].rstrip("/")
    today = dt.date.today().isoformat()
    urls = [f"{base}/", f"{base}/about"] + [f"{base}/articles/{a['slug']}" for a in sequence]
    write("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n'
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          + "".join(f"<url><loc>{u}</loc><lastmod>{today}</lastmod></url>\n" for u in urls)
          + "</urlset>\n")
    write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n")

    # Cloudflare Pages reads these two files. Other hosts ignore them.
    write("_headers", f"""/*
  Content-Security-Policy: {CSP}; frame-ancestors 'none'
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: camera=(), microphone=(), geolocation=(), interest-cohort=()
  Cross-Origin-Opener-Policy: same-origin
  X-Frame-Options: DENY

/assets/fonts/*
  Cache-Control: public, max-age=31536000, immutable

/assets/img/*
  Cache-Control: public, max-age=2592000
""")
    redirects = ["# Old Webflow addresses"]
    for i in issues:
        redirects.append(f"/blog-categories/{i['slug']} /#{i['slug']} 301")
    write("_redirects", "\n".join(redirects) + "\n")
    # GitHub Pages cannot send redirects, so old issue addresses get a
    # small page that forwards to the right place on the Issues list.
    for i in issues:
        target = f"../index.html#{i['slug']}"
        write(f"blog-categories/{i['slug']}.html",
              f'<!doctype html><meta charset="utf-8">'
              f'<meta http-equiv="refresh" content="0; url={target}">'
              f'<link rel="canonical" href="{target}">'
              f'<title>Issue {i["number"]}</title>'
              f'<p><a href="{target}">Issue {i["number"]}</a></p>\n')
    write(".nojekyll", "")

    print(f"Built {len(sequence)} articles in {len(issues)} issues -> {DIST}")


if __name__ == "__main__":
    main()
