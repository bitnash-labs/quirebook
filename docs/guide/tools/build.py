"""Builds the guide: src/*.md -> site/*.html (00 becomes index.html), with style.css and img/.

    uv run -q --with markdown python docs/guide/tools/build.py

The chapters link images as ../img/... and each other as NN-name.md, so they also work on GitHub;
the site gets its own copy of the images and .html links.
"""
import html
import re
import shutil
from pathlib import Path

import markdown

GUIDE = Path(__file__).resolve().parent.parent
SITE = GUIDE / "site"
BRAND = "Quirebook guide"
FOOT = "Screenshots from the sandbox · <code>docs/guide/tools/serve_demo.sh</code> to try it"


def out_name(p: Path) -> str:
    return "index.html" if p.stem.startswith("00") else p.stem + ".html"


def read_pages() -> list[dict]:
    pages = []
    for p in sorted((GUIDE / "src").glob("*.md")):
        md = markdown.Markdown(extensions=["tables", "fenced_code", "toc", "attr_list"],
                               extension_configs={"toc": {"toc_depth": "2-2"}})
        text = p.read_text()
        body = md.convert(text).replace('src="../img/', 'src="img/')
        # chapters link each other as .md (so they work on GitHub); the site has .html pages
        body = re.sub(r'href="(\d\d-[a-z-]+)\.md(#[^"]*)?"',
                      lambda m: f'href="{"index" if m[1].startswith("00") else m[1]}.html{m[2] or ""}"', body)
        title = re.search(r"^# (.+)$", text, re.M).group(1)
        # images become figures with a caption, clickable to full size
        body = re.sub(r'<p><img alt="([^"]*)" src="([^"]+)" ?/?></p>',
                      lambda m: f'<figure><a href="{m[2]}" target="_blank"><img src="{m[2]}" alt="{m[1]}" loading="lazy"></a>'
                                f'<figcaption>{m[1]}</figcaption></figure>', body)
        body = body.replace("<table>", '<div class="table"><table>').replace("</table>", "</table></div>")
        pages.append({"file": out_name(p), "title": title, "body": body, "num": p.stem[:2],
                      "sections": [(t["id"], t["name"]) for t in md.toc_tokens]})
    return pages


def main():
    pages = read_pages()
    if SITE.exists():
        shutil.rmtree(SITE)
    shutil.copytree(GUIDE / "img", SITE / "img")
    shutil.copy(GUIDE / "style.css", SITE / "style.css")
    for i, pg in enumerate(pages):
        nav = []
        for q in pages:
            cur = q is pg
            nav.append(f'<li class="{"cur" if cur else ""}"><a href="{q["file"]}"><span class="n">{q["num"]}</span>'
                       f'{html.escape(q["title"])}</a>')
            if cur and q["sections"]:
                nav.append("<ul>" + "".join(f'<li><a href="#{a}">{html.escape(t)}</a></li>'
                                            for a, t in q["sections"]) + "</ul>")
            nav.append("</li>")
        prev = pages[i - 1] if i else None
        nxt = pages[i + 1] if i + 1 < len(pages) else None
        pager = '<nav class="pager">' + \
            (f'<a class="prev" href="{prev["file"]}">← {html.escape(prev["title"])}</a>' if prev else "<span></span>") + \
            (f'<a class="next" href="{nxt["file"]}">{html.escape(nxt["title"])} →</a>' if nxt else "<span></span>") + "</nav>"
        (SITE / pg["file"]).write_text(f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(pg["title"])} · {BRAND}</title>
<link rel="stylesheet" href="style.css"></head>
<body>
<aside><a class="brand" href="index.html">{BRAND}</a>
<ol class="chapters">{"".join(nav)}</ol>
<p class="foot">{FOOT}</p></aside>
<main><article>{pg["body"]}</article>{pager}</main>
</body></html>
""")
    print(f"{len(pages)} pages in {SITE}")


if __name__ == "__main__":
    main()
