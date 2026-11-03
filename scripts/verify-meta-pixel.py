#!/usr/bin/env python3
"""
verify-meta-pixel.py - prove the Meta Pixel consent gate still holds.

Run it after any change to meta-pixel.js, the consent banner, or the
pages that load the loader:

    python3 scripts/verify-meta-pixel.py

It serves the repo on a local port, drives it with headless Chromium, and
asserts the behaviour the PIPEDA disclosure on /privacy depends on:

  - nothing is requested from Meta, and no Meta cookie is set, BEFORE consent
  - declining never installs the Meta library at all
  - accepting loads fbevents.js exactly once and fires exactly one PageView
  - a revisit fires exactly one PageView per page (no duplicates)
  - package tiers are read from the DOM, and the package CTA fires once
  - the contact form fires exactly one Lead, and only after the server
    confirmed the message was sent
  - the banner never covers the footer's "Cookie settings" control
  - with the Pixel ID unconfigured, nothing is requested and no banner is shown
  - consent is bound to one Pixel ID, so a new ID asks again
  - with the Pixel off, the footer's control explains that there is
    nothing to opt in to and stores no choice
  - with the Pixel ID configured, the banner offers Accept/Decline and
    still sends nothing before consent

Exit code 0 means every check passed. A fake 15-digit Pixel ID is used and
every Meta request is intercepted, so no real event ever leaves the machine.

Needs: pip install playwright && playwright install chromium
"""

import http.server, socketserver, threading, functools, json, pathlib, sys, posixpath, os, re

REPO = pathlib.Path(__file__).resolve().parent.parent
FAKE_PIXEL = '123456789012345'

# The Pixel ID the site actually ships. Read from the loader so the test
# cannot drift away from the file it is testing.
_loader = (REPO / 'meta-pixel.js').read_text(encoding='utf-8')
_m = re.search(r"var META_PIXEL_ID = '([0-9]+)';", _loader)
REAL_PIXEL = _m.group(1) if _m else ''

class Handler(http.server.SimpleHTTPRequestHandler):
    """Mirrors Cloudflare Pages: an extensionless path serves the .html file."""
    def log_message(self, *a): pass

    def translate_path(self, path):
        path = path.split('?', 1)[0].split('#', 1)[0]
        path = posixpath.normpath(path)
        full = os.path.join(str(REPO), path.lstrip('/'))
        if os.path.isdir(full):
            full = os.path.join(full, 'index.html')
        elif not os.path.exists(full) and os.path.exists(full + '.html'):
            full = full + '.html'
        return full

class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

httpd = Server(('127.0.0.1', 0), functools.partial(Handler, directory=str(REPO)))
PORT = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()
print('serving on port', PORT)

from playwright.sync_api import sync_playwright

# Wrap window.fbq's SETTER so Node can see every track() call. The setter
# also records whether fbq was ever assigned at all - which is the real
# "is the pixel installed?" signal, since defining a getter makes
# typeof window.fbq misleading.
INIT = """
(function () {
  var real = null;
  window.__jxFbqSet = false;
  function wrap(fn) {
    return function () {
      var args = Array.prototype.slice.call(arguments);
      if (args[0] === 'track') {
        try {
          if (window.__jxTrackLog) window.__jxTrackLog(String(args[1]), args[2] || {});
        } catch (e) {}
      }
      return fn.apply(this, arguments);
    };
  }
  try {
    Object.defineProperty(window, 'fbq', {
      configurable: true,
      get: function () { return real; },
      set: function (v) { window.__jxFbqSet = true; real = wrap(v); return real; }
    });
  } catch (e) {}
})();
"""

results = []

def check(name, cond, detail=''):
    results.append((name, bool(cond)))
    print(('PASS  ' if cond else 'FAIL  ') + name + (('  ::  ' + detail) if detail else ''))

def is_fb(url):
    u = url.lower()
    return ('facebook.net' in u) or ('facebook.com' in u) or ('fbcdn.net' in u)

def is_external(url):
    u = url.lower()
    for k in ('googletagmanager', 'googleapis', 'gstatic', 'google-analytics'):
        if k in u:
            return True
    return False

