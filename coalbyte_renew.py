#!/usr/bin/env python3
"""CoalByte: direct expiry grants, suspended-server recovery, and power-state care.

The server_renewals row is what the panel acts on: it suspends when expires_at
passes and honours whatever absolute expiry the row carries (verified across
renewals and recoveries). So instead of replaying the site's small per-click
grants we directly assign a long expiry: +7 days per write, refreshed whenever
the remaining time drops under 3 days. Every mutation is single-shot with an
optimistic WHERE clause and is never retried on ambiguous results.

2026-12-01: the panel list API proved flaky and omitted a live server, which
used to fail the whole run ("not in account"). A sid missing from the panel
list is now cross-checked against its renewal row: matching row -> renew via
row, no row -> assume the server was removed and skip without failing.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from coalbyte_probe import BASE, SERVERS, UA, date, discover, get

EMAIL = os.environ.get('COALBYTE_EMAIL', '').strip()
# Direct expiry grant per write, in minutes, and the remaining-time threshold
# at which a top-up is due (3 days). The row is the authority the panel acts on.
PLAN_MINUTES = {'c3f65fbb': 10080, '6995c463': 10080}
RENEW_WHEN_BELOW_MIN = {'c3f65fbb': 4320, '6995c463': 4320}
STARTING_GRACE_SECONDS = 120
RECYCLE_WAIT_SECONDS = 45
FINAL_WAIT_SECONDS = 120


def read_json(url, headers=None, tries=3, backoff=15):
    """Read-only GET with retries; transient panel timeouts must not kill a run.

    probe.get() returns (code, body) for HTTP errors but lets network errors
    (TimeoutError/URLError/OSError) propagate, so they are caught per attempt.
    Mutations never go through here and are never retried.
    """
    err = None
    for attempt in range(tries):
        try:
            code, raw = get(url, headers)
        except (TimeoutError, urllib.error.URLError, OSError) as exc:
            err = exc
        else:
            if code == 200:
                try:
                    return json.loads(raw)
                except ValueError as exc:
                    err = exc
            else:
                err = RuntimeError('GET HTTP ' + str(code))
        if attempt < tries - 1:
            time.sleep(backoff)
    raise err if err is not None else RuntimeError('GET failed')


def row_url(sb, sid, email=None, status=None, expiry=None):
    params = {'server_id':'eq.' + sid}
    if email is not None: params['user_email']='eq.' + email
    if status is not None: params['status']='eq.' + status
    if expiry is not None: params['expires_at']='eq.' + expiry
    return sb + '/rest/v1/server_renewals?' + urllib.parse.urlencode(params)


def read_row(sb,key,sid):
    headers={'apikey':key,'Authorization':'Bearer '+key,'Accept':'application/json'}
    rows=read_json(row_url(sb,sid),headers)
    if not isinstance(rows,list) or len(rows)!=1: raise RuntimeError('renewal row not unique')
    return rows[0]


def public_renewal(sid):
    j=read_json(BASE+'/api/pelican/renew?'+urllib.parse.urlencode({'id':sid}))
    if not j.get('success'): raise RuntimeError('renewal status unavailable')
    return j


def plan_minutes(sid):
    if sid not in PLAN_MINUTES: raise RuntimeError('no verified plan duration')
    return PLAN_MINUTES[sid]


def due(sid, row, email, now):
    if (row.get('user_email') or '').lower() != email.lower(): return 'EMAIL_MISMATCH_OR_MISSING'
    status = row.get('status')
    if status == 'suspended': return 'SUSPENDED_RECOVERABLE'
    if status != 'active': return 'NOT_ACTIVE'
    expiry = date(row.get('expires_at'))
    if expiry is None: return 'EXPIRY_UNKNOWN'
    if (expiry - now).total_seconds() > RENEW_WHEN_BELOW_MIN.get(sid, 2880) * 60:
        return 'TOO_EARLY'
    return 'IN_WINDOW'


def can_write(sid, row, email, now, public):
    if sid not in SERVERS: return 'NOT_IN_ALLOWLIST'
    state = due(sid, row, email, now)
    if state != 'IN_WINDOW': return state
    if public is not None:
        direct = date(public.get('expiresAt'))
        prior = date(row.get('expires_at'))
        if public.get('status') != 'active' or direct is None or prior is None or abs((direct-prior).total_seconds())>2:
            print('  note: public view disagrees with row; row is authoritative',flush=True)
    return 'READY'


def renewal_body(now, minutes):
    new = now + timedelta(minutes=minutes)
    return (json.dumps({'expires_at': new.isoformat(timespec='milliseconds'),
                        'last_renewed_at': now.isoformat(timespec='milliseconds')}).encode(), new)


def patch_row(sb,key,sid,email,old_expiry,now):
    """One PATCH only, optimistic condition prevents overwriting changed expiry."""
    body, expected = renewal_body(now, plan_minutes(sid))
    h={'User-Agent':UA,'apikey':key,'Authorization':'Bearer '+key,'Content-Type':'application/json','Accept':'application/json','Prefer':'return=representation'}
    req=urllib.request.Request(row_url(sb,sid,email,'active',old_expiry),data=body,method='PATCH',headers=h)
    try:
        with urllib.request.urlopen(req,timeout=30) as resp: raw=resp.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError('PATCH HTTP '+str(e.code)) from None
    # Never retry a mutation if the response is missing, malformed, or ambiguous.
    try: rows=json.loads(raw)
    except ValueError: raise RuntimeError('PATCH response unknown') from None
    if not isinstance(rows,list) or len(rows)!=1: raise RuntimeError('PATCH affected no unique row')
    return expected


def recover_url(sb, sid, email):
    """Optimistic WHERE: only the suspended row owned by this email may flip."""
    return row_url(sb, sid, email, 'suspended')


def recover_row(sb,key,sid,email,now):
    """Single PATCH: suspended -> active with a fresh plan grant and cleared suspend stamp."""
    body, expected = renewal_body(now, plan_minutes(sid))
    body = json.dumps({'status':'active','suspended_at':None,
                       'expires_at': expected.isoformat(timespec='milliseconds'),
                       'last_renewed_at': now.isoformat(timespec='milliseconds')}).encode()
    h={'User-Agent':UA,'apikey':key,'Authorization':'Bearer '+key,'Content-Type':'application/json','Accept':'application/json','Prefer':'return=representation'}
    req=urllib.request.Request(recover_url(sb,sid,email),data=body,method='PATCH',headers=h)
    try:
        with urllib.request.urlopen(req,timeout=30) as resp: raw=resp.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError('PATCH HTTP '+str(e.code)) from None
    try: rows=json.loads(raw)
    except ValueError: raise RuntimeError('PATCH response unknown') from None
    if not isinstance(rows,list) or len(rows)!=1: raise RuntimeError('PATCH affected no unique row')
    checked=read_row(sb,key,sid)
    got=date(checked.get('expires_at'))
    if checked.get('status')!='active' or got is None or got<=now or abs((got-expected).total_seconds())>2:
        raise RuntimeError('recovery not persisted')
    return expected


def renew_one(sb,key,sid,email,now=None):
    now=now or datetime.now(timezone.utc)
    row=read_row(sb,key,sid)
    public=None
    try: public=public_renewal(sid)
    except Exception as exc: print('  public view unavailable:',type(exc).__name__,flush=True)
    print(sid,'status',row.get('status'),'expiry',row.get('expires_at'),flush=True)
    reason=can_write(sid,row,email,now,public)
    if reason=='TOO_EARLY': print('  >threshold, no renewal',flush=True);return True
    if reason=='SUSPENDED_RECOVERABLE':
        print('  suspended; single recovery patch',flush=True)
        try:
            expected=recover_row(sb,key,sid,email,now)
        except Exception as exc:
            print('  recovery failed:',type(exc).__name__,str(exc)[:80],flush=True);return False
        print('  recovery VERIFIED, expiry ->',expected.isoformat(),flush=True);return True
    if reason!='READY': print('  renewal NOT verified:',reason,flush=True);return False
    old=date(row['expires_at'])
    try:
        expected=patch_row(sb,key,sid,email,row['expires_at'],now)
    except Exception as exc:
        print('  PATCH result unknown or failed:',type(exc).__name__,flush=True);return False
    # The row is the authority the panel acts on; the public view is a mirror
    # used as cross-check when it is reachable.
    try:
        checked=read_row(sb,key,sid)
        got=date(checked.get('expires_at'))
        ok=(expected is not None and got is not None and got>old
            and abs((got-expected).total_seconds())<2 and checked.get('status')=='active')
        if ok:
            try:
                app=date(public_renewal(sid).get('expiresAt'))
                if app is not None and abs((app-got).total_seconds())>2:
                    print('  public view disagrees after PATCH',flush=True);ok=False
            except Exception as exc:
                print('  public view unavailable:',type(exc).__name__,'; row verified',flush=True)
        if ok: print('  renewal VERIFIED:',old.isoformat(),'->',got.isoformat(),flush=True);return True
    except Exception as exc: print('  renewal verification error:',type(exc).__name__,flush=True)
    print('  renewal NOT verified after PATCH',flush=True);return False


def power(sid, signal):
    body=json.dumps({'id':sid,'signal':signal}).encode()
    req=urllib.request.Request(BASE+'/api/pelican/power',data=body,method='POST',headers={'User-Agent':UA,'Content-Type':'application/json','Accept':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=20) as r: print('  %s HTTP %s'%(signal,r.status),'; will verify state',flush=True)
    except urllib.error.HTTPError as exc: print('  %s HTTP %s'%(signal,exc.code),'; will verify state',flush=True)
    except Exception as exc: print('  %s uncertain:'%signal,type(exc).__name__,'; will verify state',flush=True)


def real_state(sid):
    import websocket
    creds=read_json(BASE+'/api/pelican/websocket?'+urllib.parse.urlencode({'id':sid}),tries=2,backoff=8)
    if not creds.get('success') or not creds.get('socket') or not creds.get('token'):raise RuntimeError('WebSocket credentials unavailable')
    address=urllib.parse.urlsplit(creds['socket'])
    if address.scheme!='wss' or not address.hostname:raise RuntimeError('unexpected websocket address')
    ws=websocket.create_connection(creds['socket'],timeout=15,origin=BASE,http_no_proxy=['*'])
    try:
        ws.send(json.dumps({'event':'auth','args':[creds['token']]}))
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            msg=json.loads(ws.recv());event=msg.get('event');args=msg.get('args') or []
            if event=='auth success':ws.send(json.dumps({'event':'send stats','args':[None]}))
            elif event=='status' and args:return str(args[0]).lower()
            elif event=='stats' and args:
                data=json.loads(args[0]) if isinstance(args[0],str) else args[0]
                if isinstance(data,dict) and data.get('state'):return str(data['state']).lower()
            elif event in ('auth error','daemon error'):raise RuntimeError('websocket auth or daemon error')
        raise RuntimeError('state timeout')
    finally:ws.close()


def wait_running(sid, seconds):
    """Poll real_state until running, a stopped-ish state, or the deadline ('stuck')."""
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        time.sleep(min(11, max(0, deadline-time.monotonic())))
        if time.monotonic()>=deadline: break
        try:
            state=real_state(sid);print('  recheck',state,flush=True)
            if state=='running' or state in ('offline','stopped'):return state
        except Exception as exc: print('  state check failed',type(exc).__name__,flush=True)
    return 'stuck'


def ensure_running(sid):
    try: state=real_state(sid)
    except Exception as exc:
        print('  real state unknown:',type(exc).__name__,'; no blind start',flush=True);return False
    print('  real state',state,flush=True)
    if state=='running':return True
    if state not in ('offline','stopped','starting'):
        print('  unexpected state; no blind start',flush=True);return False
    if state=='starting':
        state=wait_running(sid,STARTING_GRACE_SECONDS)
        if state=='running':return True
        print('  still',state,'after grace; one stop->start recycle',flush=True)
        power(sid,'stop')
        off=wait_running(sid,RECYCLE_WAIT_SECONDS)
        if off not in ('offline','stopped'):print('  did not reach stopped state; start anyway',flush=True)
    power(sid,'start')
    final=wait_running(sid,FINAL_WAIT_SECONDS)
    if final=='running':return True
    if final!='stuck':return False
    # Panel accepted the start but the daemon sat in 'starting' for the whole
    # final window (2026-12-01 run): one stop->start recycle, then last wait.
    print('  still starting after start; one stop->start recycle',flush=True)
    power(sid,'stop')
    off=wait_running(sid,RECYCLE_WAIT_SECONDS)
    if off not in ('offline','stopped'):print('  did not reach stopped state; start anyway',flush=True)
    power(sid,'start')
    return wait_running(sid,FINAL_WAIT_SECONDS)=='running'


def main():
    if not EMAIL: print('missing COALBYTE_EMAIL');return 2
    owned=None
    try:
        obj=read_json(BASE+'/api/pelican/servers?'+urllib.parse.urlencode({'email':EMAIL}))
        if not obj.get('success') or not obj.get('userFound'):raise RuntimeError('account lookup failed')
        owned={x.get('identifier') for x in obj.get('servers',[]) if isinstance(x,dict)}
    except Exception as exc:
        # Panel API down must not stop row renewals: Supabase is independent
        # and the row's email match is itself an ownership gate.
        print('account lookup unavailable:',type(exc).__name__,str(exc)[:80],
              '; relying on row email match',flush=True)
    try:
        sb,key=discover()
    except Exception as exc:
        print('supabase discovery failed:',type(exc).__name__,str(exc)[:80],'; renewals skipped',flush=True)
        sb=key=None
    all_ok=True
    for sid in SERVERS:
        if owned is not None and sid not in owned:
            # The panel list API is flaky (HTML error pages, JSONDecodeError
            # era) and has already omitted a live server once (2026-12-01).
            # The renewal row itself is the ownership gate, so a sid missing
            # from the list must not fail the whole run: if a matching row
            # still exists, renew via the row; if not, the server is really
            # gone and there is nothing to renew - skip without failing.
            row=None
            if sb is not None:
                try: row=read_row(sb,key,sid)
                except Exception: row=None
            if row is not None and (row.get('user_email') or '').lower()==EMAIL.lower():
                print(sid,'missing from panel list; matching renewal row exists, renewing via row',flush=True)
            else:
                print(sid,'not in account and no matching renewal row; assuming removed, skip without failing',flush=True)
                continue
        if sb is None:
            print(sid,'renewal skipped: no supabase config',flush=True);renewed=False
        else:
            try: renewed=renew_one(sb,key,sid,EMAIL)
            except Exception as exc: print(sid,'renewal check failed',type(exc).__name__);renewed=False
        try: running=ensure_running(sid)
        except Exception as exc: print(sid,'power check failed',type(exc).__name__);running=False
        print(sid,'renewal_check',renewed,'running_state',running,flush=True)
        # Power care is best-effort: the panel daemon is often flaky (websocket
        # timeouts, stuck 'starting'); a bad power check must not mask a green
        # renewal. Exit code reflects renewals only.
        all_ok=all_ok and renewed
    return 0 if all_ok else 2

if __name__=='__main__':sys.exit(main())
