#!/usr/bin/env python3
"""renew_megapanel 模拟测试：mock 请求层，不打真实网络。"""
import base64
import hashlib
import json
import unittest
import urllib.parse

import renew_megapanel as rm

BASE = "https://megapanel.example"
OVERVIEW = rm.OVERVIEW_PATH
DETAIL = rm.EXT + "/servers/abc123"
RENEW = DETAIL + "/renew"


def entry(expires="2026-12-18T07:19:57Z", remaining=525485, **kw):
    # 真实 overview 单服形状（2026-12-12 实测，脱敏）
    e = {
        "server_name": "mike",
        "source": "free",
        "expires_at": expires,
        "remaining_seconds": remaining,
        "deleting": False,
        "server": {"identifier": "abc123", "name": "mike"},
        "can_renew": True,
    }
    e.update(kw)
    return e


def overview_payload(servers):
    return {"data": {"servers": servers, "expiring_seconds": 259200}}


def detail_payload(max_days=0, remaining=525480, can_renew=True,
                   expires="2026-12-18T07:19:57Z", renew_until=None):
    # 真实计费详情形状（data 包裹）
    return {"data": {
        "server": {"identifier": "abc123", "name": "mike"},
        "record": {"source": "free", "expires_at": expires,
                   "remaining_seconds": remaining},
        "price": {"daily_total": 0},
        "limits": {"max_days": max_days, "max_runtime_days": 7,
                   "renew_until": renew_until,
                   "auto_renew_min_days": 1, "auto_renew_max_days": 10},
        "can": {"renew": can_renew},
    }}


class FakeTransport:
    """按 (method, path) 路由；handler 返回 (status, headers, dict|bytes)。"""

    def __init__(self):
        self.routes = {}
        self.calls = []

    def add(self, method, path, *responses):
        self.routes.setdefault((method, path), []).extend(responses)

    def __call__(self, method, url, headers, body):
        path = urllib.parse.urlparse(url).path
        parsed_body = json.loads(body.decode()) if body else None
        self.calls.append({
            "method": method, "path": path,
            "headers": dict(headers), "body": parsed_body,
        })
        queue = self.routes.get((method, path))
        if not queue:
            raise AssertionError(f"未 mock 的请求 {method} {path}")
        resp = queue.pop(0) if len(queue) > 1 else queue[0]
        if callable(resp):
            resp = resp(parsed_body, headers)
        status, resp_headers, payload = resp
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        return status, resp_headers, raw

    def paths(self):
        return [(c["method"], c["path"]) for c in self.calls]


def bot_payload(salt="testsalt", number=42, maxnumber=1000):
    return {
        "algorithm": "SHA-256",
        "challenge": hashlib.sha256((salt + str(number)).encode()).hexdigest(),
        "maxnumber": maxnumber,
        "salt": salt,
        "signature": "testsig",
    }


def add_login_ok(t, login_responses=None):
    t.add("GET", rm.LOGIN_PATH, (200, {
        "set-cookie": ["XSRF-TOKEN=tok%3D%3D; Path=/",
                       "megapanel_session=sess1; Path=/"],
    }, b"<html>login</html>"))
    t.add("GET", rm.BOT_CHECK_PATH, (200, {}, bot_payload()))
    if login_responses is None:
        login_responses = [(200, {}, {"data": {"complete": True}})]
    t.add("POST", rm.LOGIN_PATH, *login_responses)


def make(t, **kw):
    kw.setdefault("base", BASE)
    kw.setdefault("transport", t)
    kw.setdefault("sleep", lambda s: None)
    return rm.MegaPanel(**kw)


class TestBotCheck(unittest.TestCase):
    def test_pow_solve(self):
        header = rm.solve_bot_check(bot_payload(number=123))
        proof = json.loads(base64.b64decode(header).decode())
        self.assertEqual(proof["number"], 123)
        self.assertEqual(proof["salt"], "testsalt")
        self.assertEqual(proof["signature"], "testsig")
        digest = hashlib.sha256(
            (proof["salt"] + str(proof["number"])).encode()).hexdigest()
        self.assertEqual(digest, proof["challenge"])

    def test_pow_no_solution(self):
        payload = bot_payload(number=9999, maxnumber=10)
        with self.assertRaises(rm.AuthError):
            rm.solve_bot_check(payload)


class TestRenewFlow(unittest.TestCase):
    def test_max_days_below_one_skips(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload([entry()])))
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=0, can_renew=False, renew_until="2026-12-18T07:19:57Z")))
        client = make(t, api_key="test-key")
        self.assertEqual(client.run(), 0)
        self.assertNotIn(("POST", RENEW), t.paths())

    def test_renew_success_expiry_moves(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload([entry()])))
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=5, remaining=2*86400)))
        t.add("POST", RENEW, (200, {}, {"data": {"record": {"expires_at": "2026-12-23T07:19:57Z"}}}))
        client = make(t, api_key="test-key")
        self.assertEqual(client.run(), 0)
        renew_call = [c for c in t.calls if c["path"] == RENEW][0]
        self.assertEqual(renew_call["body"]["days"], 5)
        self.assertFalse(renew_call["body"]["age_confirmed"])
        self.assertTrue(renew_call["body"]["idempotency_key"])
        self.assertEqual(renew_call["headers"]["Authorization"],
                         "Bearer test-key")

    def test_renew_days_capped_at_seven(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload([entry()])))
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=30, remaining=86400)))
        t.add("POST", RENEW, (200, {}, {"data": {"record": {"expires_at": "2026-12-25T07:19:57Z"}}}))
        self.assertEqual(make(t, api_key="k").run(), 0)
        renew_call = [c for c in t.calls if c["path"] == RENEW][0]
        self.assertEqual(renew_call["body"]["days"], 7)

    def test_renew_accepted_but_unverified_not_failure(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload([entry()])))
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=3, remaining=2*86400)))
        t.add("POST", RENEW, (200, {}, {"data": {"record": {}}}))
        self.assertEqual(make(t, api_key="k").run(), 0)

    def test_deleting_server_skipped(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload([entry(deleting=True), entry()])))
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=0, can_renew=False)))
        self.assertEqual(make(t, api_key="k").run(), 0)
        detail_calls = [c for c in t.calls if c["path"] == DETAIL]
        self.assertEqual(len(detail_calls), 1)


