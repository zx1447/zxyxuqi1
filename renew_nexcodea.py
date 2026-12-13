#!/usr/bin/env python3
"""Nexcodea: real-browser renewal with real ad-tab and expiry verification.

Never fabricates a completed view or bypasses an ad blocker. One bounded run,
no self-dispatch. Stop on ambiguous state or any unverified action.

Runner-side stalls (GitHub cron 延迟丢跑 + runner 到站点的网络间歇卡死) showed
up as bare TimeoutException with no stage info, so every stage is timed and
page loads / login are retried within the run budget.
"""
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import urlparse

from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

BASE = 'https://clientes.nexcodea.com'
# The site permits a maximum of 24 hours. Reserve as much as possible while
# leaving the advertised 30-minute grant available without overfilling.
TARGET_SECONDS = 23 * 3600 + 30 * 60
RUN_BUDGET_SECONDS = 28 * 60  # 35-minute job leaves time for setup and panel power check


def log(message):
    print(message, flush=True)


def budget_left(deadline):
    return deadline - time.monotonic()


def load_page(driver, url, attempts=2):
    """GET with one retry: a stalled load must not abort the whole run."""
    path = urlparse(url).path or '/'
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        try:
            driver.get(url)
            log(f'🌐 {path} 加载完成，用时 {time.monotonic() - started:.1f}s')
            return
        except Exception as e:
            log(f'⚠️ 第 {attempt}/{attempts} 次加载 {path} 失败: {type(e).__name__}（{time.monotonic() - started:.1f}s）')
            if attempt == attempts:
                raise
            time.sleep(4)


def expiry_from_text(text):
    match = re.search(r'Vence:\s*(\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2})', text)
    return datetime.strptime(match.group(1), '%d/%m/%Y %H:%M') if match else None


def time_extended(before, after):
    return before is not None and after is not None and after > before


def cooldown_delay(seconds, budget_remaining):
    """Return a bounded wait; None means the run budget ends first."""
    if seconds <= 0:
        return 0
    delay = seconds + 1
    return delay if delay <= budget_remaining else None


def has_safe_buffer(seconds):
    """Three normal 4-hour schedule intervals, not a guarantee of punctual cron."""
    return seconds >= 12 * 3600


def ad_tab_loaded(info):
    """Verify the real ad tab navigated, not that an actual ad was viewed."""
    return info.get('ready') == 'complete' and 200 <= int(info.get('status') or 0) < 400


def login(driver):
    username = os.environ.get('NEXCODEA_USERNAME', '').strip()
    password = os.environ.get('NEXCODEA_PASSWORD', '')
    if not username or not password:
        raise RuntimeError('缺少账号 Secrets')
    log(f'使用账号 {username[:3]}***（长度 {len(username)}）/ 密码（长度 {len(password)}）')
    stage = time.monotonic()
    load_page(driver, BASE + '/login')
    driver.find_element(By.NAME, 'email').send_keys(username)
    driver.find_element(By.NAME, 'password').send_keys(password)
    iframe = WebDriverWait(driver, 25).until(
        lambda d: d.find_element(By.CSS_SELECTOR, 'iframe[src*="recaptcha/api2/anchor"]'))
    log(f'recaptcha iframe 出现（登录开始后 {time.monotonic() - stage:.1f}s）')
    driver.switch_to.frame(iframe)
    WebDriverWait(driver, 25).until(EC.element_to_be_clickable((By.ID, 'recaptcha-anchor'))).click()
    log(f'anchor 已点击（{time.monotonic() - stage:.1f}s），等待 token')
    driver.switch_to.default_content()
    WebDriverWait(driver, 25).until(lambda d: bool(d.execute_script(
        "return document.querySelector('[name=g-recaptcha-response]')?.value || ''")))
    log(f'recaptcha token 已取得（{time.monotonic() - stage:.1f}s）')
    driver.find_element(By.CSS_SELECTOR, 'form button[type=submit]').click()
    try:
        WebDriverWait(driver, 35).until(lambda d: urlparse(d.current_url).path != '/login')
    except Exception:
        # Bring back the site's own words so a rejected login is readable in CI.
        state = driver.execute_script('''
          const a = document.querySelector('.nx-auth-alert, .alert, [role=alert]');
          return {url: location.href, title: document.title,
                  alert: a ? a.innerText.trim() : '',
                  body_head: (document.body.innerText || '').trim().slice(0, 180)};
        ''')
        alert = str(state.get('alert') or state.get('body_head') or '')
        if 'credenciales' in alert.lower():
            reason = '凭证不匹配（站点拒绝该账号/密码，需人工核实）'
        elif 'intentos' in alert.lower() or 'demasiado' in alert.lower():
            reason = '触发站点登录限流，稍后重试'
        elif 'expired' in str(state.get('title', '')).lower() or '419' in str(state.get('url', '')):
            reason = 'CSRF/会话失效（419）'
        else:
            reason = f'站点反馈: {alert[:120]!r}'
        raise RuntimeError(f'登录提交后未跳转（{state.get("url")}）: {reason}')
    if urlparse(driver.current_url).hostname != 'clientes.nexcodea.com':
        raise RuntimeError('登录后的域名不符合预期')
    log(f'✅ 浏览器登录成功（登录阶段共 {time.monotonic() - stage:.1f}s）')


