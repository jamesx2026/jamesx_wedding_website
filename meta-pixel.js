/**
 * meta-pixel.js — consent-gated Meta Pixel for James X Wedding Photography.
 *
 * ---------------------------------------------------------------------------
 * FAIL-CLOSED BY DESIGN
 * ---------------------------------------------------------------------------
 * There is NO Meta script tag in any HTML file on this site. The Meta library
 * is injected by this script ONLY after a visitor explicitly accepts.
 *
 *   - Before consent: zero requests to connect.facebook.net or facebook.com,
 *     zero Meta cookies, nothing stored.
 *   - If a visitor declines: the library is never fetched, no event ever fires.
 *   - If this file fails to load: no tracking happens at all (fail closed).
 *
 * That is what makes the PIPEDA consent meaningful: consent is asked before
 * the data collection, not after.
 *
 * ---------------------------------------------------------------------------
 * PIXEL ID
 * ---------------------------------------------------------------------------
 * The Pixel ID is set below. Its presence does NOT mean tracking is on:
 * nothing is requested from Meta, and no Meta cookie is set, until a visitor
 * presses Accept.
 *
 * To test without touching this file, set window.JX_META_PIXEL_ID before this
 * script runs. Setting it to the all-zero placeholder turns the Pixel off
 * again, which is how the test suite exercises the "not configured" path.
 *
 * Events sent (all standard Meta events, no custom parameters):
 *   PageView      - every page, once, after consent
 *   ViewContent   - a package card came into view (content_name = tier)
 *   SelectContent - a content CTA was clicked (content_name = tier or label)
 *   Lead          - the contact form was submitted successfully
 *
 * No personal information is ever sent: not the name, not the email address,
 * not the message. Only the name of the package tier, which is already
 * published on the pricing page.
 */

