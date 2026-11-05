"""Pre-deploy article verification — refuses to declare done if rules are broken.

These are the exact rules from MEMORY.md that I broke on the Sacha+Brandon
article. This script checks them mechanically. If any check fails, it prints
a clear error and exits non-zero, so the deploy MUST be aborted.

Usage:
  python3 verify-article.py <path-to-article.html>
  python3 verify-article.py articles/sacha-brandons-wedding.html
"""
import re
import sys
from pathlib import Path

if len(sys.argv) < 2:
    print("Usage: python3 verify-article.py <path-to-article.html>")
    sys.exit(2)

ARTICLE = Path(sys.argv[1])
REPO = ARTICLE.parent.parent  # articles/foo.html -> repo root
if not ARTICLE.exists():
    print(f"FAIL: article not found: {ARTICLE}")
    sys.exit(2)

text = ARTICLE.read_text()
failures = []


def fail(rule, msg):
    failures.append(f"  Rule {rule}: {msg}")


def get_orient(fn):
    p = REPO / "photos/web" / fn
    if not p.exists():
        return None
    from PIL import Image
    img = Image.open(p)
    w, h = img.size
    if h > w: return "P"
    if w > h: return "L"
    return "S"


# === Rule 1: no triptychs ===
n_triptychs = len(re.findall(r'<div class="article-photo-triptych">', text))
if n_triptychs > 0:
    fail(1, f"found {n_triptychs} triptych block(s) — triptychs are not allowed (use singles + pairs only)")


# === Rule 2: layout is singles + pairs only, no L+L adjacency ===
# (Two consecutive L singles is FINE — L photos must be solo. The "no L+L
#  adjacency" rule means "don't pair two L photos", not "don't have L singles
#  next to each other". Joe+Annie has 80 L singles in a row and is correct.)
singles = re.findall(
    r'<figure class="article-photo article-photo-full">\s*<img src="\.\./photos/web/([^"]+)"',
    text
)
pairs_blocks = re.findall(
    r'<div class="article-photo-pair">(.*?)</div>',
    text, re.DOTALL
)
pair_imgs = []
for p in pairs_blocks:
    imgs = re.findall(r'photos/web/([^"]+)', p)
    pair_imgs.append(imgs)

# Only check pairs (not singles)
for pair in pair_imgs:
    for fn in pair:
        o = get_orient(fn)
        if o is None:
            fail(2, f"can't read orientation for {fn}")
            continue
        if o == "L":
            fail(2, f"pair contains L photo {fn} — L photos must be solo only")


# === Rule 3: no date in article-meta ===
m = re.search(r'<p class="article-meta">([^<]+)</p>', text)
meta_text = m.group(1).strip() if m else None
if meta_text:
    has_date = bool(re.search(r'(January|February|March|April|May|June|July|August|September|October|November|December|\d{4})', meta_text))
    if has_date:
        fail(3, f"article-meta contains a date: '{meta_text}' — dates must not appear in article-meta")


# === Rule 4: hero at position #1 (first <img> after the lead) ===
# The intent is POSITIONAL: the first photo after the lead must be the
# article's hero. Testing the filename for "hero" only works for the 8
# articles whose hero file carries a -hero suffix, and false-fails on the
# 2 legacy ones (brennan-ade, joe-annie) whose hero uses a plain
# filename. So compare by IDENTITY against the blog card image, and fall
# back to the filename heuristic only when there is no card image.
lead_end = text.find('</p>', text.find('class="article-lead"'))
first_img_m = re.search(r'<img src="\.\./photos/web/([^"]+)"', text[lead_end:])
first_img = first_img_m.group(1) if first_img_m else None
card_img_name = None
_blog_f = REPO / "blog.html"
if _blog_f.exists():
    _bm = re.search(
        rf'<a href="articles/{re.escape(ARTICLE.stem)}(?:\.html)?"[^>]*>.*?<img src="([^"]+)"',
        _blog_f.read_text(), re.DOTALL)
    if _bm:
        card_img_name = _bm.group(1).rsplit("/", 1)[-1]
if first_img:
    if card_img_name:
        if first_img.rsplit("/", 1)[-1] != card_img_name:
            fail(4, f"first photo after lead is '{first_img}' but the blog card's hero is "
                    f"'{card_img_name}' - hero must be position #1")
    elif "hero" not in first_img.lower():
        fail(4, f"first photo after lead is '{first_img}', not a hero file - hero must be position #1")


# === Rule 5: no duplicate hero in body (exactly 1 hero occurrence) ===
all_imgs = re.findall(r'photos/web/([^"]+)', text)
hero_in_body = [f for f in all_imgs if "hero" in f.lower()]
if len(hero_in_body) > 1:
    fail(5, f"hero file appears {len(hero_in_body)} times in the body (should be exactly 1 at position #1): {hero_in_body}")


# === Rule 6: blog card exists in blog.html with a real image path ===
# Accept BOTH href conventions. The repo currently links 4 cards as
# "articles/<slug>.html" and 6 as "articles/<slug>"; both resolve live
# (Cloudflare serves the .html file for the extensionless path), so matching
# only one form flagged 6 correctly-linked articles as violations. The
# intent of the rule is unchanged: a card must point at THIS article and
# carry a real photos/web image.
blog = (REPO / "blog.html").read_text() if (REPO / "blog.html").exists() else ""
stem = re.escape(ARTICLE.stem)
card_m = re.search(
    rf'<a href="articles/{stem}(?:\.html)?"[^>]*>.*?<img src="([^"]+)"',
    blog, re.DOTALL
)
if not card_m:
    fail(6, f"no blog card found for articles/{ARTICLE.name} in blog.html")
else:
    card_img = card_m.group(1)
    if not card_img.startswith("photos/web/"):
        fail(6, f"blog card image path is wrong: '{card_img}' (should start with photos/web/)")


# === Rule 7: header fix style block is present ===
if "HEADER FIX" not in text and ".site-header { background: rgba(255, 255, 255" not in text:
    fail(7, "header fix style block is missing in <head> — the site header will be transparent over the article body")


# === Rule 8: article-meta city is mentioned in the title or lead ===
if meta_text:
    # Extract city as the part before the first comma
    city = meta_text.split(',')[0].strip()
    title_m = re.search(r'<title>([^<]+)</title>', text)
    lead_m = re.search(r'class="article-lead">([^<]+)', text)
    haystack = (title_m.group(1) if title_m else "") + " " + (lead_m.group(1) if lead_m else "")
    if city and city not in haystack:
        fail(8, f"article-meta city '{city}' is not mentioned in the title or lead — likely a location mismatch (story is about somewhere else)")


# === Report ===
if failures:
    print(f"\n❌ ARTICLE VERIFICATION FAILED: {ARTICLE.name}")
    print(f"   {len(failures)} rule violation(s):\n")
    for f in failures:
        print(f)
    print(f"\n→ Fix the violations above before declaring the article done.")
    sys.exit(1)
else:
    print(f"✅ ARTICLE VERIFICATION PASSED: {ARTICLE.name}")
    print(f"   {len(singles)} singles, {len(pair_imgs)} pairs, 0 triptychs")
    print(f"   {len(singles) + sum(len(p) for p in pair_imgs)} total photos")
    print(f"   hero at #1: {first_img}")
    print(f"   article-meta: {meta_text}")
    sys.exit(0)