def make_router(fb_log):
    def router(route, request):
        u = request.url
        if is_fb(u):
            fb_log.append(u)
            route.abort()
            return
        if is_external(u):
            route.abort()
            return
        if '/api/contact' in u:
            route.fulfill(status=200, content_type='application/json',
                          body=json.dumps({'ok': True}))
            return
        route.continue_()
    return router

def names(entries, key='content_name'):
    return [str(e[1].get(key)) for e in entries if isinstance(e[1], dict)]

BASE = 'http://127.0.0.1:' + str(PORT)

with sync_playwright() as p:
    browser = p.chromium.launch(args=['--no-sandbox', '--disable-dev-shm-usage'])

    def new_ctx():
        ctx = browser.new_context()
        ctx.add_init_script(INIT)
        ctx.add_init_script("window.JX_META_PIXEL_ID = '" + FAKE_PIXEL + "';")
        log = []
        ctx.expose_binding('__jxTrackLog', lambda source, name, params: log.append((name, params)))
        return ctx, log

    # ===== T1: before consent =====
    ctx, log1 = new_ctx()
    fb1 = []
    ctx.route('**/*', make_router(fb1))
    page = ctx.new_page()
    errs = []
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(900)

    check('T1 banner visible before consent', page.locator('#jx-consent').is_visible())
    check('T1 ZERO Meta requests before consent', len(fb1) == 0, repr(fb1))
    check('T1 fbq NEVER INSTALLED before consent',
          page.evaluate("window.__jxFbqSet") is False)
    check('T1 no facebook script element before consent',
          page.evaluate("document.querySelectorAll('script[src*=facebook]').length") == 0)
    check('T1 pixel NOT loaded before consent',
          page.evaluate("window.metaPixel ? window.metaPixel.isLoaded() : 'no-api'") is False)
    check('T1 NO track events before consent', len(log1) == 0, repr(log1))
    check('T1 no Meta cookies before consent',
          len([c for c in ctx.cookies() if 'facebook' in c['domain']]) == 0)
    check('T1 no JS errors', len(errs) == 0, repr(errs))
    ctx.close()

    # ===== T2: accept =====
    ctx, log2 = new_ctx()
    fb2 = []
    ctx.route('**/*', make_router(fb2))
    page = ctx.new_page()
    errs = []
    page.on('pageerror', lambda e: errs.append(str(e)))
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(700)
    page.click('[data-jx-consent="accept"]')
    page.wait_for_timeout(1600)

    check('T2 Meta library requested AFTER consent',
          any('fbevents.js' in u for u in fb2), repr(fb2))
    check('T2 exactly one facebook script element',
          page.evaluate("document.querySelectorAll('script[src*=facebook]').length") == 1)
    check('T2 fbq installed after consent', page.evaluate("window.__jxFbqSet") is True)
    pv2 = [e for e in log2 if e[0] == 'PageView']
    check('T2 EXACTLY ONE PageView after consent', len(pv2) == 1, repr(log2))
    check('T2 banner hidden after accept', not page.locator('#jx-consent').is_visible())
    check('T2 consent stored',
          page.evaluate("localStorage.getItem('jx_meta_consent')") is not None)
    check('T2 no JS errors', len(errs) == 0, repr(errs))
    ctx.close()

    # ===== T3: revisit - exactly one PageView PER PAGE =====
    ctx, log3 = new_ctx()
    fb3 = []
    ctx.route('**/*', make_router(fb3))
    page = ctx.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(500)
    page.click('[data-jx-consent="accept"]')
    page.wait_for_timeout(900)
    after_first = len([e for e in log3 if e[0] == 'PageView'])
    check('T3 first page fired exactly ONE PageView', after_first == 1, repr(log3))
    page.goto(BASE + '/about.html', wait_until='load')
    page.wait_for_timeout(1300)
    after_second = len([e for e in log3 if e[0] == 'PageView'])
    check('T3 second page fired exactly ONE MORE PageView (no duplicate)',
          after_second - after_first == 1, repr(log3))
    check('T3 banner does NOT reappear after consent',
          not page.locator('#jx-consent').is_visible())
    ctx.close()

    # ===== T4: decline =====
    ctx, log4 = new_ctx()
    fb4 = []
    ctx.route('**/*', make_router(fb4))
    page = ctx.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(700)
    page.click('[data-jx-consent="decline"]')
    page.wait_for_timeout(1400)
    check('T4 ZERO Meta requests after DECLINE', len(fb4) == 0, repr(fb4))
    check('T4 fbq NEVER INSTALLED after DECLINE',
          page.evaluate("window.__jxFbqSet") is False)
    check('T4 NO events fired after DECLINE', len(log4) == 0, repr(log4))
    check('T4 NO Meta cookies after DECLINE',
          len([c for c in ctx.cookies() if 'facebook' in c['domain']]) == 0)
    check('T4 banner hidden after decline', not page.locator('#jx-consent').is_visible())
    ctx.close()

    # ===== T5: packages -> CTA -> contact Lead =====
    ctx, log5 = new_ctx()
    fb5 = []
    ctx.route('**/*', make_router(fb5))
    page = ctx.new_page()
    errs5 = []
    page.on('pageerror', lambda e: errs5.append(str(e)))
    page.goto(BASE + '/packages.html', wait_until='load')
    page.wait_for_timeout(600)
    page.click('[data-jx-consent="accept"]')
    page.wait_for_timeout(900)

    page.evaluate("document.querySelector('.packages-grid').scrollIntoView()")
    page.wait_for_timeout(1400)
    vc = [e for e in log5 if e[0] == 'ViewContent']
    nvc = names(vc)
    check('T5 ViewContent fired for package tiers', len(vc) >= 1, repr(nvc))
    check('T5 tier names read from DOM, not hardcoded',
          bool(nvc) and all(n in ('Half Day', 'Full Day') for n in nvc), repr(nvc))

    page.click('.package-card.featured a[href*="/contact"]')
    page.wait_for_timeout(1800)
    sc = [e for e in log5 if e[0] == 'SelectContent']
    nsc = names(sc)
    check('T5 EXACTLY ONE SelectContent for the package CTA', len(sc) == 1, repr(log5))
    check('T5 CTA attributed to the tier',
          len(nsc) == 1 and nsc[0] in ('Half Day', 'Full Day'), repr(nsc))
    check('T5 CTA click did NOT fire a Lead (not a conversion yet)',
          len([e for e in log5 if e[0] == 'Lead']) == 0)

    check('T5 navigated to contact page', '/contact' in page.url, repr(page.url))
    tier_saved = page.evaluate("sessionStorage.getItem('jx_last_package_tier')")
    check('T5 tier carried across navigation',
          tier_saved in ('Half Day', 'Full Day'), repr(tier_saved))

    page.fill('#name', 'Test Visitor')
    page.fill('#email', 'test@example.com')
    page.fill('#message', 'Testing the enquiry event.')
    page.click('#submitBtn')
    page.wait_for_timeout(2000)
    leads = [e for e in log5 if e[0] == 'Lead']
    check('T5 EXACTLY ONE Lead event on successful submit', len(leads) == 1,
          repr([e[0] for e in log5]))
    check('T5 Lead carries the tier name',
          len(leads) == 1 and leads[0][1].get('content_name') in ('Half Day', 'Full Day'),
          repr(leads))
    check('T5 success message shown', page.locator('#formSuccess').is_visible())
    check('T5 no JS errors on contact page', len(errs5) == 0, repr(errs5))
    ctx.close()

    # ===== T6: privacy + article + banner overlap =====
    ctx, log6 = new_ctx()
    fb6 = []
    ctx.route('**/*', make_router(fb6))
    page = ctx.new_page()
    page.goto(BASE + '/privacy.html', wait_until='load')
    page.wait_for_timeout(600)
    body = page.inner_text('body')
    check('T6 privacy page states Meta Pixel + PIPEDA',
          ('Meta Pixel' in body) and ('PIPEDA' in body))
    check('T6 privacy page has consent reopen control',
          page.locator('[data-jx-consent-open]').count() >= 1)

    page.goto(BASE + '/articles/joe-annie-wedding.html', wait_until='load')
    page.wait_for_timeout(700)
    check('T6 article page shows consent banner', page.locator('#jx-consent').is_visible())
    check('T6 article page has cookie settings control',
          page.locator('[data-jx-consent-open]').count() >= 1)
    check('T6 ZERO Meta requests on article page pre-consent', len(fb6) == 0, repr(fb6))

    btn = page.locator('[data-jx-consent-open]').first
    btn.scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    banner_box = page.locator('#jx-consent').bounding_box()
    btn_box = btn.bounding_box()
    overlap = bool(banner_box and btn_box and
                   btn_box['y'] + btn_box['height'] > banner_box['y'] and
                   btn_box['x'] < banner_box['x'] + banner_box['width'] and
                   btn_box['x'] + btn_box['width'] > banner_box['x'])
    check('T6 banner does NOT cover the footer control', not overlap,
          repr({'banner': banner_box, 'btn': btn_box}))
    btn.click()
    page.wait_for_timeout(500)
    check('T6 footer control reopens the banner', page.locator('#jx-consent').is_visible())
    ctx.close()

    # ===== T7: Pixel ID not configured =====
    # The site now ships a real Pixel ID, so the "not configured" path is
    # exercised by overriding it with the all-zero placeholder.
    ctx = browser.new_context()
    ctx.add_init_script(INIT)
    ctx.add_init_script("window.JX_META_PIXEL_ID = '000000000000000';")
    fb7 = []
    ctx.route('**/*', make_router(fb7))
    page = ctx.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(900)
    check('T7 no banner when Pixel ID is not configured', page.locator('#jx-consent').count() == 0)
    check('T7 ZERO Meta requests when Pixel ID is not configured', len(fb7) == 0, repr(fb7))
    check('T7 fbq never installed when Pixel ID is not configured',
          page.evaluate("window.__jxFbqSet") is False)
    check('T7 pixel reports disabled',
          page.evaluate("window.metaPixel ? window.metaPixel.enabled : 'no-api'") is False)
    ctx.close()

    # ===== T8: consent belongs to one Pixel ID =====
    ctx, log8 = new_ctx()
    fb8 = []
    ctx.route('**/*', make_router(fb8))
    page = ctx.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(700)
    page.click('[data-jx-consent="accept"]')
    page.wait_for_timeout(1200)
    stored8 = page.evaluate("localStorage.getItem('jx_meta_consent')")
    check('T8 consent is stored WITH the Pixel ID it covers',
          stored8 is not None and FAKE_PIXEL in stored8, repr(stored8))
    ctx.close()

    # A visitor who consented to one Pixel must be asked again if the
    # site's Pixel ID changes, because the old answer does not cover the
    # new tracker.
    ctx = browser.new_context()
    ctx.add_init_script(INIT)
    ctx.add_init_script("window.JX_META_PIXEL_ID = '" + FAKE_PIXEL + "';")
    ctx.expose_binding('__jxTrackLog', lambda source, name, params: None)
    page = ctx.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(600)
    page.click('[data-jx-consent="accept"]')
    page.wait_for_timeout(900)
    # Now change the Pixel ID and reload, the way a new Pixel would behave.
    ctx2 = browser.new_context()
    ctx2.add_init_script(INIT)
    ctx2.add_init_script("window.JX_META_PIXEL_ID = '987654321098765';")
    ctx2.expose_binding('__jxTrackLog', lambda source, name, params: None)
    page2 = ctx2.new_page()
    # carry the stored consent over, the way the same browser would
    page2.goto(BASE + '/index.html', wait_until='load')
    page2.evaluate("localStorage.setItem('jx_meta_consent', 'granted|' + Date.now() + '|" + FAKE_PIXEL + "')")
    page2.reload(wait_until='load')
    page2.wait_for_timeout(900)
    check('T8 a NEW Pixel ID asks for consent again',
          page2.locator('#jx-consent').is_visible())
    check('T8 the stale consent was cleared',
          page2.evaluate("localStorage.getItem('jx_meta_consent')") is None,
          repr(page2.evaluate("localStorage.getItem('jx_meta_consent')")))
    ctx.close()
    ctx2.close()

    # ===== T9: the footer control while the Pixel is OFF =====
    ctx = browser.new_context()
    ctx.add_init_script(INIT)
    ctx.add_init_script("window.JX_META_PIXEL_ID = '000000000000000';")
    fb9 = []
    ctx.route('**/*', make_router(fb9))
    page = ctx.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(700)
    check('T9 no banner on load while the Pixel is off',
          page.locator('#jx-consent').count() == 0)
    page.click('[data-jx-consent-open]')
    page.wait_for_timeout(600)
    check('T9 footer control opens a banner while the Pixel is off',
          page.locator('#jx-consent').is_visible())
    body9 = page.locator('#jx-consent').inner_text()
    check('T9 the banner does NOT claim a Meta Pixel is running',
          'not active' in body9.lower(), repr(body9[:120]))
    check('T9 the banner offers no Accept/Decline choice while off',
          page.locator('[data-jx-consent="accept"]').count() == 0 and
          page.locator('[data-jx-consent="decline"]').count() == 0)
    page.click('[data-jx-consent="close"]')
    page.wait_for_timeout(400)
    check('T9 closing stores NO consent choice',
          page.evaluate("localStorage.getItem('jx_meta_consent')") is None,
          repr(page.evaluate("localStorage.getItem('jx_meta_consent')")))
    check('T9 ZERO Meta requests while the Pixel is off', len(fb9) == 0, repr(fb9))
    check('T9 fbq never installed while the Pixel is off',
          page.evaluate("window.__jxFbqSet") is False)
    ctx.close()

    # ===== T10: the Pixel ID is configured =====
    # No override: the site uses the ID that is actually shipped.
    ctx = browser.new_context()
    ctx.add_init_script(INIT)
    fb10 = []
    ctx.route('**/*', make_router(fb10))
    page = ctx.new_page()
    errs10 = []
    page.on('pageerror', lambda e: errs10.append(str(e)))
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(1200)
    check('T10 pixel reports enabled with the shipped ID',
          page.evaluate("window.metaPixel ? window.metaPixel.enabled : 'no-api'") is True)
    check('T10 the shipped Pixel ID is the one in use',
          page.evaluate("window.metaPixel ? window.metaPixel.pixelId : ''") == REAL_PIXEL,
          repr(page.evaluate("window.metaPixel ? window.metaPixel.pixelId : ''")))
    check('T10 consent banner appears with the Pixel configured',
          page.locator('#jx-consent').is_visible())
    check('T10 banner offers Accept and Decline',
          page.locator('[data-jx-consent="accept"]').count() == 1 and
          page.locator('[data-jx-consent="decline"]').count() == 1)
    check('T10 ZERO Meta requests before consent with the Pixel configured',
          len(fb10) == 0, repr(fb10))
    check('T10 fbq NOT installed before consent with the Pixel configured',
          page.evaluate("window.__jxFbqSet") is False)
    check('T10 no JS errors with the Pixel configured', len(errs10) == 0, repr(errs10))
    ctx.close()

    # ===== T11: a Lead fires ONLY on a confirmed successful enquiry =====
    # A plain visit to the contact page is NOT an enquiry. The Lead call used
    # to sit outside the ?sent=1 branch, so every visit to /contact fired a
    # Lead and would have inflated the Lead count in Meta. These checks pin
    # down exactly when a Lead may and may not fire.
    def make_ctx_t11(contact_status=200):
        c = browser.new_context()
        c.add_init_script(INIT)
        c.add_init_script("window.JX_META_PIXEL_ID = '" + FAKE_PIXEL + "';")
        lg = []
        c.expose_binding('__jxTrackLog',
                         lambda source, name, params: lg.append((name, params)))
        fbl = []
        def router(route, request):
            u = request.url
            if is_fb(u):
                fbl.append(u)
                route.abort()
                return
            if is_external(u):
                route.abort()
                return
            if '/api/contact' in u:
                route.fulfill(status=contact_status, content_type='application/json',
                              body=json.dumps({'ok': contact_status == 200}))
                return
            route.continue_()
        c.route('**/*', router)
        return c, lg, fbl

    def seed_granted(page):
        """Store consent for the fake Pixel, like a returning visitor."""
        page.evaluate(
            "localStorage.setItem('jx_meta_consent', 'granted|' + Date.now() + '|' + " +
            json.dumps(FAKE_PIXEL) + ")")

    # T11a: a plain visit to the contact page is not an enquiry.
    ctx11, log11, fb11 = make_ctx_t11(200)
    page = ctx11.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(400)
    seed_granted(page)
    page.goto(BASE + '/contact.html', wait_until='load')
    page.wait_for_timeout(1500)
    check('T11 a plain visit to /contact fires NO Lead',
          len([e for e in log11 if e[0] == 'Lead']) == 0,
          repr([e[0] for e in log11]))
    ctx11.close()

    # T11b: the no-JS server redirect back to ?sent=1 IS a successful enquiry.
    ctx11, log11, fb11 = make_ctx_t11(200)
    page = ctx11.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(400)
    seed_granted(page)
    page.goto(BASE + '/contact.html?sent=1', wait_until='load')
    page.wait_for_timeout(1500)
    leads11 = [e for e in log11 if e[0] == 'Lead']
    check('T11 the ?sent=1 server-redirect path fires exactly ONE Lead',
          len(leads11) == 1, repr([e[0] for e in log11]))
    check('T11 the ?sent=1 path shows the confirmation message',
          page.locator('#formSuccess').is_visible())
    ctx11.close()

    # T11c: a FAILED send must never fire a Lead, and must not claim success.
    ctx11, log11, fb11 = make_ctx_t11(500)
    page = ctx11.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(400)
    seed_granted(page)
    page.goto(BASE + '/contact.html', wait_until='load')
    page.wait_for_timeout(1200)
    page.fill('#name', 'Test Visitor')
    page.fill('#email', 'test@example.com')
    page.fill('#message', 'Testing the enquiry event.')
    page.click('#submitBtn')
    page.wait_for_timeout(1800)
    check('T11 a FAILED send fires NO Lead',
          len([e for e in log11 if e[0] == 'Lead']) == 0,
          repr([e[0] for e in log11]))
    check('T11 a FAILED send does NOT show the confirmation message',
          not page.locator('#formSuccess').is_visible())
    ctx11.close()

    # T11d: a successful send with NO consent fires no Lead - the Lead is
    # consent-gated exactly like PageView.
    ctx11, log11, fb11 = make_ctx_t11(200)
    page = ctx11.new_page()
    page.goto(BASE + '/contact.html', wait_until='load')
    page.wait_for_timeout(1200)
    page.fill('#name', 'Test Visitor')
    page.fill('#email', 'test@example.com')
    page.fill('#message', 'Testing the enquiry event.')
    page.click('#submitBtn')
    page.wait_for_timeout(1800)
    check('T11 a successful send with NO consent fires NO Lead',
          len([e for e in log11 if e[0] == 'Lead']) == 0,
          repr([e[0] for e in log11]))
    check('T11 the enquiry still succeeded for the visitor',
          page.locator('#formSuccess').is_visible())
    check('T11 ZERO Meta requests when consent was never given', len(fb11) == 0, repr(fb11))
    ctx11.close()

    # T11e: consent explicitly declined must also block the Lead.
    ctx11, log11, fb11 = make_ctx_t11(200)
    page = ctx11.new_page()
    page.goto(BASE + '/index.html', wait_until='load')
    page.wait_for_timeout(400)
    page.click('[data-jx-consent="decline"]')
    page.wait_for_timeout(600)
    page.goto(BASE + '/contact.html', wait_until='load')
    page.wait_for_timeout(1200)
    page.fill('#name', 'Test Visitor')
    page.fill('#email', 'test@example.com')
    page.fill('#message', 'Testing the enquiry event.')
    page.click('#submitBtn')
    page.wait_for_timeout(1800)
    check('T11 a successful send after DECLINING fires NO Lead',
          len([e for e in log11 if e[0] == 'Lead']) == 0,
          repr([e[0] for e in log11]))
    check('T11 ZERO Meta requests after declining', len(fb11) == 0, repr(fb11))
    ctx11.close()

    browser.close()

httpd.shutdown()
fails = [n for n, ok in results if not ok]
print('')
print('==== ' + str(len(results)) + ' checks, ' + str(len(fails)) + ' failed ====')
for f in fails:
    print('  FAILED: ' + f)
sys.exit(1 if fails else 0)
