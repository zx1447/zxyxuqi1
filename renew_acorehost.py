#!/usr/bin/env python3
"""AcoreHost 独立续期检查：站点窗口、到期复查与启动状态核验。

每台只计一次；不能续也检查并尝试启动。按用户要求 starting 算非停止，但不假称 running。
按网站实际窗口尝试续期，续期后尽可能核对到期时间；无法核对时明确报未验证。
"""
import json
import os
import sys
import time
import urllib.request
import urllib.error

BASE = os.environ.get("ACORE_BASE", "https://dash.acorehosting.com").rstrip("/")
# Credentials are read from Actions Secrets only.
KEY = os.environ.get("ACORE_API_KEY", "").strip().strip("\'\"").strip()

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36 Edg/157.0.0.0")

EXT = "/api/client/extensions/dev.sqidgeon.serverplans"


class AuthError(Exception):
    pass


def log(msg):
    print(msg, flush=True)


def req(path, method="GET", body=None, retries=3):
    url = f"{BASE}{path}"
    data = json.dumps(body).encode() if body is not None else None
    last = None
    for i in range(retries):
        r = urllib.request.Request(url, data=data, method=method, headers={
            "User-Agent": UA,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Bearer {KEY}",
        })
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                raw = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                return e.code, (json.loads(raw) if raw else {})
            except Exception:  # noqa: BLE001
                return e.code, {"raw": raw[:300]}
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"  [网络重试 {i + 1}/{retries}] {type(e).__name__}: {e}")
            time.sleep(2 + i * 2)
    raise last


def errmsg(d):
    if isinstance(d, dict):
        e = d.get("errors")
        if isinstance(e, list) and e:
            return str(e[0])
        return str(d.get("message") or d.get("error") or d)
    return str(d)


# 单服只计一次；按用户要求 running / starting 均算非停止，仍如实记录状态。
POWER_WAIT = 90


def get_state(uuid):
    try:
        code, d = req(f'/api/client/servers/{uuid}/resources', retries=1)
        r = d.get('resources') or {} if isinstance(d, dict) else {}
        # Distinguish the panel's explicit suspension response from a network error.
        # Suspended resources return 409 and provide no runtime state; storage/start
        # can still be attempted once without asserting the server is offline.
        if code == 409 and 'server is suspended' in errmsg(d).lower():
            return 'suspended', 0, 0
        if code != 200 or not isinstance(r, dict):
            return '?', 0, 0
        return str(r.get('state') or '?').lower(), r.get('uptime') or 0, round((r.get('memory_bytes') or 0) / 1048576)
    except Exception:
        return '?', 0, 0


def get_details(uuid):
    try:
        code, data = req(f'/api/client/servers/{uuid}', retries=1)
        if code == 200 and isinstance(data, dict):
            return data.get('server') or {}
    except Exception:
        pass
    return {}


def expiry_from(server):
    """只接受明确的计划到期字段；不猜 created/updated/节点运行时间。"""
    from datetime import datetime, timezone
    if not isinstance(server, dict):
        return None
    candidates = []
    for key in ('expires_at', 'expiry_at', 'expiration_date', 'expiresAt', 'plan_expires_at', 'plan_expiry'):
        if server.get(key) is not None:
            candidates.append(server[key])
    for key in ('plan', 'server_plan', 'serverplans', 'renewal'):
        nested = server.get(key)
        if isinstance(nested, dict):
            for field in ('expires_at', 'expiry_at', 'expiration_date', 'expiresAt'):
                if nested.get(field) is not None:
                    candidates.append(nested[field])
    for value in candidates:
        try:
            if isinstance(value, (int,float)) and not isinstance(value,bool):
                stamp = float(value)
                if stamp > 1e11: stamp /= 1000
                if 946684800 < stamp < 4102444800: return stamp
            if isinstance(value,str):
                parsed = datetime.fromisoformat(value.replace('Z','+00:00'))
                if parsed.tzinfo is not None: return parsed.astimezone(timezone.utc).timestamp()
        except (ValueError, OverflowError):
            pass
    return None


def status_summary(state, uptime, memory):
    log(f'  📊 实际资源状态: {state} | uptime={uptime/3600000:.1f}h | 内存={memory}MB')


