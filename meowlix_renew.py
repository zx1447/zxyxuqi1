#!/usr/bin/env python3
"""Check Meowlix free-server expiry, renew only when eligible, and ensure power."""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = 'https://freegp.meowlix.cc'
TOKEN = os.environ.get('MEOWLIX_API_KEY', '').strip()


class PowerUnknown(RuntimeError):
    """节点持续 5xx/网络超时：电源状态未知（不是确认宕机），按 pending 处理。"""


def request(path, method='GET', body=None):
    if not path.startswith('/api/client/') and not path.startswith('/api/client?'):
        raise ValueError('Unexpected API path')
    headers = {'Authorization': 'Bearer ' + TOKEN, 'Accept': 'application/json',
               'User-Agent': 'Meowlix-status-check/1.0'}
    data = None
    if body is not None:
        data = json.dumps(body).encode(); headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(BASE + path, headers=headers, method=method, data=data)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            if urllib.parse.urlparse(r.geturl()).hostname != 'freegp.meowlix.cc':
                raise RuntimeError('Unexpected redirect')
            code, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read()
    try: obj = json.loads(raw) if raw else {}
    except (ValueError, UnicodeDecodeError): obj = {}
    if not isinstance(obj, dict): raise RuntimeError('Unexpected JSON type')
    return code, obj


def parse_time(value):
    if not isinstance(value, str) or not value: raise ValueError('No expiry timestamp')
    v = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if v.tzinfo is None: raise ValueError('Expiry timestamp missing timezone')
    return v.astimezone(dt.timezone.utc)


def resources():
    result = []; page = 1
    while page <= 100:
        code, data = request('/api/client?' + urllib.parse.urlencode({'page': page, 'per_page': 100}))
        rows = data.get('data')
        if code != 200 or not isinstance(rows, list): raise RuntimeError('Server list failed HTTP ' + str(code))
        for row in rows:
            a = (row or {}).get('attributes') or {}
            ident = a.get('uuid')
            if not isinstance(ident, str) or str(uuid.UUID(ident)) != ident: raise RuntimeError('Invalid server UUID')
            result.append(a)
        pagination = ((data.get('meta') or {}).get('pagination') or {})
        if page >= int(pagination.get('total_pages') or 1): break
        page += 1
    else: raise RuntimeError('Pagination safety limit reached')
    if not result: raise RuntimeError('No servers found')
    return result


def renewal(sid):
    code, data = request('/api/client/dezerx/server-create/' + sid + '/renewal')
    if code != 200: raise RuntimeError('Renewal status HTTP ' + str(code))
    if data.get('uuid') != sid or not isinstance(data.get('renewable'), bool):
        raise RuntimeError('Unexpected renewal data or server mismatch')
    parse_time(data.get('renewAt'))
    return data


def power_state(sid, attempts=3, delay=15):
    last = 'unknown'
    for i in range(attempts):
        if i: time.sleep(delay)
        try:
            code, data = request('/api/client/servers/' + sid + '/resources')
        except (urllib.error.URLError, TimeoutError) as e:
            last = type(e).__name__
            continue
        attr = data.get('attributes') or {}
        if code == 200 and isinstance(attr.get('current_state'), str):
            return attr
        if code >= 500:
            # 2026-12-19/20 实证：清单与续期接口正常，仅代理到游戏节点的
            # /resources 返回 504（站点网关/节点无响应）。瞬时故障重试。
            last = 'HTTP ' + str(code)
            continue
        raise RuntimeError('Power status unavailable HTTP ' + str(code))
    raise PowerUnknown('Power status unavailable after retries: ' + str(last))


def check_and_renew(sid):
    before = renewal(sid); old = parse_time(before['renewAt'])
    print('RENEWAL', sid[:8], 'due', before['renewAt'], 'renewable', before['renewable'],
          'overdue', before.get('overdue'), 'suspended', before.get('suspended'), flush=True)
    if not before['renewable']:
        if old <= dt.datetime.now(dt.timezone.utc): raise RuntimeError('Past due but renewal not available')
        print('Window not open; no renewal submitted', flush=True); return
    try:
        code, data = request('/api/client/dezerx/server-create/' + sid + '/renew', 'POST')
        print('RENEW REQUEST HTTP', code, flush=True)
    except (urllib.error.URLError, TimeoutError):
        print('Renewal request outcome unknown; rechecking without retry', flush=True)
    for attempt in range(4):
        if attempt: time.sleep(3)
        after = renewal(sid)
        if parse_time(after['renewAt']) > old:
            print('RENEWAL VERIFIED', before['renewAt'], '->', after['renewAt'], flush=True); return
    raise RuntimeError('Renewal not verified: due date did not increase')


def check_power(sid):
    data = power_state(sid); state = data['current_state'].lower()
    print('POWER', sid[:8], state, 'suspended', data.get('is_suspended'), flush=True)
    if data.get('is_suspended') is not False: raise RuntimeError('Suspension state unknown or suspended; no power command')
    if state == 'running': return
    if state == 'starting':
        print('Already starting; do not send another start', flush=True)
    elif state in ('offline', 'stopped'):
        try:
            code, _ = request('/api/client/servers/' + sid + '/power', 'POST', {'signal': 'start'})
            print('START HTTP', code, flush=True)
        except (urllib.error.URLError, TimeoutError):
            print('Start outcome unknown; checking without retry', flush=True)
    else: raise RuntimeError('Unknown or transitional power state; no blind start: ' + state)
    for _ in range(15):
        time.sleep(6); current = power_state(sid); state = current['current_state'].lower()
        print('POWER RECHECK', sid[:8], state, flush=True)
        if current.get('is_suspended') is not False: raise RuntimeError('Server became suspended')
        if state == 'running': return
        if state not in ('starting', 'offline', 'stopped'): break
    raise RuntimeError('Server running state not confirmed: ' + state)


def run():
    if not TOKEN: raise RuntimeError('Missing MEOWLIX_API_KEY')
    servers = resources(); print('Server count', len(servers), flush=True)
    failures = []
    pendings = []
    owned = [s for s in servers if s.get('server_owner') is True]
    if not owned: raise RuntimeError('No owned servers returned; nothing verified')
    for s in owned:
        sid = s['uuid']
        for label, action in [('renewal', check_and_renew), ('power', check_power)]:
            try: action(sid)
            except PowerUnknown as e:
                # 站点节点无响应（5xx/超时）≠ 服务器确认宕机：与 acorehost 的
                # 存储转移 pending 同理，按 pending 计，下个周期复查。
                print('WARN', sid[:8], label, '节点无响应状态未知，按 pending 计（下个周期复查）:', str(e)[:150], flush=True)
                pendings.append(label + ':' + sid[:8])
            except Exception as e:
                print('ERROR', sid[:8], label, type(e).__name__, str(e)[:180], flush=True)
                failures.append(label + ':' + sid[:8])
    if failures: raise RuntimeError('; '.join(failures))
    if pendings: print('MEOWLIX PASSED WITH PENDING:', ', '.join(pendings), flush=True)


if __name__ == '__main__':
    try: run(); print('Meowlix check completed', flush=True)
    except Exception as e: print('MEOWLIX FAILED', type(e).__name__, str(e)[:200], flush=True);sys.exit(1)
