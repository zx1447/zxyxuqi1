#!/usr/bin/env python3
"""PulsedMC single-server browser login and verified power management."""
import json, os, sys, time
from urllib.parse import urlparse
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

BASE = 'https://panel.pulsedmc.net'
SID = '42c6521b'

class Panel:
    def __init__(self, driver): self.driver = driver
    def login(self):
        user, password = os.getenv('PULSEDMC_EMAIL',''), os.getenv('PULSEDMC_PASSWORD','')
        if not user or not password: raise RuntimeError('Missing login Secrets')
        stage='open login page'
        try:
            self.driver.get(BASE+'/auth/login')
            stage='fill login form'
            WebDriverWait(self.driver,25).until(lambda d: d.find_element(By.NAME,'username')).send_keys(user)
            self.driver.find_element(By.NAME,'password').send_keys(password)
            stage='submit login and complete normal reCAPTCHA'
            self.driver.find_element(By.CSS_SELECTOR,'button[type=submit]').click()
            WebDriverWait(self.driver,45).until(lambda d: urlparse(d.current_url).path not in ('/auth/login','/auth/login/'))
            u=urlparse(self.driver.current_url)
            if u.hostname!='panel.pulsedmc.net':raise RuntimeError('unexpected host')
            if 'checkpoint' in u.path:raise RuntimeError('additional authentication required')
        except Exception as e:
            try:
                diagnostics=self.driver.execute_script('''
                  const b=document.body?.innerText || '';
                  const q=document.querySelector('[name="g-recaptcha-response"]');
                  const frames=[...document.querySelectorAll('iframe[src*="recaptcha"]')];
                  return {captcha_response_present:!!(q && q.value), recaptcha_frames:frames.length,
                    visible_challenge:frames.some(f=>f.src.includes('/bframe') && f.getBoundingClientRect().width>10 && f.getBoundingClientRect().height>10),
                    visible_credential_error:/invalid credentials|incorrect password|credentials do not match/i.test(b),
                    visible_captcha_error:/captcha.*(failed|required|invalid)|verify.*captcha/i.test(b)};
                ''')
                print('LOGIN DIAGNOSTICS',json.dumps(diagnostics),flush=True)
            except Exception: print('LOGIN DIAGNOSTICS unavailable',flush=True)
            raise RuntimeError('Login not completed at '+stage+' ('+type(e).__name__+')') from e
        print('LOGIN completed',flush=True)

    def api(self, path, method='GET', payload=None):
        if urlparse(self.driver.current_url).hostname != 'panel.pulsedmc.net':raise RuntimeError('Wrong page origin')
        if not path.startswith('/api/client/servers/'+SID):raise RuntimeError('Unexpected API path')
        js='''const [path,method,payload,done]=arguments;
          const xsrf=document.cookie.split('; ').find(x=>x.startsWith('XSRF-TOKEN='));
          const headers={'Accept':'application/json','X-Requested-With':'XMLHttpRequest'};
          if(method==='POST'){headers['Content-Type']='application/json';if(xsrf)headers['X-XSRF-TOKEN']=decodeURIComponent(xsrf.slice(11));}
          fetch(path,{method,headers,credentials:'same-origin',body:payload===null?undefined:JSON.stringify(payload),redirect:'error'})
            .then(async r=>{let body={};try{body=await r.json()}catch(e){};done({status:r.status,body})})
            .catch(()=>done({status:0,body:{}}));'''
        out=self.driver.execute_async_script(js,path,method,payload)
        if not isinstance(out,dict):raise RuntimeError('Invalid API response')
        return out.get('status',0),out.get('body',{})

    def state(self):
        code,body=self.api('/api/client/servers/'+SID+'/resources')
        attr=body.get('attributes') if isinstance(body,dict) else None
        if code!=200 or not isinstance(attr,dict) or not isinstance(attr.get('current_state'),str):
            raise RuntimeError('Resource state unavailable HTTP '+str(code))
        if attr.get('is_suspended') is not False:raise RuntimeError('Suspension status not false; no power action')
        return attr['current_state'].lower()

    def start(self):
        return self.api('/api/client/servers/'+SID+'/power','POST',{'signal':'start'})[0]


def process(panel,sleep=time.sleep):
    state=panel.state();print('SERVER',SID,'state',state,flush=True)
    if state=='running':print('Already running; no action',flush=True);return
    if state=='offline':
        try:
            status=panel.start();print('START HTTP',status,flush=True)
        except Exception:
            print('Start response unknown; checking without resubmitting',flush=True);status=0
        if status and not 200 <= status < 300:raise RuntimeError('Start rejected HTTP '+str(status))
    elif state=='starting':print('Already starting; wait without another request',flush=True)
    else:raise RuntimeError('Not confirmed offline; no action: '+state)
    for _ in range(25):
        sleep(6);state=panel.state();print('RECHECK',state,flush=True)
        if state=='running':print('Running verified',flush=True);return
        if state not in ('offline','starting'):break
    raise RuntimeError('Running not confirmed; last state '+state)


def main():
    opts=webdriver.ChromeOptions()
    for a in ('--no-sandbox','--disable-dev-shm-usage','--no-proxy-server','--window-size=1366,900'):opts.add_argument(a)
    driver=webdriver.Chrome(options=opts);driver.set_page_load_timeout(40);driver.set_script_timeout(30)
    try:
        panel=Panel(driver);panel.login();process(panel);print('PulsedMC check completed',flush=True)
    finally:driver.quit()

if __name__=='__main__':
    try:main()
    except Exception as e:print('PulsedMC FAILED',type(e).__name__,str(e)[:200],flush=True);sys.exit(1)
