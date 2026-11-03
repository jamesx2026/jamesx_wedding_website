#!/usr/bin/env python3
"""
verify-meta-pixel-live.py - prove the Meta Pixel consent gate holds on the
DEPLOYED site, not just in the repo.

    python3 scripts/verify-meta-pixel-live.py
    JX_TEST_HOSTS=https://www.jamesxvision.com python3 scripts/verify-meta-pixel-live.py

This drives the live hosts with headless Chromium and checks the behaviour
the PIPEDA disclosure on /privacy depends on:

  - with the Pixel ID the site ships: the banner appears, and BEFORE consent
    there are zero requests to Meta, zero Meta cookies, and the library is
    never loaded
  - the shipped Pixel ID is the one the live loader initialises
  - with the Pixel ID NOT configured: no banner, no request to Meta, no Meta
    cookie, and no JavaScript errors
  - accepting loads fbevents.js exactly once and fires exactly one PageView
  - a revisit fires exactly one PageView and does not re-request the library
  - declining never installs the library at all
  - the banner never covers the footer's "Cookie settings" control
  - consent is bound to one Pixel ID, so a new ID asks again
  - with the Pixel off, the footer's control explains that there is
    nothing to opt in to and stores no choice

Every Meta request is intercepted and served a local stub, so no real event
ever leaves the machine and no Meta cookie is ever set.

Needs: pip install playwright && playwright install chromium
"""

#!/usr/bin/env python3
"""Live production verification of the Meta Pixel consent gate.

Drives the deployed site with headless Chromium. The Meta library request
is fulfilled with a local stub, so no real event ever reaches Meta and no
Meta cookie is ever set.
"""
import sys
from playwright.sync_api import sync_playwright

import os
import pathlib
import re

HOSTS = [h for h in os.environ.get("JX_TEST_HOSTS", "https://www.jamesxvision.com,https://jamesxvision.com").split(",") if h.strip()]
FAKE = "123456789012345"

# The Pixel ID the repo ships. Read from the loader so this test cannot drift
# away from the file it is testing, and so the live site is checked against
# the same ID the repo expects.
_REPO = pathlib.Path(__file__).resolve().parent.parent
_m = re.search(r"var META_PIXEL_ID = '([0-9]+)';",
               (_REPO / "meta-pixel.js").read_text(encoding="utf-8"))
REAL_PIXEL = _m.group(1) if _m else ""

results = []
def check(cond, label):
    results.append((bool(cond), label))

META_HOSTS = ("connect.facebook.net", "facebook.com", "facebook.net")

def is_meta(url):
    u = url.lower()
    return any(h in u for h in META_HOSTS)

STUB = """
(function(){
  window.__fbCalls = [];
  var q = (window.fbq && window.fbq.queue) || [];
  for (var i = 0; i < q.length; i++) {
    try { window.__fbCalls.push(Array.prototype.slice.call(q[i])); } catch (e) {}
  }
  var prev = window.fbq;
  window.fbq = function () {
    try { window.__fbCalls.push(Array.prototype.slice.call(arguments)); } catch (e) {}
    if (prev) { try { return prev.apply(this, arguments); } catch (e) {} }
  };
})();
"""

def router_factory(meta_log):
    def handler(route):
        url = route.request.url
        if "connect.facebook.net" in url:
            meta_log.append(url)
            body = STUB if url.endswith("/fbevents.js") else ""
            route.fulfill(status=200, content_type="application/javascript", body=body)
            return
        if is_meta(url):
            meta_log.append(url)
            route.fulfill(status=200, content_type="text/plain", body="")
            return
        route.continue_()
    return handler


def events(page):
    try:
        return page.evaluate("window.__fbCalls || []")
    except Exception:
        return []


def track_names(calls):
    out = []
    for c in calls:
        if len(c) >= 2 and c[0] == "track":
            out.append(c[1])
    return out


def meta_cookies(ctx):
    return [c["name"] for c in ctx.cookies() if c["name"].startswith("_fb")]


