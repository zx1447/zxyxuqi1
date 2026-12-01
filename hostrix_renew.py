#!/usr/bin/env python3
"""Hostrix maintenance; adapted from the user-provided script."""
import argparse
import html
import json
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


def seconds_left(text):
    text = BeautifulSoup(text, 'html.parser').get_text(' ', strip=True)
    m = re.search(r'expiring in\s*(?:(\d+)\s*Days?)?\s*(?:(\d+)\s*Hours?)?\s*(?:(\d+)\s*Minutes?)?', text, re.I)
    if not m or not any(m.groups()):
        return None
    d, h, mi = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60


def csrf_token(page):
    soup = BeautifulSoup(page, 'html.parser')
    meta = soup.select_one('meta[name="csrf-token"]')
    return meta.get('content', '') if meta else ''


def claim_links(page, sid):
    result = {}
    for a in BeautifulSoup(page, 'html.parser').select('a[href]'):
        label = a.get_text(' ', strip=True)
        match = re.search(r'Add\s+(24|32)\s+Hours\s*\(Ad\)', label, re.I)
        wrapper = urlparse(a.get('href', ''))
        if not match or wrapper.scheme != 'https' or wrapper.hostname != 'cuty.io':
            continue
        values = parse_qs(wrapper.query).get('url', [])
        if len(values) != 1:
            continue
        inner = unquote(values[0])
        u = urlparse(inner)
        if (u.scheme != 'https' or u.netloc != 'hostrix.website'
                or u.path != f'/servers/{sid}/renew/claim' or u.fragment):
            raise RuntimeError('Unexpected claim URL; refused')
        result[int(match.group(1))] = inner
    return result


class Client:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update({'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36'})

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
        r = self.session.get(BASE + '/login', timeout=TIMEOUT)
        r.raise_for_status()
        if urlparse(r.url).hostname != 'hostrix.website':
            raise RuntimeError('Unexpected login origin')
        field = BeautifulSoup(r.text, 'html.parser').select_one('input[name="csrf_token"]')
        if not field or not field.get('value'):
            raise RuntimeError('Login CSRF field not found')
        r = self.session.post(BASE + '/login', data={'csrf_token': field['value'], 'username': user, 'password': password}, timeout=TIMEOUT, allow_redirects=False)
        if r.status_code not in (301, 302, 303, 307, 308):
            raise RuntimeError(f'Login did not redirect (HTTP {r.status_code}); no repeated attempt')
        location = r.headers.get('Location', '')
        if not location.startswith('/') or location.startswith('//') or location.startswith('/login'):
            raise RuntimeError('Login returned an unexpected location')
        self.get(location)
        print('Login confirmed', flush=True)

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
        token = csrf_token(self.page(sid))
        if not token:
            raise RuntimeError('Missing CSRF; cannot start safely')
        r = self.session.post(BASE + '/api/servers/' + sid + '/power', json={'action': 'start'}, headers={'X-CSRF-Token': token}, timeout=TIMEOUT, allow_redirects=False)
        r.raise_for_status()
        for _ in range(8):
            time.sleep(5)
            status = self.status(sid)
            print('SERVER', sid, 'after start:', status, flush=True)
            if status == 'running':
                return
            if status == 'offline':
                break
        raise RuntimeError('Start not confirmed running (last state ' + status + ')')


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
            # This is the supplied script's direct-claim method, not a completed ad visit.
            r = client.session.get(url, headers={'Referer': 'https://cuty.io/', 'X-Requested-With': 'fetch'}, timeout=TIMEOUT, allow_redirects=False)
            print('AD', hours, 'direct claim HTTP', r.status_code, flush=True)
        except requests.RequestException:
            print('AD', hours, 'request error; checking state without retry', flush=True)
        after = seconds_left(client.page(sid))
        if after is None or after <= before:
            failures.append(f'ad {hours} not verified')
            print('AD', hours, 'NOT VERIFIED before', before, 'after', after, flush=True)
        else:
            print('AD', hours, 'VERIFIED before', round(before / 3600,2), 'after', round(after / 3600,2), 'hours', flush=True)
    # User's original script mentions a plain +24h POST, but the observed UI
    # does not expose that button. Never guess a mutating endpoint.
    print('Plain +24h button absent from observed UI; not submitted', flush=True)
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
