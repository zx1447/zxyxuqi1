#!/usr/bin/env python3
"""MegaPanel 免费服自动续期：overview 遍历 + 计费详情判定 + renew 核实。

规则（2026-12-12 真实接口实测）：免费服 max_runtime_days=7，无冷却字段；
limits.max_days = 7 天上限减剩余时长的整数部分，剩余约 6.08 天时 max_days=0，
renew_until=null，can.renew=true 但 max_days=0 即窗口未开。响应有 data 包裹层
（data.servers / data.record / data.limits / data.can），解析兼容无包裹旧形状。
节奏：每过 4 天续一次——仅当剩余 <=3 天（满 7 天后已过 4 天）且 can.renew
且 max_days>=1 时才续 min(7,max_days) 天续满；剩余 >3 天或窗口未开跳过不算失败。
鉴权两条路线：API key（Bearer）优先，overview 返回 401/403 时自动切邮箱密码
session 路线（bot-check PoW + XSRF）。凭据只从 Actions Secrets 环境变量读，
绝不打印凭据、cookie 或 key。退出码：全部通过 0，否则 2。
"""
import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

# 每过 4 天续一次：满 7 天后剩余 <=3 天才续
RENEW_WHEN_REMAINING_SECONDS = 3 * 86400

BASE = os.environ.get("MEGAPANEL_BASE", "https://megapanel.cloud").rstrip("/")
API_KEY = os.environ.get("MEGAPANEL_API_KEY", "").strip().strip("'\"").strip()
EMAIL = os.environ.get("MEGAPANEL_EMAIL", "").strip()
PASSWORD = os.environ.get("MEGAPANEL_PASSWORD", "")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36 Edg/157.0.0.0")

EXT = "/api/client/extensions/megapanel-subscriptions"
OVERVIEW_PATH = EXT + "/overview"
BOT_CHECK_PATH = "/extensions/megapanel-core/bot-check"
LOGIN_PATH = "/auth/login"


class ConfigError(Exception):
    pass


class AuthError(Exception):
    pass


def log(msg):
    print(msg, flush=True)


