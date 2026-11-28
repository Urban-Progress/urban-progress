# Urban Progress archive

A static archive of *Urban Progress*. Plain HTML and CSS. No JavaScript, no tracking, no third-party requests.

## Build

Needs Python 3.9 or later. Nothing to install.

```
python3 build.py
```

The site is written to `dist/`. To look at it locally:

```
cd dist && python3 -m http.server 8000
```

Then open http://localhost:8000.

## Where things live

| Path | What it is |
| --- | --- |
| `content/articles.csv` | Webflow export of the Articles collection (title, dek, body) |
| `content/authors.csv` | Webflow export of the Authors collection (names, bios) |
| `content/issues.csv` | Webflow export of the Blog Categories collection (issue names) |
| `content/site.json` | Site title, base URL, issue dates and the order of articles in each issue |
| `content/about.html` | Text of the About page |
| `content/images.json` | Optional. Alt text for images, by file name: `{"file.jpg": "Description"}` |
| `assets/` | CSS, fonts (DM Sans, SIL Open Font License), images, icons. Copied as is. |
| `tools/fetch_images.py` | One-time helper used to copy images out of the Webflow CDN |

## Common changes

- **Fix a typo in an article:** edit the text in `content/articles.csv`, then build.
- **Change article order:** reorder the slugs in `content/site.json`.
- **Add an issue:** add rows to the CSV files, add the issue to `site.json`, then build. The build stops with a message if an article is missing from `site.json` or is filed under the wrong issue.

## Covers

Each article shows a small cover at the top. The cover is the file
`assets/covers/<article-slug>.jpg` (or `.png`). To add or change one, put the
image there with the article's slug as its name and build. An article with no
cover file shows no cover. Images about 720 px wide are enough.

## Hosting (GitHub Pages, domain at GoDaddy)

The workflow in `.github/workflows/deploy.yml` builds the site and publishes it
every time you push to `main`.

1. Create a repository on GitHub and push this folder to it (branch `main`).
2. In the repository: **Settings → Pages → Build and deployment → Source:
   GitHub Actions**.
3. Open the **Actions** tab and wait for "Deploy site" to finish. The site is
   now live at `https://<user>.github.io/<repo>/`.
4. Verify the domain first: your GitHub profile **Settings → Pages → Add a
   domain**. GitHub gives you a TXT record to add at GoDaddy.
5. In the repository: **Settings → Pages → Custom domain**, enter
   `urban-progress.com`, then **Save**.
6. At GoDaddy, **Domain → DNS**. Delete the old Webflow A and CNAME records,
   then add:

   | Type | Name | Value |
   | --- | --- | --- |
   | A | @ | 185.199.108.153 |
   | A | @ | 185.199.109.153 |
   | A | @ | 185.199.110.153 |
   | A | @ | 185.199.111.153 |
   | AAAA | @ | 2606:50c0:8000::153 |
   | AAAA | @ | 2606:50c0:8001::153 |
   | AAAA | @ | 2606:50c0:8002::153 |
   | AAAA | @ | 2606:50c0:8003::153 |
   | CNAME | www | `<user>.github.io` |

7. When GitHub shows the DNS check as passed, tick **Enforce HTTPS**.

Article addresses are the same as on the Webflow site (`/articles/<slug>`), so
existing links keep working. Old issue addresses (`/blog-categories/...`)
forward to the Issues list.

GitHub Pages does not read `dist/_headers` or `dist/_redirects`. They do no
harm, and they work if you ever move the site to Cloudflare Pages. The
security policy is also set inside every page, so it applies on GitHub too.
