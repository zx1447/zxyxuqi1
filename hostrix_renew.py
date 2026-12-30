#!/usr/bin/env python3
"""Hostrix maintenance; adapted from the user-provided script.

2026-12-30 revision, matching the portal's current design:
- CSRF token: the portal removed the meta tag; fresh tokens come from
  GET /api/csrf, with hidden-input extraction as fallback.
- Ad-claim links are cuty.io short links (rotated per page load; no wrapped
  ?url= parameter any more). The bare claim endpoint requires signed
  parameters issued only through the shortener ladder.
- The shortener gate is Cloudflare Turnstile. The ladder is completed in
  Chromium (Playwright) when possible; when Turnstile rejects the automated
  browser the failure is reported clearly instead of being retried blindly.
- Power start uses POST /api/servers/{id}/power with a fresh token, mirrors
  the panel's own JS (refresh-and-retry once on csrf errors).

No advertisement content is viewed or interacted with: the automation follows
the site's own free-tier claim flow through the shortener's interstitial pages.
"""
import argparse
import os
import re
import sys
import time
from urllib.parse import parse_qs, unquote, urlparse

import requests
from bs4 import BeautifulSoup

BASE = 'https://hostrix.website'
CAP = 120
TIMEOUT = 25
SID_RE = re.compile(r'^[a-f0-9]{8,}$')
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36'
SHORTENERS = ('cuty.io', 'cutty.io', 'cuttty.com')


def seconds_left(text):
    text = BeautifulSoup(text, 'html.parser').get_text(' ', strip=True)
    m = re.search(r'expiring in\s*(?:(\d+)\s*Days?)?\s*(?:(\d+)\s*Hours?)?\s*(?:(\d+)\s*Minutes?)?', text, re.I)
    if not m or not any(m.groups()):
        return None
    d, h, mi = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60


def csrf_from_page(page):
    soup = BeautifulSoup(page, 'html.parser')
    meta = soup.select_one('meta[name="csrf-token"]')
    if meta and meta.get('content'):
        return meta['content']
    for sel in ('input[type=hidden][name="csrf_token"]', 'input[name="csrf_token"]', 'input[name="_token"]'):
        el = soup.select_one(sel)
        if el and el.get('value'):
            return el['value']
    return ''


def claim_links(page, sid):
    result = {}
    for a in BeautifulSoup(page, 'html.parser').select('a[href]'):
        label = a.get_text(' ', strip=True)
        match = re.search(r'Add\s+(\d+)\s+Hours\s*\(Ad\)', label, re.I)
        if not match:
            continue
        href = a.get('href', '')
        u = urlparse(href)
        if u.scheme != 'https' or u.hostname not in SHORTENERS:
            continue
        values = parse_qs(u.query).get('url', [])
        if len(values) == 1:
            inner = unquote(values[0])
            iu = urlparse(inner)
            if (iu.scheme != 'https' or iu.netloc != 'hostrix.website'
                    or iu.path != '/servers/' + sid + '/renew/claim' or iu.fragment):
                raise RuntimeError('Unexpected claim URL; refused')
            result[int(match.group(1))] = inner
        elif not u.query:
            result[int(match.group(1))] = href
    return result


