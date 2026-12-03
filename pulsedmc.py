#!/usr/bin/env python3
"""Check PulsedMC maike and start only when stopped; verify running."""
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = 'https://panel.pulsedmc.net'
SID = '42c6521b'

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class Panel:
    def __init__(self, token):
        if not token: raise RuntimeError('Missing PULSEDMC_API_KEY')
        self.token=token
        self.opener=urllib.request.build_opener(NoRedirect())
    def api(self, path, method='GET', payload=None):
        if path not in ('/resources','/power',''):
            raise RuntimeError('Unexpected endpoint')
        url=BASE+'/api/client/servers/'+SID+path
        headers={'Authorization':'Bearer '+self.token,'Accept':'application/json','User-Agent':'PulsedMC-check/1.0'}
        raw=None
        if payload is not None:
            raw=json.dumps(payload).encode();headers['Content-Type']='application/json'
        req=urllib.request.Request(url,headers=headers,data=raw,method=method)
        try:
            with self.opener.open(req,timeout=25) as r:status,body=r.status,r.read()
        except urllib.error.HTTPError as e:status,body=e.code,e.read()
        try:parsed=json.loads(body) if body else {}
        except (ValueError,UnicodeDecodeError):parsed={}
        return status,parsed if isinstance(parsed,dict) else {}
    def state(self):
        status,data=self.api('/resources')
        attr=data.get('attributes')
        if status!=200 or not isinstance(attr,dict) or not isinstance(attr.get('current_state'),str):
            raise RuntimeError('Resource status unavailable HTTP '+str(status))
        if attr.get('is_suspended') is not False:
            raise RuntimeError('Suspension status unknown or suspended; no power action')
        return attr['current_state'].lower()
    def start(self):
        return self.api('/power','POST',{'signal':'start'})[0]

def process(panel,sleep=time.sleep):
    state=panel.state();print('SERVER',SID,'state',state,flush=True)
    if state=='running':print('Already running; no action',flush=True);return
    if state=='offline':
        try:
            status=panel.start();print('START HTTP',status,flush=True)
        except (urllib.error.URLError,TimeoutError):
            print('Start response unknown; checking without resubmitting',flush=True);status=0
        if status and not 200 <= status < 300:raise RuntimeError('Start rejected HTTP '+str(status))
    elif state=='starting':print('Already starting; wait without another request',flush=True)
    else:raise RuntimeError('Not confirmed offline; no action: '+state)
    for _ in range(30):
        sleep(6);state=panel.state();print('RECHECK',state,flush=True)
        if state=='running':print('Running verified',flush=True);return
        if state not in ('offline','starting'):break
    raise RuntimeError('Running not confirmed; last state '+state)

def main():
    panel=Panel(os.getenv('PULSEDMC_API_KEY','').strip())
    process(panel);print('PulsedMC check completed',flush=True)

if __name__=='__main__':
    try:main()
    except Exception as e:print('PulsedMC FAILED',type(e).__name__,str(e)[:200],flush=True);sys.exit(1)