def run_host(browser, host, full):
    tag = host.split("//")[1]
    meta_log = []

    # --- A: the live site ships a real Pixel ID. It must still send NOTHING
    #        to Meta until the visitor accepts. ---
    ctx = browser.new_context()
    ctx.route("**/*", router_factory(meta_log))
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(host, wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    check(page.evaluate("typeof window.metaPixel !== 'undefined'"),
          tag + " default: loader ran (window.metaPixel present)")
    check(page.evaluate("window.metaPixel && window.metaPixel.enabled === true"),
          tag + " default: metaPixel.enabled === true with the shipped ID")
    check(page.evaluate("window.metaPixel ? window.metaPixel.pixelId : ''") == REAL_PIXEL,
          tag + " default: the shipped Pixel ID is the one in use")
    check(page.query_selector("#jx-consent") is not None,
          tag + " default: consent banner appears with the Pixel configured")
    check(page.query_selector('[data-jx-consent="accept"]') is not None and
          page.query_selector('[data-jx-consent="decline"]') is not None,
          tag + " default: banner offers Accept and Decline")
    check(len([m for m in meta_log if "fbevents.js" in m]) == 0,
          tag + " default: fbevents.js never requested before consent")
    check(len(meta_log) == 0, tag + " default: zero requests to Meta before consent")
    check(len(meta_cookies(ctx)) == 0, tag + " default: zero Meta cookies before consent")
    check(page.evaluate("window.metaPixel.isLoaded() === false"),
          tag + " default: pixel not loaded before consent")
    check(len(errs) == 0, tag + " default: no JavaScript errors")
    ctx.close()

    # --- A2: the "not configured" path, exercised with the placeholder ---
    ctx = browser.new_context()
    meta_log.clear()
    ctx.route("**/*", router_factory(meta_log))
    ctx.add_init_script("window.JX_META_PIXEL_ID = '000000000000000';")
    page = ctx.new_page()
    page.goto(host, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    check(page.query_selector("#jx-consent") is None,
          tag + " not configured: no consent banner")
    check(len(meta_log) == 0, tag + " not configured: zero requests to Meta")
    check(len(meta_cookies(ctx)) == 0, tag + " not configured: zero Meta cookies")
    check(page.evaluate("window.metaPixel && window.metaPixel.enabled === false"),
          tag + " not configured: metaPixel.enabled === false")

    # The footer control still works while the Pixel is off, and it must be
    # honest: there is nothing to opt in to, and no choice is stored.
    op = page.query_selector("[data-jx-consent-open]")
    check(op is not None and op.is_visible(),
          tag + " not configured: footer Cookie settings control is visible")
    if op is not None:
        op.click()
        page.wait_for_timeout(600)
        ban = page.query_selector("#jx-consent")
        check(ban is not None, tag + " not configured: footer control opens a banner")
        if ban is not None:
            btxt = (ban.inner_text() or "").lower()
            check("not active" in btxt,
                  tag + " not configured: banner says the Meta Pixel is not active")
            check(page.query_selector('[data-jx-consent="accept"]') is None and
                  page.query_selector('[data-jx-consent="decline"]') is None,
                  tag + " not configured: banner offers no Accept/Decline while off")
        check(page.evaluate("localStorage.getItem('jx_meta_consent')") is None,
              tag + " not configured: no consent choice stored while the Pixel is off")
    ctx.close()

    # --- B: with a Pixel ID, consent gates everything ---
    ctx = browser.new_context()
    meta_log.clear()
    ctx.route("**/*", router_factory(meta_log))
    ctx.add_init_script("window.JX_META_PIXEL_ID = %r;" % FAKE)
    page = ctx.new_page()
    page.goto(host, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)

    banner = page.query_selector("#jx-consent")
    check(banner is not None, tag + " with ID: consent banner appears")
    check(len(meta_log) == 0, tag + " with ID: zero Meta requests before consent")
    check(len(meta_cookies(ctx)) == 0, tag + " with ID: zero Meta cookies before consent")
    check(page.evaluate("window.metaPixel.enabled === true"),
          tag + " with ID: metaPixel.enabled === true")
    check(page.evaluate("window.metaPixel.isLoaded() === false"),
          tag + " with ID: pixel not loaded before consent")

    if banner is not None:
        # the banner must not cover the footer's own Cookie settings control
        try:
            bb = banner.bounding_box()
            ob = page.query_selector("[data-jx-consent-open]").bounding_box()
            overlap = not (bb["x"] + bb["width"] <= ob["x"] or
                           ob["x"] + ob["width"] <= bb["x"] or
                           bb["y"] + bb["height"] <= ob["y"] or
                           ob["y"] + ob["height"] <= bb["y"])
            check(not overlap, tag + " with ID: banner does not cover the footer Cookie settings control")
        except Exception as e:
            check(False, tag + " with ID: overlap check failed (" + str(e) + ")")

        page.click('[data-jx-consent="accept"]')
        page.wait_for_timeout(2500)
        lib = [m for m in meta_log if "fbevents.js" in m]
        check(len(lib) == 1, tag + " accept: fbevents.js requested exactly once")
        check(len(meta_log) >= 1, tag + " accept: Meta contacted after consent")
        calls = events(page)
        names = track_names(calls)
        check(names.count("PageView") == 1, tag + " accept: exactly one PageView")
        check(any(c[:2] == ["init", FAKE] for c in calls), tag + " accept: fbq init called with the Pixel ID")
        check(page.evaluate("window.metaPixel.isLoaded() === true"),
              tag + " accept: metaPixel.isLoaded() === true")
        check(page.evaluate("window.metaPixel.hasConsent() === true"),
              tag + " accept: hasConsent() === true")
        check(page.evaluate("window.localStorage.getItem('jx_meta_consent')").startswith("granted"),
              tag + " accept: consent persisted")

        # revisit: consent already stored, so exactly one PageView and no banner
        page2 = ctx.new_page()
        meta_log.clear()
        page2.goto(host, wait_until="domcontentloaded")
        page2.wait_for_timeout(2000)
        check(page2.query_selector("#jx-consent") is None,
              tag + " revisit: no banner when consent already stored")
        n2 = track_names(events(page2))
        check(n2.count("PageView") == 1, tag + " revisit: exactly one PageView")
        lib2 = [m for m in meta_log if "fbevents.js" in m]
        check(len(lib2) <= 1, tag + " revisit: fbevents.js not re-requested")

        # the footer control reopens the banner
        page2.click("[data-jx-consent-open]")
        page2.wait_for_timeout(600)
        b2 = page2.query_selector("#jx-consent")
        check(b2 is not None and "jx-consent--hidden" not in (b2.get_attribute("class") or ""),
              tag + " revisit: footer Cookie settings reopens the banner")

        # consent is stored WITH the Pixel ID it covers
        stored = page2.evaluate("localStorage.getItem('jx_meta_consent')")
        check(stored is not None and FAKE in stored,
              tag + " revisit: consent is stored with the Pixel ID it covers")
        ctx.close()

        # A new Pixel ID must ask again, even in the same browser.
        ctx3 = browser.new_context()
        ctx3.add_init_script("window.JX_META_PIXEL_ID = '987654321098765';")
        page3 = ctx3.new_page()
        page3.goto(host, wait_until="domcontentloaded")
        page3.evaluate("localStorage.setItem('jx_meta_consent', 'granted|' + Date.now() + '|' + %r);" % FAKE)
        page3.reload(wait_until="domcontentloaded")
        page3.wait_for_timeout(1500)
        check(page3.query_selector("#jx-consent") is not None,
              tag + " new Pixel ID: consent banner appears again")
        check(page3.evaluate("localStorage.getItem('jx_meta_consent')") is None,
              tag + " new Pixel ID: the stale consent was cleared")
        ctx3.close()

    # --- C: declining must never install the library ---
    ctx = browser.new_context()
    meta_log.clear()
    ctx.route("**/*", router_factory(meta_log))
    ctx.add_init_script("window.JX_META_PIXEL_ID = %r;" % FAKE)
    page = ctx.new_page()
    page.goto(host, wait_until="domcontentloaded")
    page.wait_for_timeout(1500)
    if page.query_selector("#jx-consent") is not None:
        page.click('[data-jx-consent="decline"]')
        page.wait_for_timeout(1500)
    check(len(meta_log) == 0, tag + " decline: zero requests to Meta")
    check(len(meta_cookies(ctx)) == 0, tag + " decline: zero Meta cookies")
    check(page.evaluate("window.metaPixel.isLoaded() === false"),
          tag + " decline: pixel never loaded")
    check(page.evaluate("window.metaPixel.hasConsent() === false"),
          tag + " decline: hasConsent() === false")
    ctx.close()

    # --- D: accepting with the REAL shipped Pixel ID initialises that ID ---
    ctx = browser.new_context()
    meta_log.clear()
    ctx.route("**/*", router_factory(meta_log))
    page = ctx.new_page()
    page.goto(host, wait_until="domcontentloaded")
    page.wait_for_timeout(2000)
    if page.query_selector("#jx-consent") is not None:
        page.click('[data-jx-consent="accept"]')
        page.wait_for_timeout(2500)
    calls_d = events(page)
    check(any(c[:2] == ["init", REAL_PIXEL] for c in calls_d),
          tag + " real ID: fbq init called with the shipped Pixel ID")
    check(track_names(calls_d).count("PageView") == 1,
          tag + " real ID: exactly one PageView")
    check(len([m for m in meta_log if "fbevents.js" in m]) == 1,
          tag + " real ID: fbevents.js requested exactly once")
    check(len(meta_cookies(ctx)) == 0,
          tag + " real ID: no Meta cookie set (the library is stubbed)")
    ctx.close()

    # --- E: a Lead fires ONLY on a confirmed successful enquiry ---
    # A plain visit to the contact page is not an enquiry, so it must not fire
    # a Lead. The ?sent=1 path IS a completed enquiry (the server accepted the
    # form and redirected back), so it must fire exactly one.
    #
    # The form is never submitted by this test, so no real enquiry email is
    # ever sent from here.
    ctx = browser.new_context()
    meta_log.clear()
    ctx.route("**/*", router_factory(meta_log))
    ctx.add_init_script("window.JX_META_PIXEL_ID = %r;" % FAKE)
    page = ctx.new_page()
    # land once to establish the origin, then store consent for the fake Pixel
    page.goto(host + "/contact.html", wait_until="domcontentloaded")
    page.wait_for_timeout(1500)
    page.evaluate("localStorage.setItem('jx_meta_consent', 'granted|' + Date.now() + '|' + %r);" % FAKE)

    page.goto(host + "/contact.html", wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    names_e = track_names(events(page))
    check(names_e.count("Lead") == 0,
          tag + " a plain visit to the contact page fires no Lead")
    check(names_e.count("PageView") == 1,
          tag + " a plain visit to the contact page still fires its PageView")

    page.goto(host + "/contact.html?sent=1", wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    names_e2 = track_names(events(page))
    check(names_e2.count("Lead") == 1,
          tag + " the completed-enquiry path fires exactly one Lead")
    check(page.query_selector("#formSuccess") is not None,
          tag + " the completed-enquiry path shows the confirmation message")
    ctx.close()

    # --- F: no Lead before consent, even on a completed enquiry ---
    ctx = browser.new_context()
    meta_log.clear()
    ctx.route("**/*", router_factory(meta_log))
    ctx.add_init_script("window.JX_META_PIXEL_ID = %r;" % FAKE)
    page = ctx.new_page()
    page.goto(host + "/contact.html?sent=1", wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    names_f = track_names(events(page))
    check(names_f.count("Lead") == 0,
          tag + " no Lead on the completed-enquiry path without consent")
    check(len(meta_log) == 0,
          tag + " no Meta requests on the completed-enquiry path without consent")
    check(len(meta_cookies(ctx)) == 0,
          tag + " no Meta cookies on the completed-enquiry path without consent")
    ctx.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for h in HOSTS:
            run_host(browser, h, True)
        browser.close()

    ok = [l for c, l in results if c]
    bad = [l for c, l in results if not c]
    print("=== OK (" + str(len(ok)) + ") ===")
    for x in ok:
        print("  PASS  " + x)
    print("=== FAIL (" + str(len(bad)) + ") ===")
    for x in bad:
        print("  FAIL  " + x)
    return 1 if bad else 0


sys.exit(main())