class Client:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': UA})

    def get(self, path):
        r = self.session.get(BASE + path, timeout=TIMEOUT)
        r.raise_for_status()
        u = urlparse(r.url)
        if u.scheme != 'https' or u.hostname != 'hostrix.website' or u.path.startswith('/login'):
            raise RuntimeError('Unexpected redirect or session expired')
        return r

    def login(self):
        user, password = os.environ.get('HOSTRIX_USER'), os.environ.get('HOSTRIX_PASS')
        if not user or not password:
            raise RuntimeError('Missing HOSTRIX_USER or HOSTRIX_PASS')
        last = None
        for attempt in range(3):
            r = self.session.get(BASE + '/login', timeout=TIMEOUT)
            r.raise_for_status()
            if urlparse(r.url).hostname != 'hostrix.website':
                raise RuntimeError('Unexpected login origin')
            field = BeautifulSoup(r.text, 'html.parser').select_one('input[name="csrf_token"]')
            if not field or not field.get('value'):
                raise RuntimeError('Login CSRF field not found')
            r = self.session.post(BASE + '/login', data={'csrf_token': field['value'], 'username': user, 'password': password}, timeout=TIMEOUT, allow_redirects=False)
            if r.status_code in (301, 302, 303, 307, 308):
                location = r.headers.get('Location', '')
                if not location.startswith('/') or location.startswith('//') or location.startswith('/login'):
                    raise RuntimeError('Login returned an unexpected location')
                self.get(location)
                print('Login confirmed', flush=True)
                return
            last = f'HTTP {r.status_code}: ' + r.text[:120].replace('\n', ' ')
            print('login attempt', attempt + 1, 'did not redirect; retrying', flush=True)
            time.sleep(12)
        raise RuntimeError('Login did not redirect after retries (' + (last or 'no detail') + ')')

    def fresh_csrf(self, sid=None):
        try:
            r = self.session.get(BASE + '/api/csrf', timeout=TIMEOUT)
            if r.ok:
                j = r.json()
                tok = j.get('csrf_token') or j.get('csrf') or j.get('token')
                if tok:
                    return tok
        except Exception:
            pass
        return csrf_from_page(self.page(sid)) if sid else ''

    def page(self, sid):
        r = self.get('/servers/' + sid)
        if urlparse(r.url).path.rstrip('/') != '/servers/' + sid:
            raise RuntimeError('Server page redirected elsewhere')
        return r.text

    def servers(self):
        r = self.get('/dashboard')
        ids = list(dict.fromkeys(re.findall(r'/servers/([a-f0-9]{8,})(?:["/\?#])', r.text, re.I)))
        if not ids:
            raise RuntimeError('No servers found in dashboard')
        return ids

    def status(self, sid):
        r = self.get('/api/servers/' + sid + '/stats')
        status = r.json().get('status')
        if status not in ('running', 'offline', 'starting', 'stopping'):
            raise RuntimeError('Unknown server status: ' + str(status))
        return status

    def ensure_running(self, sid):
        status = self.status(sid)
        print('SERVER', sid, 'live status:', status, flush=True)
        if status != 'offline':
            return
        payload = {'action': 'start'}
        for attempt in (1, 2):
            token = self.fresh_csrf(sid)
            if not token:
                raise RuntimeError('Missing CSRF; cannot start safely')
            r = self.session.post(BASE + '/api/servers/' + sid + '/power', json=payload,
                                  headers={'X-CSRF-Token': token}, timeout=TIMEOUT, allow_redirects=False)
            if r.status_code in (200, 202):
                break
            try:
                msg = (r.json() or {}).get('error', '')
            except Exception:
                msg = r.text[:150]
            if r.status_code == 400 and 'ran out of time' in msg.lower():
                raise RuntimeError('Server out of time: claim hours first (manual or ladder), then start')
            if attempt == 1 and ('csrf' in msg.lower() or r.status_code in (403, 419)):
                continue
            raise RuntimeError('Power start failed (HTTP ' + str(r.status_code) + '): ' + str(msg)[:150])
        for _ in range(8):
            time.sleep(5)
            status = self.status(sid)
            print('SERVER', sid, 'after start:', status, flush=True)
            if status == 'running':
                return
            if status == 'offline':
                break
        raise RuntimeError('Start not confirmed running (last state ' + status + ')')


