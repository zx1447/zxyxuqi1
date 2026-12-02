#!/usr/bin/env python3
"""Renew actual free Arkya resources and verify expiry and power state."""
from __future__ import annotations
import datetime as dt
import json
import os
import sys
import time
import requests

BASE = 'https://api.arkya.gg'
UTC = dt.timezone.utc
WARNING_HOURS = 24


def timestamp(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('missing timestamp')
    x = dt.datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    if x.tzinfo is None:
        raise ValueError('timestamp missing timezone')
    return x.astimezone(UTC)


def now():
    return dt.datetime.now(UTC)


def text_time(x):
    return x.isoformat().replace('+00:00', 'Z')


class Arkya:
    def __init__(self, token):
        if not token:
            raise RuntimeError('Missing ARKYA_API_KEY')
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update({'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
                                     'Origin': 'https://arkya.gg', 'User-Agent': 'Arkya-renew-check/2.0'})

    def get(self, path):
        # GET only is safe to retry. Never retry a mutating request blindly.
        last = None
        for attempt in range(3):
            try:
                r = self.session.get(BASE + path, timeout=25, allow_redirects=False)
                if r.status_code == 200:
                    j = r.json()
                    if not isinstance(j, dict): raise ValueError('Unexpected JSON type')
                    return j
                if r.status_code < 500 and r.status_code != 429:
                    raise RuntimeError('GET ' + path + ' HTTP ' + str(r.status_code))
                last = RuntimeError('GET ' + path + ' HTTP ' + str(r.status_code))
            except (requests.RequestException, ValueError) as exc:
                last = exc
            if attempt < 2: time.sleep(3 * (attempt + 1))
        raise RuntimeError('GET failed: ' + path + ' (' + type(last).__name__ + ')')

    def post_once(self, path, body=None):
        try:
            r = self.session.post(BASE + path, json=body, timeout=25, allow_redirects=False)
            print('POST', path, 'HTTP', r.status_code, flush=True)
            return r.status_code
        except requests.RequestException:
            print('POST', path, 'network error; checking actual state without retry', flush=True)
            return None

    def resource(self, sid):
        d = self.get('/api/resources/' + sid)
        if d.get('id') != sid:
            raise RuntimeError('Resource ID mismatch')
        p = d.get('pricing') or {}
        if p.get('isFree') is not True:
            raise RuntimeError('Not confirmed free; refusing renewal or power changes')
        return d


def get_due(d):
    p = d.get('pricing') or {}
    return timestamp(p.get('freeExpiresAt'))


def get_renewable(d):
    val = (d.get('pricing') or {}).get('freeRenewableAt')
    return timestamp(val) if val else None


def report(d):
    p = d.get('pricing') or {}; power = d.get('power') or {}
    print('RESOURCE', d.get('id'), 'STATUS', d.get('status'), 'POWER', power.get('state'),
          'POWER_CHECKED_AT', power.get('checkedAt'), 'EXPIRES', p.get('freeExpiresAt'),
          'RENEWABLE_AT', p.get('freeRenewableAt'), flush=True)


def check_and_renew(api, sid, initial):
    old = get_due(initial)
    eligible = get_renewable(initial)
    current = now()
    print('REMAINING_HOURS', round((old-current).total_seconds()/3600, 2), flush=True)
    if eligible is not None and eligible > current:
        print('Not yet renewable until', text_time(eligible), flush=True)
        if old - current <= dt.timedelta(hours=WARNING_HOURS):
            raise RuntimeError('Expiry within 24h but renewal window is not open')
        return initial
    code = api.post_once('/api/free-servers/' + sid + '/renew')
    # HTTP 201 alone is never proof: re-read actual expiry. This also resolves
    # unknown network outcomes safely, without a second POST.
    after = None
    for i in range(4):
        if i: time.sleep(3)
        after = api.resource(sid)
        if get_due(after) > old:
            report(after)
            print('RENEWAL VERIFIED', text_time(old), '->', text_time(get_due(after)), flush=True)
            return after
    report(after)
    new_due = get_due(after)
    if code == 429 and new_due - now() > dt.timedelta(hours=WARNING_HOURS):
        print('Renewal rate-limited; no extension verified. Will check again on next schedule.', flush=True)
        return after
    raise RuntimeError('Renewal not verified (HTTP ' + str(code) + '): expiry did not increase')


def ensure_running(api, sid):
    resource = api.resource(sid); report(resource)
    power = resource.get('power') or {}; state = str(power.get('state') or '').lower()
    if state == 'running':
        print('POWER confirmed running by resource API (see checkedAt)', flush=True)
        return
    if state in ('starting', 'stopping'):
        raise RuntimeError('Power transition in progress: ' + state + '; no blind start')
    if state not in ('offline', 'stopped', 'exited'):
        raise RuntimeError('Unknown power state ' + repr(state) + '; no blind start')
    if resource.get('status') != 'ACTIVE' or 'powerSignals' not in (resource.get('capabilities') or []):
        raise RuntimeError('Cannot safely start: resource inactive or capability missing')
    code = api.post_once('/api/resources/' + sid + '/power', {'signal': 'start'})
    for _ in range(12):
        time.sleep(5)
        r = api.resource(sid); state = str((r.get('power') or {}).get('state') or '').lower()
        print('POWER after start:', state, flush=True)
        if state == 'running':
            report(r); return
        if state not in ('starting', 'stopped', 'offline', 'exited'):
            break
    raise RuntimeError('Start not confirmed running (HTTP ' + str(code) + ', last state ' + state + ')')


def run(api):
    data = api.get('/api/resources')
    items = data.get('items')
    if not isinstance(items, list): raise RuntimeError('Resource list format changed')
    print('RESOURCE INVENTORY', [(x.get('id'), x.get('isFree'), x.get('family'), x.get('rangeCode')) for x in items if isinstance(x, dict)], flush=True)
    targets = [x for x in items if isinstance(x, dict) and x.get('isFree') is True and x.get('family') == 'GAME' and x.get('rangeCode') == 'AGS']
    if not targets: raise RuntimeError('No free game server found; refusing to report success')
    errors = []
    for item in targets:
        sid = item.get('id')
        import uuid
        try:
            if str(uuid.UUID(str(sid))) != sid: raise ValueError('Invalid resource ID')
        except (ValueError, TypeError, AttributeError):
            errors.append('Invalid resource ID'); continue
        try:
            resource = api.resource(sid); report(resource); check_and_renew(api, sid, resource)
        except Exception as exc:
            print('RENEW ERROR', sid, type(exc).__name__, str(exc)[:200], flush=True)
            errors.append('renew ' + sid + ': ' + str(exc)[:160])
        # Perform the safe power check even if renewal could not be performed.
        try:
            ensure_running(api, sid)
        except Exception as exc:
            print('POWER ERROR', sid, type(exc).__name__, str(exc)[:200], flush=True)
            errors.append('power ' + sid + ': ' + str(exc)[:160])
    if errors: raise RuntimeError('; '.join(errors))


def notify_failure(message):
    token, chat = os.getenv('TG_BOT_TOKEN'), os.getenv('TG_CHAT_ID')
    if not token or not chat: return
    try:
        requests.post('https://api.telegram.org/bot' + token + '/sendMessage',
                      json={'chat_id': chat, 'text': 'Arkya 检查失败：' + message[:700]}, timeout=12)
    except requests.RequestException:
        print('Telegram notification failed', flush=True)


def main():
    try:
        run(Arkya(os.environ.get('ARKYA_API_KEY', '').strip()))
        print('Arkya check completed', flush=True)
        return 0
    except Exception as exc:
        message = type(exc).__name__ + ': ' + str(exc)[:600]
        print('ARKYA CHECK FAILED:', message, flush=True)
        notify_failure(message)
        return 1


if __name__ == '__main__': sys.exit(main())