def card_info(card):
    text = card.text
    identifier = card.get_attribute('data-free-server')
    remaining = int(card.get_attribute('data-remaining') or '0')
    name = text.splitlines()[0] if text.splitlines() else '?'
    expiry = expiry_from_text(text)
    if not identifier or not expiry:
        raise RuntimeError('服务器卡片缺少 ID 或可识别到期时间')
    return identifier, name, remaining, expiry


def read_cards(driver):
    load_page(driver, BASE + '/tiempo-gratis')
    elements = WebDriverWait(driver, 25).until(lambda d: d.find_elements(By.CSS_SELECTOR, '[data-free-server]'))
    return [card_info(c) for c in elements]


def find_card(driver, identifier):
    for card in driver.find_elements(By.CSS_SELECTOR, '[data-free-server]'):
        if card.get_attribute('data-free-server') == identifier:
            return card
    raise RuntimeError('复查时找不到对应服务器')


def visible_ad_info(driver):
    return driver.execute_script('''
      const good = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
        return s.display !== 'none' && s.visibility !== 'hidden' && Number(s.opacity) > 0 &&
               r.width >= 30 && r.height >= 30; };
      const media = [...document.querySelectorAll('img,video,canvas,iframe,svg,embed,object')].filter(good);
      const body = document.body;
      return {ready: document.readyState,
              status: performance.getEntriesByType('navigation')[0]?.responseStatus || 0,
              visible_text_chars: body && good(body) ? (body.innerText || '').trim().length : 0,
              visible_media: media.length};
    ''')


def stop_on_ambiguous_completion(action):
    """Once completion may have been sent, a timeout must never cause a retry."""
    try:
        return action()
    except TimeoutException as exc:
        raise RuntimeError('完成操作或续后确认超时，结果不明；本轮不重试') from exc