(function () {
  'use strict';

  /* ------------------------------------------------------------------ *
   * CONFIG
   * ------------------------------------------------------------------ */

  // Meta Pixel ID for jamesxvision.com (Meta Events Manager).
  var META_PIXEL_ID = '2397256177770305';

  // Test/staging override, e.g. <script>window.JX_META_PIXEL_ID = '...';</script>
  var PIXEL_ID = String(window.JX_META_PIXEL_ID || META_PIXEL_ID).trim();

  // The all-zero placeholder is deliberately inert so we never send Meta a
  // request with a bogus ID.
  var PIXEL_ENABLED = /^[0-9]{15,16}$/.test(PIXEL_ID) && PIXEL_ID !== '000000000000000';

  var FB_LIBRARY = 'https://connect.facebook.net/en_US/fbevents.js';

  var CONSENT_KEY = 'jx_meta_consent';
  var TIER_KEY = 'jx_last_package_tier';
  var CONSENT_MAX_AGE_MS = 180 * 24 * 60 * 60 * 1000; // re-ask every 6 months

  var pixelLoaded = false;
  var pageViewSent = false;

  /* ------------------------------------------------------------------ *
   * Storage helpers (fail soft in private mode)
   * ------------------------------------------------------------------ */

  function storeGet(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }

  function storeSet(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* ignore */ }
  }

  function storeRemove(key) {
    try { window.localStorage.removeItem(key); } catch (e) { /* ignore */ }
  }

  function sessionGet(key) {
    try { return window.sessionStorage.getItem(key); } catch (e) { return null; }
  }

  function sessionSet(key, value) {
    try { window.sessionStorage.setItem(key, value); } catch (e) { /* ignore */ }
  }

  /* ------------------------------------------------------------------ *
   * Consent
   * ------------------------------------------------------------------ */

  function readConsent() {
    var raw = storeGet(CONSENT_KEY);
    if (!raw) return null;
    var parts = raw.split('|');
    var state = parts[0];
    var at = parseInt(parts[1], 10) || 0;
    var forId = parts[2] || '';
    if (!at || (Date.now() - at) > CONSENT_MAX_AGE_MS) {
      storeRemove(CONSENT_KEY);
      return null;
    }
    // Consent is granted for ONE Pixel ID. If the site's Pixel ID ever
    // changes, the old answer no longer covers the new one, so we ask again
    // instead of silently reusing a decision made for a different tracker.
    if (forId !== PIXEL_ID) {
      storeRemove(CONSENT_KEY);
      return null;
    }
    if (state === 'granted') return 'granted';
    if (state === 'denied') return 'denied';
    return null;
  }

  function writeConsent(state) {
    storeSet(CONSENT_KEY, state + '|' + Date.now() + '|' + PIXEL_ID);
  }

  /* ------------------------------------------------------------------ *
   * Meta Pixel loader
   * ------------------------------------------------------------------ */

  function installFbq() {
    if (window.fbq && window.fbq.__jxInstalled) return;

    var f = window;
    var b = document;
    var n = f.fbq = function () {
      n.callMethod ? n.callMethod.apply(n, arguments) : n.queue.push(arguments);
    };
    if (!f._fbq) f._fbq = n;
    n.push = n;
    n.loaded = true;
    n.version = '2.0';
    n.queue = [];
    n.__jxInstalled = true;

    var t = b.createElement('script');
    t.async = true;
    t.src = FB_LIBRARY;
    var s = b.getElementsByTagName('script')[0];
    if (s && s.parentNode) {
      s.parentNode.insertBefore(t, s);
    } else {
      (b.head || b.body || b.documentElement).appendChild(t);
    }
  }

  function loadPixel() {
    if (pixelLoaded || !PIXEL_ENABLED) return;
    installFbq();
    pixelLoaded = true;
    try {
      window.fbq('init', PIXEL_ID);
    } catch (e) { /* ignore */ }
  }

  /**
   * Send a standard Meta event. Only ever runs once consent has been granted,
   * because the library is only fetched after consent.
   */
  function track(event, params) {
    if (!pixelLoaded || !window.fbq) return false;
    try {
      window.fbq('track', event, params || {});
    } catch (e) { /* ignore */ }
    return true;
  }

  function firePageView() {
    if (pageViewSent) return;
    pageViewSent = true;
    track('PageView');
  }

  /* ------------------------------------------------------------------ *
   * Tier attribution
   *
   * The package tier a visitor clicked is remembered for the session so the
   * enquiry on the contact page can be attributed to the tier it came from.
   * Only the tier name is stored - it is already published on the pricing
   * page, and it is not personal information.
   * ------------------------------------------------------------------ */

  function rememberTier(tier) {
    if (!tier) return;
    lastTier = tier;
    sessionSet(TIER_KEY, tier);
  }

  var lastTier = sessionGet(TIER_KEY) || '';

  /* ------------------------------------------------------------------ *
   * Event wiring
   * ------------------------------------------------------------------ */

  // Links inside these areas are navigation, not calls to action.
  var NAV_CONTAINERS = '.site-header, .mobile-menu, .footer-links, .footer-social, .site-footer';

  function isNavigationLink(link) {
    return !!(link.closest && link.closest(NAV_CONTAINERS));
  }

  function isSamePage(link) {
    try {
      var here = window.location.pathname.replace(/\.html$/, '');
      var there = new URL(link.href, window.location.href).pathname.replace(/\.html$/, '');
      return here === there;
    } catch (e) {
      return false;
    }
  }

  function tierNameFor(element) {
    if (!element || !element.closest) return '';
    var card = element.closest('.package-card');
    if (!card) return '';
    var nameEl = card.querySelector('.package-name');
    return nameEl ? nameEl.textContent.trim() : '';
  }

  function wireCtas() {
    var links = document.querySelectorAll('a[href*="/contact"]');
    for (var i = 0; i < links.length; i++) {
      (function (link) {
        link.addEventListener('click', function () {
          if (isNavigationLink(link) || isSamePage(link)) return;

          var tier = tierNameFor(link);
          if (tier) {
            rememberTier(tier);
            track('SelectContent', {
              content_name: tier,
              content_type: 'package',
              content_category: 'wedding_package'
            });
            return;
          }

          var label = (link.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 60);
          track('SelectContent', {
            content_name: label || 'Contact',
            content_type: 'cta',
            content_category: 'contact_cta'
          });
        });
      })(links[i]);
    }
  }

  function wirePackageViews() {
    if (typeof IntersectionObserver === 'undefined') return;
    var cards = document.querySelectorAll('.package-card');
    if (!cards.length) return;

    var observer = new IntersectionObserver(function (entries) {
      for (var i = 0; i < entries.length; i++) {
        var entry = entries[i];
        if (!entry.isIntersecting) continue;
        observer.unobserve(entry.target);
        var nameEl = entry.target.querySelector('.package-name');
        var name = nameEl ? nameEl.textContent.trim() : '';
        if (!name) continue;
        rememberTier(name);
        track('ViewContent', {
          content_name: name,
          content_type: 'package',
          content_category: 'wedding_package'
        });
      }
    }, { threshold: 0.5 });

    for (var j = 0; j < cards.length; j++) observer.observe(cards[j]);
  }

  function trackLead() {
    track('Lead', {
      content_name: lastTier || 'Wedding Inquiry',
      content_category: 'wedding_inquiry'
    });
  }

  /* ------------------------------------------------------------------ *
   * Consent banner
   * ------------------------------------------------------------------ */

  var BANNER_HTML =
    '<div class="jx-consent__inner">' +
      '<p class="jx-consent__title" id="jx-consent-heading">Cookies and advertising measurement</p>' +
      '<p class="jx-consent__text">' +
        'We use <strong>Meta Pixel</strong> to measure how our Facebook and Instagram ' +
        'ads perform. Nothing from Meta is loaded and no Meta cookies are set ' +
        'unless you press Accept. We also use Google Analytics to count visits, ' +
        'and our host Cloudflare keeps standard server logs. ' +
        '<a href="/privacy">Read the privacy policy</a>.' +
      '</p>' +
      '<div class="jx-consent__actions">' +
        '<button type="button" class="jx-consent__btn jx-consent__btn--accept" data-jx-consent="accept">Accept</button>' +
        '<button type="button" class="jx-consent__btn jx-consent__btn--decline" data-jx-consent="decline">Decline</button>' +
      '</div>' +
    '</div>';

  /**
   * Shown when the footer control is used while the Pixel ID is still the
   * placeholder. There is no optional tracking to opt in to yet, so the
   * banner must not claim we are running a Meta Pixel.
   */
  var DISABLED_BANNER_HTML =
    '<div class="jx-consent__inner">' +
      '<p class="jx-consent__title" id="jx-consent-heading">Cookie settings</p>' +
      '<p class="jx-consent__text">' +
        'Meta Pixel is not active on this site at the moment, so there is ' +
        'nothing to opt in to. We use Google Analytics to count visits, ' +
        'and our host Cloudflare keeps standard server logs. ' +
        '<a href="/privacy">Read the privacy policy</a>.' +
      '</p>' +
      '<div class="jx-consent__actions">' +
        '<button type="button" class="jx-consent__btn" data-jx-consent="close">Close</button>' +
      '</div>' +
    '</div>';

  /**
   * The banner is fixed to the bottom of the viewport, so without this it
   * covers whatever sits at the bottom of the page - including the footer's
   * own "Cookie settings" control, which would become unclickable. Reserve
   * the banner's height as body padding instead of letting it overlap.
   */
  function applyBannerOffset(el) {
    if (!el || !document.body) return;
    var h = el.offsetHeight || 0;
    document.body.style.setProperty('--jx-consent-h', h + 'px');
    document.body.classList.add('jx-consent-open');
  }

  function clearBannerOffset() {
    if (!document.body) return;
    document.body.classList.remove('jx-consent-open');
    document.body.style.removeProperty('--jx-consent-h');
  }

  function showBanner() {
    var existing = document.getElementById('jx-consent');
    if (existing) {
      existing.classList.remove('jx-consent--hidden');
      applyBannerOffset(existing);
      return existing;
    }

    var el = document.createElement('div');
    el.id = 'jx-consent';
    el.className = 'jx-consent';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'false');
    el.setAttribute('aria-live', 'polite');
    el.setAttribute('aria-labelledby', 'jx-consent-heading');
    el.innerHTML = PIXEL_ENABLED ? BANNER_HTML : DISABLED_BANNER_HTML;
    document.body.appendChild(el);

    var buttons = el.querySelectorAll('[data-jx-consent]');
    for (var i = 0; i < buttons.length; i++) {
      (function (btn) {
        btn.addEventListener('click', function () {
          var action = btn.getAttribute('data-jx-consent');
          if (action === 'close') {
            // Nothing to consent to while the Pixel is off. No choice is
            // stored, so a later Pixel ID still asks properly.
          } else if (action === 'accept') {
            writeConsent('granted');
            loadPixel();
            firePageView();
          } else {
            writeConsent('denied');
          }
          el.classList.add('jx-consent--hidden');
        });
      })(buttons[i]);
    }

    applyBannerOffset(el);
    window.addEventListener('resize', function () { applyBannerOffset(el); });

    return el;
  }

  function hideBanner() {
    var el = document.getElementById('jx-consent');
    if (el) el.classList.add('jx-consent--hidden');
    clearBannerOffset();
  }

  function wireConsentOpeners() {
    var openers = document.querySelectorAll('[data-jx-consent-open]');
    for (var i = 0; i < openers.length; i++) {
      (function (opener) {
        opener.addEventListener('click', function (e) {
          e.preventDefault();
          showBanner();
        });
      })(openers[i]);
    }
  }

  /* ------------------------------------------------------------------ *
   * Public API
   * ------------------------------------------------------------------ */

  window.metaPixel = {
    track: track,
    trackLead: trackLead,
    grant: function () {
      writeConsent('granted');
      loadPixel();
      firePageView();
      hideBanner();
    },
    deny: function () {
      writeConsent('denied');
      hideBanner();
    },
    consent: readConsent,
    hasConsent: function () { return readConsent() === 'granted'; },
    isLoaded: function () { return pixelLoaded; },
    pixelId: PIXEL_ID,
    enabled: PIXEL_ENABLED,
    openSettings: showBanner
  };

  /* ------------------------------------------------------------------ *
   * Init
   * ------------------------------------------------------------------ */

  function init() {
    wireCtas();
    wirePackageViews();
    wireConsentOpeners();

    if (!PIXEL_ENABLED) {
      // Nothing to consent to yet - no banner, no requests.
      if (window.console && console.warn) {
        console.warn('[meta-pixel] Pixel ID is not set. Meta Pixel is off. ' +
          'Get it from business.facebook.com > Data Sources > Pixel > Settings.');
      }
      return;
    }

    var consent = readConsent();
    if (consent === 'granted') {
      loadPixel();
      firePageView();
    } else if (consent === 'denied') {
      // Stay silent. Nothing is loaded and no events fire.
    } else {
      showBanner();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