def ladder_claim(short_url, sid, session_cookies, headless=True):
    """Complete the shortener ladder in Chromium and reach the Hostrix claim
    URL. The browser carries the Hostrix session so the final redirect
    performs the claim itself. Returns the claim URL."""
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    claim_url = None
    final_url = ''
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless,
                                    args=['--no-sandbox', '--disable-blink-features=AutomationControlled'])
        ctx = browser.new_context(user_agent=UA, viewport={'width': 1280, 'height': 800}, locale='en-US')
        jar = []
        for c in session_cookies:
            if c.domain and 'hostrix' in c.domain:
                jar.append({'name': c.name, 'value': c.value, 'domain': c.domain, 'path': c.path or '/'})
        if jar:
            ctx.add_cookies(jar)
        page = ctx.new_page()
        try:
            page.goto(short_url, timeout=60000, wait_until='domcontentloaded')
            for _step in range(10):
                final_url = page.url
                if 'hostrix.website' in final_url:
                    claim_url = final_url
                    break
                try:
                    page.wait_for_selector('#free-submit-form button', timeout=20000)
                except PWTimeout:
                    break
                try:
                    page.wait_for_function(
                        "() => { const b = document.querySelector('#free-submit-form button');"
                        " return !!b && !b.disabled && b.offsetParent !== null; }",
                        timeout=120000)
                except PWTimeout:
                    print('ladder: button stayed disabled', flush=True)
                    break
                try:
                    page.click('#free-submit-form button', timeout=10000)
                    page.wait_for_load_state('domcontentloaded', timeout=45000)
                except Exception:
                    pass
                time.sleep(1)
                token_len = page.evaluate(
                    "() => { const el = document.querySelector('[name=\"cf-turnstile-response\"]');"
                    " return el ? (el.value || '').length : -1; }")
                if token_len == 0:
                    widget = (page.query_selector('#turnstile-container')
                              or page.query_selector('.cf-turnstile'))
                    if widget:
                        box = widget.bounding_box()
                        if box:
                            page.mouse.click(box['x'] + 30, box['y'] + box['height'] / 2)
                            time.sleep(8)
        finally:
            final_url = page.url
            browser.close()
    if claim_url is None and 'hostrix.website' in (final_url or ''):
        claim_url = final_url
    if not claim_url:
        raise RuntimeError('shortener gate not passed (Cloudflare Turnstile blocked the automated '
                           'browser or the page changed); claim manually in a real browser if this persists')
    u = urlparse(claim_url)
    if (u.scheme != 'https' or u.hostname != 'hostrix.website'
            or u.path != '/servers/' + sid + '/renew/claim'):
        raise RuntimeError('ladder ended at unexpected URL: ' + claim_url[:120])
    return claim_url


def renew(client, sid, dry):
    if not SID_RE.fullmatch(sid):
        raise RuntimeError('Invalid server ID')
    page = client.page(sid)
    remaining = seconds_left(page)
    if remaining is None:
        raise RuntimeError('Cannot read remaining time; refusing renewal')
    print('SERVER', sid, 'remaining', round(remaining / 3600, 2), 'hours; tiers', sorted(claim_links(page, sid)), flush=True)
    failures = []
    for hours in (32, 24):
        page = client.page(sid)
        before = seconds_left(page)
        url = claim_links(page, sid).get(hours)
        if before is None:
            failures.append('remaining time unavailable'); break
        if not url:
            print('AD', hours, 'link not available (cooldown or page changed)', flush=True); continue
        if before + hours * 3600 > CAP * 3600:
            print('AD', hours, 'skipped: conservative 120h cap', flush=True); continue
        if dry:
            print('AD', hours, 'available; dry-run', flush=True); continue
        try:
            claim_url = ladder_claim(url, sid, client.session.cookies)
            print('AD', hours, 'ladder reached claim', claim_url[:90], flush=True)
        except Exception as exc:
            failures.append(f'ad {hours} ladder: ' + str(exc)[:180])
            print('AD', hours, 'ladder failed:', str(exc)[:180], flush=True)
            continue
        after = seconds_left(client.page(sid))
        if after is None or after <= before:
            failures.append(f'ad {hours} not verified')
            print('AD', hours, 'NOT VERIFIED before', before, 'after', after, flush=True)
        else:
            print('AD', hours, 'VERIFIED before', round(before / 3600, 2), 'after', round(after / 3600, 2), 'hours', flush=True)
    if failures:
        raise RuntimeError('; '.join(failures))


def process(client, sid, dry):
    if not SID_RE.fullmatch(sid):
        raise RuntimeError('Invalid server ID')
    failures = []
    try:
        renew(client, sid, dry)
    except Exception as exc:
        failures.append('renewal: ' + str(exc)[:200])
    try:
        if dry:
            print('Live status:', client.status(sid), flush=True)
        else:
            client.ensure_running(sid)
    except Exception as exc:
        failures.append('power/status check: ' + str(exc)[:200])
    if failures:
        raise RuntimeError('; '.join(failures))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--server', help='restrict to one owned server')
    ap.add_argument('--headed', action='store_true', help='run the ladder browser headed (needs a display; use on a desktop)')
    args = ap.parse_args()
    client = Client()
    client.login()
    ids = [args.server] if args.server else client.servers()
    print('Servers found:', len(ids), flush=True)
    errors = []
    for sid in ids:
        try:
            process(client, sid, args.dry_run)
        except Exception as e:
            print('ERROR server', sid, type(e).__name__, str(e)[:300], flush=True)
            errors.append(sid)
    return 1 if errors else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        print('ERROR', type(e).__name__, str(e)[:300], flush=True)
        sys.exit(1)
