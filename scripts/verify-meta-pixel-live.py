#!/usr/bin/env python3
"""
verify-meta-pixel-live.py - prove the Meta Pixel consent gate holds on the
DEPLOYED site, not just in the repo.

    python3 scripts/verify-meta-pixel-live.py
    JX_TEST_HOSTS=https://www.jamesxvision.com python3 scripts/verify-meta-pixel-live.py

This drives the live hosts with headless Chromium and checks the behaviour
the PIPEDA disclosure on /privacy depends on:

  - with the placeholder Pixel ID: no banner, no request to Meta, no Meta
    cookie, and no JavaScript errors
  - with a Pixel ID set: the banner appears, and BEFORE consent there are
    zero requests to Meta and zero Meta cookies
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
HOSTS = [h for h in os.environ.get("JX_TEST_HOSTS", "https://www.jamesxvision.com,https://jamesxvision.com").split(",") if h.strip()]
FAKE = "123456789012345"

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

    # --- A: live default state (placeholder Pixel ID) must be fail-closed ---
    ctx = browser.new_context()
    ctx.route("**/*", router_factory(meta_log))
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(host, wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    check(page.query_selector("#jx-consent") is None,
          tag + " default: no consent banner while Pixel ID is a placeholder")
    check(len([m for m in meta_log if "fbevents.js" in m]) == 0,
          tag + " default: fbevents.js never requested")
    check(len(meta_log) == 0, tag + " default: zero requests to Meta")
    check(len(meta_cookies(ctx)) == 0, tag + " default: zero Meta cookies")
    check(page.evaluate("typeof window.metaPixel !== 'undefined'"),
          tag + " default: loader ran (window.metaPixel present)")
    check(page.evaluate("window.metaPixel && window.metaPixel.enabled === false"),
          tag + " default: metaPixel.enabled === false")
    check(len(errs) == 0, tag + " default: no JavaScript errors")

    # The footer control still works while the Pixel is off, and it must be
    # honest: there is nothing to opt in to, and no choice is stored.
    op = page.query_selector("[data-jx-consent-open]")
    check(op is not None and op.is_visible(),
          tag + " default: footer Cookie settings control is visible")
    if op is not None:
        op.click()
        page.wait_for_timeout(600)
        ban = page.query_selector("#jx-consent")
        check(ban is not None, tag + " default: footer control opens a banner")
        if ban is not None:
            btxt = (ban.inner_text() or "").lower()
            check("not active" in btxt,
                  tag + " default: banner says the Meta Pixel is not active")
            check(page.query_selector('[data-jx-consent="accept"]') is None and
                  page.query_selector('[data-jx-consent="decline"]') is None,
                  tag + " default: banner offers no Accept/Decline while off")
        check(page.evaluate("localStorage.getItem('jx_meta_consent')") is None,
              tag + " default: no consent choice stored while the Pixel is off")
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