def wait_running(uuid, seconds=POWER_WAIT):
    final = '?'
    for i in range(max(1, seconds // 10)):
        time.sleep(10)
        final, uptime, mem = get_state(uuid)
        log(f'  运行复查 {(i+1)*10}s: {final}')
        if final == 'running': return True
        if final == 'starting':
            log('  ✅ starting：符合用户的非停止条件，尚未确认 running')
            return True
    return False


def ensure_running(uuid, listed_suspended):
    state, uptime, mem = get_state(uuid)
    status_summary(state, uptime, mem)
    if state == 'running':
        if listed_suspended:
            log('  ❌ 资源状态 running 但面板仍显示挂起，需要人工核实')
            return False
        log('  ✅ 已确认 running')
        return True
    if state == 'starting':
        if listed_suspended:
            log('  ❌ 状态 starting 但面板仍挂起，无法确认正常')
            return False
        log('  ✅ starting：符合用户的非停止条件，尚未确认 running；不重复启动')
        return True
    if state in ('stopping', 'restarting', 'installing', 'restoring'):
        log(f'  ⏳ {state} 为过渡状态，等待复查，不重复发送启动')
        if wait_running(uuid): return True
        log('  ❌ 过渡状态未确认非停止')
        return False
    if state == '?':
        log('  ❌ 状态未知，不盲目发送启动命令')
        return False
    if state == 'suspended' and not listed_suspended:
        log('  ❌ 资源接口显示挂起但清单状态不一致；不盲目启动')
        return False
    if state == 'suspended':
        log('  ⚠️ 面板确认挂起，按要求尝试一次 storage/start；不等于确认到期')
    # 面板已实抓的启动接口；不能续期也尝试启动。
    try:
        code, body = req(f'{EXT}/storage/start', method='POST', body={'server':uuid}, retries=1)
        log(f'  storage/start HTTP {code}')
        if code == 422 and 'storage transfer' in errmsg(body).lower():
            # 2026-12-18 实证：restore 解挂后站点侧存储转移可历时 7h+，
            # 期间面板明确要求等待（"Wait for the storage transfer to
            # finish before starting"）。这是站点流程进行中，不是检查失败；
            # 与挂起+restore 的 pending 同理，按 pending 计，下个周期复查。
            log('  ⏳ 站点侧存储转移仍在进行，站点要求等待后再启动；按 pending 计（下个周期复查）')
            return 'pending'
        if code in (200, 204) or 'storage transfer' in errmsg(body).lower():
            if wait_running(uuid): return True
            log('  ❌ 启动或存储传输后未确认非停止')
            return False
    except Exception as e:
        # 未知是否送达，避免重复触发。
        log(f'  ❌ storage/start 请求结果未知: {type(e).__name__}')
        return wait_running(uuid)
    try:
        code, _ = req(f'/api/client/servers/{uuid}/power', method='POST', body={'signal':'start'}, retries=1)
        log(f'  power/start HTTP {code}，以状态复查为准')
    except Exception as e:
        log(f'  ⚠️ power/start 异常: {type(e).__name__}')
    if wait_running(uuid):
        log('  ✅ 已确认服务器非停止（以复查日志中状态为准）')
        return True
    log('  ❌ 不能确认服务器非停止')
    return False


def renew_server(uuid, old_expiry):
    """按网站许可尝试一次；没有独立到期数据时不虚报验证成功。"""
    if old_expiry is None:
        log('  ⚠️ 到期时间不可读：按网站续期窗口尝试一次')
    try:
        code, data = req(f'{EXT}/renew', method='POST', body={'server':uuid}, retries=1)
    except Exception as e:
        log(f'  ❌ 续期请求异常: {type(e).__name__}；不盲目重复')
        return False, 'error'
    msg = errmsg(data)
    if code == 422 and 'renewal is available when less than 8 hours remain' in msg.lower():
        log('  ⏳ 面板报告未到续期窗口，跳过')
        return True, 'not_due'
    if code == 422 and 'suspension' in msg.lower():
        log('  ⏳ 站点要求先解除挂起（Unsuspend）再续期')
        return False, 'blocked_suspended'
    if code != 200 or not isinstance(data,dict) or data.get('renewed') is not True:
        log(f'  ❌ 续期未确认: HTTP {code}, {msg[:150]}')
        return False, 'error'
    log('  ⏳ 接口报告 renewed=true，复查实际计划到期')
    time.sleep(3)
    new_expiry = expiry_from(get_details(uuid))
    if old_expiry is None or new_expiry is None:
        log('  ✅ 网站已确认续期成功（renewed=true）；站点不暴露到期字段，无法独立复核天数，按成功计')
        return True, 'renewed_unverified'
    if new_expiry <= old_expiry:
        log('  ❌ 到期时间未延后，续期未核实')
        return False, 'unverified'
    log(f'  ✅ 已核实到期时间后移: {old_expiry:.0f} → {new_expiry:.0f}')
    return True, 'renewed'


def inspect_server(server):
    uuid = server.get('uuid')
    if not isinstance(uuid,str) or not uuid:
        log('❌ 服务器 ID 缺失')
        return False, ('—',server.get('name','?'),'❌','缺 ID'), False
    name=server.get('name','?');suspended=server.get('is_suspended') is True
    log(f'-- [{uuid[:8]}] {name} | suspended={suspended} --')
    old_expiry = expiry_from(get_details(uuid)) or expiry_from(server)
    try:
        renew_ok, renew_state = renew_server(uuid, old_expiry)
    except Exception as exc:
        log(f'  ❌ 续期检查异常: {type(exc).__name__}；仍继续检查启动')
        renew_ok, renew_state = False, 'error'
    pending = False
    if suspended:
        # 站点明确提示"等待挂起结束后点 Unsuspend 续期"；2026-12-02 实测 restore 可解除挂起。
        log('  ⚠️ 服务器挂起：按站点提示调用 restore（Unsuspend）…')
        try:
            code, body = req(f'{EXT}/restore', method='POST', body={'server':uuid}, retries=1)
            log(f'  restore HTTP {code} {errmsg(body)[:130]}')
            pending = code in (200, 204)
        except Exception as e:
            log(f'  restore 异常: {type(e).__name__}；不重复发送')
            pending = False
        if pending:
            time.sleep(20)
    latest = get_details(uuid)
    if isinstance(latest.get('is_suspended'), bool):
        suspended = latest['is_suspended']
    try:
        state_res = ensure_running(uuid, suspended)
    except Exception as e:
        log(f'  ❌ 运行状态检查异常: {type(e).__name__}')
        state_res = False
    transfer_pending = state_res == 'pending'
    state_ok = state_res is True
    ok = renew_ok and state_ok
    # 挂起+restore 或 存储转移进行中 = 站点侧流程未完（站点明确要求等待），
    # 本回合不判失败，如实标记 pending
    row_ok = ok or pending or transfer_pending
    return row_ok, (uuid[:8], name, '✅' if row_ok else '❌', f'续期={renew_state}, 非停止={state_ok}, restore={pending}, transfer={transfer_pending}'), pending or transfer_pending


def pass_once():
    try:
        code, data = req('/api/client/servers', retries=1)
    except Exception as e:
        log(f'❌ 无法读取服务器清单: {type(e).__name__}')
        return 0,0,[]
    if code != 200 or not isinstance(data,dict):
        log(f'❌ 服务器清单 HTTP {code}')
        return 0,0,[]
    servers=(data.get('servers') or {}).get('data') or []
    if not isinstance(servers,list) or not servers:
        log('❌ 未发现服务器')
        return 0,0,[]
    results=[]
    for server in servers:
        try:
            results.append(inspect_server(server))
        except Exception as e:
            log(f'❌ 单服检查异常: {type(e).__name__}')
            results.append((False,('—','—','❌','单服检查异常'), False))
    return sum(bool(ok) for ok,_,_ in results),len(servers),[row for _,row,_ in results]


def main():
    if not KEY:
        log('❌ 缺少 ACORE_API_KEY')
        return 3
    ok,total,rows=pass_once()
    log(f'单服综合通过 {ok}/{total}')
    return 0 if total>0 and ok==total else 2


if __name__=='__main__':
    sys.exit(main())
