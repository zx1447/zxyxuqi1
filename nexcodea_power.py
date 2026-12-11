"""Check the explicitly supplied NICE panel server and start only if stopped."""
import os
import time
import requests

BASE = 'https://panel.nexcodea.com/api/client/servers/e0754ce8'

def make_session():
    key=os.environ.get('NEXCODEA_PANEL_API_KEY','')
    if not key:raise RuntimeError('Missing NEXCODEA_PANEL_API_KEY')
    s=requests.Session()
    s.headers.update({'Authorization':'Bearer '+key,'Accept':'application/json','User-Agent':'NexCodea-status-check/1.0'})
    return s

def get_state(s):
    r=s.get(BASE+'/resources',timeout=25,allow_redirects=False)
    if r.status_code!=200:raise RuntimeError(f'Resources HTTP {r.status_code}')
    try:a=r.json()['attributes']
    except (KeyError,ValueError,TypeError) as exc:raise RuntimeError('Unexpected resources response') from exc
    if a.get('is_suspended') is not False:raise RuntimeError('Suspended or suspension state unknown; will not start')
    state=a.get('current_state')
    if state not in ('running','offline','starting','stopping'):raise RuntimeError('Unknown server state; will not start')
    return state

def ensure_running(s):
    state=get_state(s);print('NICE panel state:',state,flush=True)
    if state=='running':return
    if state=='stopping':raise RuntimeError('Server is stopping; will not start or restart')
    if state=='offline':
        try:
            r=s.post(BASE+'/power',json={'signal':'start'},timeout=25,allow_redirects=False)
            print('Start request HTTP',r.status_code,flush=True)
            if r.status_code not in (200,202,204):raise RuntimeError(f'Start rejected HTTP {r.status_code}')
        except (requests.ConnectionError,requests.Timeout):
            # A timeout may mean the start was accepted; do not send a second POST.
            print('Start request outcome unknown; checking actual state without retry',flush=True)
    # Existing starting state is monitored, not restarted.
    for _ in range(24):
        time.sleep(5)
        state=get_state(s)
        print('NICE state after check:',state,flush=True)
        if state=='running':print('NICE running verified',flush=True);return
        if state=='stopping':raise RuntimeError('Server is stopping; no restart')
    raise RuntimeError(f'Server did not reach running; last state {state}')

def main():ensure_running(make_session())
if __name__=='__main__':main()