class TestRealShapeAndRhythm(unittest.TestCase):
    def test_remaining_six_days_skips_no_renew(self):
        # 真实实测：剩余约 6.08 天，max_days=0，can.renew=true
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload([entry()])))
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=0)))
        self.assertEqual(make(t, api_key="k").run(), 0)
        self.assertNotIn(("POST", RENEW), t.paths())

    def test_remaining_2_9_days_renews_4(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload(
            [entry(remaining=int(2.9 * 86400))])))
        t.add("GET", DETAIL, (200, {}, detail_payload(
            max_days=4, remaining=int(2.9 * 86400))))
        t.add("POST", RENEW, (200, {}, {"data": {"record": {
            "expires_at": "2026-12-22T07:19:57Z"}}}))
        self.assertEqual(make(t, api_key="k").run(), 0)
        renew_call = [c for c in t.calls if c["path"] == RENEW][0]
        self.assertEqual(renew_call["body"]["days"], 4)

    def test_remaining_5_5_days_max_days_1_renews_1(self):
        # 4 天检查一次：查到可续就补满，不设剩余<=3天门槛
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload(
            [entry(remaining=int(5.5 * 86400))])))
        t.add("GET", DETAIL, (200, {}, detail_payload(
            max_days=1, remaining=int(5.5 * 86400))))
        t.add("POST", RENEW, (200, {}, {"data": {"record": {
            "expires_at": "2026-12-19T07:19:57Z"}}}))
        self.assertEqual(make(t, api_key="k").run(), 0)
        renew_call = [c for c in t.calls if c["path"] == RENEW][0]
        self.assertEqual(renew_call["body"]["days"], 1)

    def test_max_days_zero_with_low_remaining_skips(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, overview_payload(
            [entry(remaining=2 * 86400)])))
        t.add("GET", DETAIL, (200, {}, detail_payload(
            max_days=0, remaining=2 * 86400)))
        self.assertEqual(make(t, api_key="k").run(), 0)
        self.assertNotIn(("POST", RENEW), t.paths())

    def test_unwrapped_old_shape_still_parses(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (200, {}, {"servers": [entry()]}))
        t.add("GET", DETAIL, (200, {}, {
            "limits": {"max_days": 0}, "can": {"renew": True},
            "record": {"expires_at": "2026-12-18T07:19:57Z",
                       "remaining_seconds": 525480},
        }))
        self.assertEqual(make(t, api_key="k").run(), 0)
        self.assertNotIn(("POST", RENEW), t.paths())


class TestAuth(unittest.TestCase):
    def test_key_401_falls_back_to_session(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW,
              (401, {}, {"message": "Unauthenticated."}),
              (200, {}, overview_payload([entry()])))
        add_login_ok(t)
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=0, can_renew=False)))
        client = make(t, api_key="bad-key", email="a@example.com",
                      password="pw")
        self.assertEqual(client.run(), 0)
        self.assertEqual(client.mode, "session")
        login_call = [c for c in t.calls
                      if (c["method"], c["path"]) == ("POST", rm.LOGIN_PATH)][0]
        self.assertEqual(login_call["body"]["user"], "a@example.com")
        self.assertIn("X-MegaPanel-Bot-Check", login_call["headers"])
        self.assertEqual(login_call["headers"]["X-XSRF-TOKEN"], "tok==")
        # session 路线后续请求带 cookie + XSRF，不带 Bearer
        detail_call = [c for c in t.calls if c["path"] == DETAIL][0]
        self.assertIn("megapanel_session=sess1",
                      detail_call["headers"]["Cookie"])
        self.assertNotIn("Authorization", detail_call["headers"])

    def test_login_field_retry_username(self):
        t = FakeTransport()
        add_login_ok(t, login_responses=[
            (422, {}, {"errors": {"user": ["The user field is required."]}}),
            (200, {}, {"data": {"complete": True}}),
        ])
        t.add("GET", OVERVIEW, (200, {}, overview_payload([entry()])))
        t.add("GET", DETAIL, (200, {}, detail_payload(max_days=0, can_renew=False)))
        client = make(t, email="a@example.com", password="pw")
        self.assertEqual(client.run(), 0)
        login_calls = [c for c in t.calls
                       if (c["method"], c["path"]) == ("POST", rm.LOGIN_PATH)]
        self.assertEqual(len(login_calls), 2)
        self.assertIn("user", login_calls[0]["body"])
        self.assertIn("username", login_calls[1]["body"])

    def test_missing_credentials(self):
        t = FakeTransport()
        client = make(t)
        self.assertEqual(client.run(), 2)
        self.assertEqual(t.calls, [])

    def test_key_401_without_session_credentials_fails(self):
        t = FakeTransport()
        t.add("GET", OVERVIEW, (403, {}, {"message": "Forbidden"}))
        client = make(t, api_key="bad-key")
        self.assertEqual(client.run(), 2)


if __name__ == "__main__":
    unittest.main()