def view_one_ad(driver, identifier, name):
    card = find_card(driver, identifier)
    _, _, before_seconds, before_expiry = card_info(card)
    button = card.find_element(By.CSS_SELECTOR, '[data-ad-start]')
    cooldown = int(card.get_attribute('data-cooldown') or '0')
    if cooldown > 0 or not button.is_enabled():
        raise RuntimeError(f'[{name}] 广告暂不可用，冷却 {cooldown}s')
    button.click()
    link = WebDriverWait(driver, 25).until(lambda d: (
        lambda e: e if e.get_attribute('href') and
        urlparse(e.get_attribute('href')).scheme in ('https', 'http') and
        urlparse(e.get_attribute('href')).hostname != 'clientes.nexcodea.com' else False
    )(d.find_element(By.ID, 'nc-free-open')))
    countdown = driver.find_element(By.ID, 'nc-free-count').text.strip()
    if not countdown.isdigit() or not 1 <= int(countdown) <= 120:
        raise RuntimeError(f'[{name}] 广告倒计时无效')
    original = driver.current_window_handle
    old_handles = set(driver.window_handles)
    link.click()
    WebDriverWait(driver, 20).until(lambda d: len(set(d.window_handles) - old_handles) > 0)
    popup = next(iter(set(driver.window_handles) - old_handles))
    driver.switch_to.window(popup)
    time.sleep(8)
    u = urlparse(driver.current_url)
    if u.scheme not in ('http', 'https') or u.hostname == 'clientes.nexcodea.com':
        raise RuntimeError(f'[{name}] 广告标签未正常打开')
    info = visible_ad_info(driver)
    log(f'[{name}] 广告页检查: HTTP={info.get("status")}, 可见文字={info.get("visible_text_chars")}, 可见媒体={info.get("visible_media")}')
    if not ad_tab_loaded(info):
        raise RuntimeError(f'[{name}] 广告标签未成功加载，停止，不点击完成')
    if not info.get('visible_text_chars') and not info.get('visible_media'):
        log(f'⚠️ [{name}] 广告标签空白；按照用户要求继续，不声称广告内容已展示')
    # Keep the actual ad tab open and foreground for the full site countdown.
    time.sleep(int(countdown) + 2)
    if popup not in driver.window_handles:
        raise RuntimeError(f'[{name}] 广告标签提前关闭')
    driver.switch_to.window(original)
    WebDriverWait(driver, 60).until(lambda d: d.find_element(By.ID, 'nc-free-continue').is_enabled())
    def finish_and_verify():
        # The click itself or any later operation may time out after acceptance.
        driver.find_element(By.ID, 'nc-free-continue').click()
        WebDriverWait(driver, 25).until(lambda d: d.find_element(By.ID, 'nc-free-step-done').is_displayed())
        log(f'[{name}] 站点提示: ' + driver.find_element(By.ID, 'nc-free-done-text').text[:150])
        if popup in driver.window_handles:
            driver.switch_to.window(popup)
            driver.close()
            driver.switch_to.window(original)
        cards = read_cards(driver)
        found = [item for item in cards if item[0] == identifier]
        if len(found) != 1:
            raise RuntimeError(f'[{name}] 续后卡片无法唯一确认')
        _, _, after_seconds, after_expiry = found[0]
        if not time_extended(before_expiry, after_expiry):
            raise RuntimeError(f'[{name}] 未能确认到期时间延长，不重试完成请求')
        log(f'✅ [{name}] 到期推进: {before_expiry} → {after_expiry}；剩余 {after_seconds // 60} 分钟')
        return after_seconds
    return stop_on_ambiguous_completion(finish_and_verify)


def service_state(body, name):
    # Match the server's own name line and immediately following status line.
    # Searching a long substring could accidentally associate a different server's state.
    pattern = r'^' + re.escape(name) + r'\s*\n\s*(Online|Offline|Suspendido|Pendiente|Iniciando|Stopping|Starting)\s*$'
    m = re.search(pattern, body, re.I | re.M)
    return m.group(1).lower() if m else None


def check_services(driver, names):
    """Read portal status; do not fabricate a running or power-start result."""
    load_page(driver, BASE + '/servers')
    try:
        WebDriverWait(driver, 20).until(lambda d: all(service_state(d.find_element(By.TAG_NAME, 'body').text, n) for n in names))
    except Exception:
        pass
    body = driver.find_element(By.TAG_NAME, 'body').text
    all_ok = True
    for name in names:
        state = service_state(body, name)
        if state == 'online':
            log(f'🖥 [{name}] 客户端列表显示 Online；未独立验证进程运行')
        else:
            log(f'❌ [{name}] 列表状态={state or "未知"}；尚未验证安全启动接口，请人工检查')
            all_ok = False
    return all_ok


