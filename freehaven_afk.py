#!/usr/bin/env python3
"""Freehaven AFK: farm ad credits headlessly (login -> start ad session -> wait -> claim).

Server-side facts (probed 2026-11-30 with a live account):
- POST /api/credits/earn/start        -> {sessionId, watchSeconds, elapsedMs, earnedToday, limit}
- wait watchSeconds of wall time (server-tracked; no ad impression proof needed)
- POST /api/credits/earn/claim {sessionId} -> {reward, credits, earnedToday, limit}
  too early -> {remainingSec}; cap reached -> {code:"daily_limit", earnedToday}
Per-claim reward, daily cap and watchSeconds always come from the API, never hardcoded.
"""
import json
import os
import random
import sys
import time
import http.cookiejar
import urllib.error
import urllib.request

BASE = 'https://freehaven.org'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/157.0.0.0 Safari/537.36 Edg/157.0.0.0')
MAX_RUN_SECONDS = 15 * 60
CLAIM_BUFFER_SECONDS = 2


class Client:
    """Cookie-session JSON client; HTTP errors come back as (code, parsed body)."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, body=None, method=None):
        data = json.dumps(body).encode() if body is not None else (b'' if method == 'POST' else None)
        h = {'User-Agent': UA, 'Accept': 'application/json',
             'Origin': BASE, 'Referer': BASE + '/dashboard/earn'}
        if body is not None:
            h['Content-Type'] = 'application/json'
        req = urllib.request.Request(BASE + path, data=data, headers=h,
                                     method=method or ('POST' if body is not None else 'GET'))
        try:
            with self.op.open(req, timeout=30) as r:
                raw = r.read().decode()
                return r.status, (json.loads(raw) if raw.strip() else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode('utf-8', 'replace')
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {'error': raw[:200]}
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            return 0, {'error': type(exc).__name__}


def main():
    ident = os.environ.get('FREEHAVEN_IDENTIFIER', '').strip()
    password = os.environ.get('FREEHAVEN_PASSWORD', '')
    if not ident or not password:
        print('missing FREEHAVEN_IDENTIFIER / FREEHAVEN_PASSWORD secrets', flush=True)
        return 2
    c = Client()
    code, body = c.call('/api/auth/login', {'identifier': ident, 'password': password})
    if code != 200:
        print('login failed HTTP %s: %s' % (code, body.get('error', '?')), flush=True)
        return 2
    user = body.get('user') or {}
    print('logged in as %s, credits=%s' % (user.get('username'), user.get('credits')), flush=True)

    deadline = time.monotonic() + MAX_RUN_SECONDS
    claimed = 0
    start_failures = 0
    while time.monotonic() < deadline:
        code, s = c.call('/api/credits/earn/start', method='POST')
        if code == 200 and s.get('sessionId'):
            start_failures = 0
            watch = int(s.get('watchSeconds', 30))
            elapsed_ms = int(s.get('elapsedMs') or 0)
            left = max(1, watch - elapsed_ms // 1000 + CLAIM_BUFFER_SECONDS)
            print('session %s: watch %ss (elapsed %sms) -> waiting %ss; earnedToday %s/%s'
                  % (s['sessionId'], watch, elapsed_ms, left,
                     s.get('earnedToday'), s.get('limit')), flush=True)
            time.sleep(left)
            code, r = c.call('/api/credits/earn/claim', {'sessionId': s['sessionId']})
            if code == 200:
                claimed += 1
                print('claim #%d OK: +%s credits (balance %s, earnedToday %s/%s)'
                      % (claimed, r.get('reward'), r.get('credits'),
                         r.get('earnedToday'), r.get('limit')), flush=True)
                if r.get('earnedToday') is not None and r.get('limit') is not None \
                        and r['earnedToday'] >= r['limit']:
                    print('daily limit reached; done for today', flush=True)
                    break
                time.sleep(random.uniform(2, 6))
            elif r.get('remainingSec'):
                print('claim too early, %ss remaining; re-waiting' % r['remainingSec'], flush=True)
                time.sleep(int(r['remainingSec']) + 1)
            elif r.get('code') == 'daily_limit':
                print('daily limit reached; done for today', flush=True)
                break
            else:
                print('claim failed HTTP %s: %s; restarting session'
                      % (code, r.get('error')), flush=True)
                time.sleep(random.uniform(4, 9))
        elif code not in (0, 200) and s.get('code') == 'daily_limit':
            print('daily limit already reached (%s/%s); done for today'
                  % (s.get('earnedToday'), s.get('limit')), flush=True)
            break
        else:
            start_failures += 1
            print('start failed HTTP %s: %s (attempt %d)'
                  % (code, s.get('error'), start_failures), flush=True)
            if code in (401, 403):
                return 2
            if start_failures >= 4:
                print('giving up after repeated start failures', flush=True)
                return 2
            time.sleep(20 * start_failures)
    print('run summary: %d claim(s) this run' % claimed, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