def parse_dt(value):
    """ISO 字符串或 epoch 转 aware datetime；解析不了返回 None，不猜。"""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        stamp = float(value)
        if stamp > 1e11:
            stamp /= 1000
        try:
            return datetime.fromtimestamp(stamp, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def unwrap(data):
    """真实响应有 data 包裹层；兼容无包裹的旧形状。"""
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        return data["data"]
    return data if isinstance(data, dict) else {}


def errmsg(data):
    if isinstance(data, dict):
        errors = data.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                return str(first.get("detail") or first.get("code") or first)[:200]
            return str(first)[:200]
        if isinstance(errors, dict) and errors:
            return str(errors)[:200]
        return str(data.get("message") or data.get("error") or "")[:200]
    return ""


def solve_bot_check(payload):
    """找 n 使 sha256(salt+str(n)) == challenge，返回 X-MegaPanel-Bot-Check 头值。"""
    algorithm = payload.get("algorithm") or "SHA-256"
    challenge = str(payload.get("challenge") or "")
    salt = str(payload.get("salt") or "")
    try:
        maxnumber = int(payload.get("maxnumber") or 0)
    except (TypeError, ValueError):
        maxnumber = 0
    if not challenge or maxnumber < 0:
        raise AuthError("bot-check 响应缺少 challenge/maxnumber")
    for n in range(maxnumber + 1):
        if hashlib.sha256((salt + str(n)).encode()).hexdigest() == challenge:
            proof = {
                "algorithm": algorithm,
                "challenge": challenge,
                "number": n,
                "salt": salt,
                "signature": payload.get("signature"),
            }
            return base64.b64encode(
                json.dumps(proof, separators=(",", ":")).encode()).decode()
    raise AuthError("bot-check PoW 在 maxnumber 范围内无解")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def default_transport(method, url, headers, body):
    """返回 (status, headers_dict小写键, body_bytes)；set-cookie 保留为 list。"""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        resp = opener.open(req, timeout=30)
        status, msg, raw = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        status, msg, raw = e.code, e.headers, e.read()
    out = {}
    if msg is not None:
        for key, value in msg.items():
            out[key.lower()] = value
        cookies = msg.get_all("Set-Cookie") or []
        if cookies:
            out["set-cookie"] = cookies
    return status, out, raw


class MegaPanel:
    def __init__(self, base=BASE, api_key=API_KEY, email=EMAIL,
                 password=PASSWORD, transport=None, sleep=time.sleep):
        self.base = base.rstrip("/")
        self.api_key = (api_key or "").strip()
        self.email = (email or "").strip()
        self.password = password or ""
        self.transport = transport or default_transport
        self.sleep = sleep
        self.cookies = {}
        self.mode = None  # "key" 或 "session"

    # ---------- 底层请求 ----------
    def _store_cookies(self, headers):
        raw = headers.get("set-cookie") if isinstance(headers, dict) else None
        if not raw:
            return
        items = raw if isinstance(raw, list) else [raw]
        for item in items:
            pair = str(item).split(";", 1)[0].strip()
            if "=" in pair:
                name, value = pair.split("=", 1)
                self.cookies[name.strip()] = value.strip()

    def _xsrf(self):
        value = self.cookies.get("XSRF-TOKEN", "")
        return urllib.parse.unquote(value) if value else ""

    def request(self, method, path, body=None, extra_headers=None,
                retries=3):
        """网络错误重试 retries 次；HTTP 状态原样返回不盲目重试。"""
        url = self.base + path
        data = json.dumps(body).encode() if body is not None else None
        last = None
        for attempt in range(retries):
            headers = {"User-Agent": UA, "Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            if self.mode == "key" and self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            if self.cookies:
                headers["Cookie"] = "; ".join(
                    f"{k}={v}" for k, v in self.cookies.items())
            if self.mode == "session" and self._xsrf():
                headers["X-XSRF-TOKEN"] = self._xsrf()
            if extra_headers:
                headers.update(extra_headers)
            try:
                status, resp_headers, raw = self.transport(
                    method, url, headers, data)
            except Exception as e:  # noqa: BLE001 - 网络层异常统一重试
                last = e
                if attempt + 1 < retries:
                    log(f"  ⚠️ [网络重试 {attempt + 1}/{retries}] "
                        f"{method} {path}: {type(e).__name__}")
                    self.sleep(2 + attempt * 2)
                continue
            self._store_cookies(resp_headers)
            try:
                parsed = json.loads(raw.decode("utf-8", "replace")) if raw else {}
            except (ValueError, UnicodeDecodeError):
                parsed = {}
            return status, resp_headers, parsed
        raise last

    # ---------- 鉴权 ----------
    def _bot_check_header(self):
        status, _, data = self.request("GET", BOT_CHECK_PATH, retries=3)
        if status != 200 or not isinstance(data, dict):
            raise AuthError(f"bot-check 获取失败 HTTP {status}")
        return solve_bot_check(data)

    def login_session(self):
        if not self.email or not self.password:
            raise ConfigError(
                "缺少凭据：请配置 MEGAPANEL_API_KEY，或同时配置 "
                "MEGAPANEL_EMAIL + MEGAPANEL_PASSWORD")
        self.mode = "session"
        # 先拿 XSRF-TOKEN + session cookie
        self.request("GET", LOGIN_PATH, retries=3)
        for field in ("user", "username"):
            proof = self._bot_check_header()
            extra = {"X-MegaPanel-Bot-Check": proof}
            if self._xsrf():
                extra["X-XSRF-TOKEN"] = self._xsrf()
            status, headers, data = self.request(
                "POST", LOGIN_PATH,
                body={field: self.email, "password": self.password},
                extra_headers=extra, retries=3)
            blob = json.dumps(data).lower() if isinstance(data, dict) else ""
            if "checkpoint" in blob or "two-factor" in blob \
                    or "two_factor" in blob or "confirmation_token" in blob:
                raise AuthError("登录需要 2FA checkpoint，脚本无法自动完成，"
                                "请改用 MEGAPANEL_API_KEY 路线")
            if status in (200, 204):
                inner = data.get("data") if isinstance(data, dict) else None
                if isinstance(inner, dict) and inner.get("complete") is False:
                    raise AuthError("登录未完成（疑似 2FA checkpoint），"
                                    "请改用 MEGAPANEL_API_KEY 路线")
                log("✅ 邮箱密码 session 登录成功")
                return
            if status in (301, 302, 303, 307, 308):
                location = str(headers.get("location") or "")
                if LOGIN_PATH not in location:
                    log("✅ 邮箱密码 session 登录成功")
                    return
            # 422 且错误指向字段名时，换 username 再试一次
            if status == 422 and field == "user":
                text = (errmsg(data) + " " + blob).lower()
                if any(k in text for k in ("user", "username", "field")):
                    log("⚠️ 登录字段 user 被拒（422），改用 username 重试")
                    continue
            raise AuthError(f"登录失败 HTTP {status}: {errmsg(data)}")
        raise AuthError("登录失败：字段重试后仍被拒")

    def overview(self):
        """key 优先；401/403 且有邮箱密码时自动切 session。"""
        if self.api_key:
            self.mode = "key"
            status, _, data = self.request("GET", OVERVIEW_PATH, retries=3)
            if status == 200:
                log("✅ API key 鉴权成功")
                return data
            if status in (401, 403) and self.email and self.password:
                log(f"⚠️ API key 路线 overview 返回 HTTP {status}，"
                    "自动切邮箱密码 session 路线")
                self.cookies = {}
                self.login_session()
                status, _, data = self.request("GET", OVERVIEW_PATH, retries=3)
                if status == 200:
                    return data
                raise AuthError(f"session 路线 overview 失败 HTTP {status}: "
                                f"{errmsg(data)}")
            raise AuthError(f"API key 路线 overview 失败 HTTP {status}: "
                            f"{errmsg(data)}")
        self.login_session()
        status, _, data = self.request("GET", OVERVIEW_PATH, retries=3)
        if status != 200:
            raise AuthError(f"session 路线 overview 失败 HTTP {status}: "
                            f"{errmsg(data)}")
        return data

    # ---------- 单服处理 ----------
    def process_server(self, entry):
        """返回 True=通过（含窗口未开跳过），False=失败。"""
        server = entry.get("server") if isinstance(entry, dict) else None
        server = server if isinstance(server, dict) else {}
        identifier = (server.get("identifier") or entry.get("identifier")
                      or entry.get("server_uuid") or server.get("uuid") or "")
        name = (entry.get("server_name") or server.get("name")
                or entry.get("name") or identifier)
        label = f"{name} ({identifier})"
        if entry.get("deleting"):
            log(f"⏳ {label} 正在删除，跳过")
            return None
        if not identifier:
            log(f"❌ {label} 缺少 identifier，无法查计费详情")
            return False
        detail_path = f"{EXT}/servers/{urllib.parse.quote(str(identifier))}"
        status, _, detail = self.request("GET", detail_path, retries=3)
        if status != 200 or not isinstance(detail, dict):
            log(f"❌ {label} 计费详情失败 HTTP {status}: {errmsg(detail)}")
            return False
        detail = unwrap(detail)
        limits = detail.get("limits") if isinstance(detail.get("limits"), dict) else {}
        can = detail.get("can") if isinstance(detail.get("can"), dict) else {}
        record = detail.get("record") if isinstance(detail.get("record"), dict) else {}
        can_renew = can.get("renew", entry.get("can_renew"))
        max_days = limits.get("max_days")
        try:
            max_days = int(max_days) if max_days is not None else None
        except (TypeError, ValueError):
            max_days = None
        expires_raw = record.get("expires_at") or entry.get("expires_at")
        expires = parse_dt(expires_raw)
        expires_text = expires_raw or "未知"
        remaining = record.get("remaining_seconds",
                               entry.get("remaining_seconds"))
        try:
            remaining = float(remaining) if remaining is not None else None
        except (TypeError, ValueError):
            remaining = None
        if remaining is None and expires is not None:
            remaining = (expires - datetime.now(timezone.utc)).total_seconds()

        # 节奏：每过 4 天续一次，剩余 >3 天不续
        if remaining is not None and remaining > RENEW_WHEN_REMAINING_SECONDS:
            when = ""
            if expires is not None:
                renew_at = expires - timedelta(days=3)
                stamp = renew_at.astimezone(timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ")
                when = f"，预计 {stamp} 后续期"
            log(f"⏳ {label} 剩余 {remaining / 86400:.2f} 天 >3 天，"
                f"按每过 4 天续一次节奏跳过，当前到期 {expires_text}{when}")
            return True
        if max_days is None or max_days < 1:
            renew_until = limits.get("renew_until")
            extra = f"，renew_until={renew_until}" if renew_until else ""
            log(f"⏳ {label} 续期窗口未开（max_days={max_days}），"
                f"当前到期 {expires_text}{extra}，跳过")
            return True
        if can_renew is False:
            log(f"⚠️ {label} can.renew=false（max_days={max_days}），"
                f"当前到期 {expires_text}，跳过")
            return True

        days = min(7, max_days)
        body = {"days": days, "idempotency_key": str(uuid.uuid4()),
                "age_confirmed": False}
        # idempotency_key 保证网络失败可安全重试一次
        status, _, data = self.request(
            "POST", detail_path + "/renew", body=body, retries=2)
        if status not in (200, 201):
            log(f"❌ {label} 续期失败 HTTP {status}: {errmsg(data)}")
            return False
        data = unwrap(data)
        new_record = data.get("record") if isinstance(data, dict) else None
        new_raw = new_record.get("expires_at") if isinstance(new_record, dict) else None
        new_expires = parse_dt(new_raw)
        if expires is not None and new_expires is not None:
            if new_expires > expires:
                log(f"✅ {label} 续期 {days} 天成功，到期 {expires_text} → {new_raw}")
                return True
            log(f"❌ {label} 续期已接受但到期未后移：{expires_text} → {new_raw}")
            return False
        log(f"⚠️ {label} 续期 {days} 天已接受但未独立核实"
            f"（原到期 {expires_text}，新到期 {new_raw or '未返回'}）")
        return True

    def run(self):
        if not self.api_key and not (self.email and self.password):
            log("❌ 缺少凭据：请配置 MEGAPANEL_API_KEY，或同时配置 "
                "MEGAPANEL_EMAIL + MEGAPANEL_PASSWORD")
            return 2
        try:
            data = self.overview()
        except (ConfigError, AuthError) as e:
            log(f"❌ {e}")
            return 2
        except Exception as e:  # noqa: BLE001
            log(f"❌ overview 网络失败：{type(e).__name__}")
            return 2
        servers = []
        if isinstance(data, dict):
            inner = unwrap(data)
            raw = inner.get("servers")
            if isinstance(raw, list):
                servers = raw
            elif isinstance(data.get("data"), list):
                servers = data["data"]
        if not servers:
            log("⚠️ overview 未返回任何服务器，无法核实续期状态")
            log("📊 单服综合通过 0/0")
            return 2
        passed = total = 0
        for entry in servers:
            if not isinstance(entry, dict):
                continue
            try:
                result = self.process_server(entry)
            except Exception as e:  # noqa: BLE001
                log(f"❌ 单服处理异常：{type(e).__name__}")
                result = False
            if result is None:
                continue
            total += 1
            if result:
                passed += 1
        log(f"📊 单服综合通过 {passed}/{total}")
        return 0 if total and passed == total else 2


def main():
    client = MegaPanel()
    return client.run()


if __name__ == "__main__":
    sys.exit(main())