def main():
    opt = webdriver.ChromeOptions()
    for arg in ('--no-sandbox', '--disable-dev-shm-usage', '--no-proxy-server', '--window-size=1366,900'):
        opt.add_argument(arg)
    driver = webdriver.Chrome(options=opt)
    driver.set_page_load_timeout(45)
    deadline = time.monotonic() + RUN_BUDGET_SECONDS
    failed = False
    names = []
    try:
        logged_in = False
        last_login_err = ''
        for attempt in range(1, 3):
            if attempt > 1 and budget_left(deadline) < 150:
                log('⏹ 预算不足以再试一次登录，停止')
                break
            try:
                login(driver)
                logged_in = True
                break
            except Exception as e:
                last_login_err = str(e)[:200]
                log(f'⚠️ 登录尝试 {attempt}/2 失败: {type(e).__name__}: {str(e)[:120]}')
        if not logged_in:
            raise RuntimeError(f'两次登录尝试均未成功；最后一次: {last_login_err}')
        cards = read_cards(driver)
        names = [x[1] for x in cards]
        if not cards:
            body_head = driver.find_element(By.TAG_NAME, 'body').text
            raise RuntimeError(f'没有免费服务器；页面显示: {body_head[:150]!r}')
        log(f'免费服务器数量: {len(cards)}')
        # Round-robin across servers so the first server cannot consume the
        # entire time budget while leaving later servers unchecked. Each server
        # may defer one timeout-induced retry to a later round.
        pending = {item[0]: item[1] for item in cards}
        latest = {item[0]: item[2] for item in cards}
        retried = set()
        while pending and time.monotonic() < deadline:
            did_work = False
            delays = []
            for identifier, name in list(pending.items()):
                if time.monotonic() >= deadline:
                    break
                try:
                    found = [x for x in read_cards(driver) if x[0] == identifier]
                    if len(found) != 1:
                        raise RuntimeError('服务器卡片不唯一')
                    _, _, remaining, expiry = found[0]
                    latest[identifier] = remaining
                    log(f'[{name}] 剩余 {remaining // 60} 分钟，到期 {expiry}（面板时区）')
                    if remaining >= TARGET_SECONDS:
                        log(f'✅ [{name}] 已接近站点 24 小时上限')
                        del pending[identifier]
                        continue
                    card = find_card(driver, identifier)
                    cooldown = int(card.get_attribute('data-cooldown') or '0')
                    if cooldown > 0:
                        log(f'⏳ [{name}] 站点冷却 {cooldown}s')
                        delays.append(cooldown)
                        continue
                    latest[identifier] = view_one_ad(driver, identifier, name)
                    did_work = True
                except TimeoutException as e:
                    if identifier in retried:
                        log(f'❌ [{name}] 超时且重试过一次，停止: {str(e)[:150]}')
                        failed = True
                        del pending[identifier]
                        continue
                    retried.add(identifier)
                    did_work = True  # 保留该服务器到下一轮，预算允许时再试一次
                    log(f'⚠️ [{name}] 超时（{str(e)[:90]}），本轮稍后重试一次')
                except Exception as e:
                    log(f'❌ [{name}] 处理未完成: {type(e).__name__}: {str(e)[:180]}')
                    failed = True
                    del pending[identifier]
            if pending and not did_work:
                if not delays:
                    break
                delay = cooldown_delay(min(delays), deadline - time.monotonic())
                if delay is None:
                    break
                time.sleep(delay)
        for identifier, name in pending.items():
            seconds = latest.get(identifier, 0)
            if has_safe_buffer(seconds):
                log(f'⚠️ [{name}] 本轮预算结束，未满目标；已核实剩余约 {seconds // 60} 分钟（定时可能延迟）')
            else:
                log(f'❌ [{name}] 本轮预算结束且剩余少于 12 小时，需关注')
                failed = True
        # The workflow checks actual panel power separately, even if renewal fails.
        log('NICE 运行状态由独立面板 API 步骤检查')
        return 2 if failed else 0
    except Exception as e:
        log(f'❌ 登录或检查失败: {type(e).__name__}: {str(e)[:150]}')
        return 2
    finally:
        driver.quit()


if __name__ == '__main__':
    sys.exit(main())
