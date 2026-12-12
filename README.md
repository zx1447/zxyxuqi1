# MegaPanel 自动续期

megapanel.cloud 免费服续期脚本。干净分支：本分支只有本目录三件套
（`renew_megapanel.py`、`test_renew_megapanel.py`、`README.md`），
workflow 在 main 分支 `.github/workflows/renew_megapanel.yml`。

## 续期规则

- 免费服最长运行期 `max_runtime_days=7`，到期前需手动续期，每次最多续 7 天。
- 续期窗口由服务端决定：计费详情 `limits.max_days < 1` 表示窗口未开，
  脚本打 ⏳ 跳过（不算失败）；窗口开了（`max_days >= 1` 且 `can.renew`）
  自动 `POST renew` 续 `min(7, max_days)` 天，续后核实到期时间后移。
- workflow 每 6 小时跑一次（cron `29 */6 * * *` UTC，错峰），
  也可在 Actions 页手动 `workflow_dispatch`。
- 退出码：全部通过（含窗口未开跳过）为 0，否则 2。
  结尾汇总「📊 单服综合通过 x/y」。

## Secrets（仓库 Settings → Secrets and variables → Actions）

任一路线齐全即可，两条都配时 key 优先、session 兜底：

| Secret | 说明 |
|---|---|
| `MEGAPANEL_API_KEY` | 面板 API key（Bearer 鉴权，优先路线） |
| `MEGAPANEL_EMAIL` | 登录邮箱（session 兜底路线） |
| `MEGAPANEL_PASSWORD` | 登录密码（session 兜底路线） |

可选环境变量 `MEGAPANEL_BASE` 覆盖基址（默认 `https://megapanel.cloud`），
workflow 未注入时用默认值。

## 两条鉴权路线与未实证项

1. **API key**：`Authorization: Bearer $MEGAPANEL_API_KEY` 调 `/api/client/*`。
   ⚠️ 未实证：订阅扩展端点
   （`/api/client/extensions/megapanel-subscriptions/*`）是否接受 Bearer
   尚未实测；overview 返回 401/403 时脚本自动切 session 路线并在日志注明。
2. **邮箱密码 session**：GET `/auth/login` 取 XSRF/session cookie →
   解 bot-check PoW（`GET /extensions/megapanel-core/bot-check`，
   找 n 使 `sha256(salt+str(n)) == challenge`）→ POST `/auth/login`。
   ⚠️ 未实证：登录字段名 `user` 为 Pterodactyl 标准推断；若 422 且错误
   指向字段，脚本自动改 `username` 重试一次。无验证码（reCAPTCHA 未启用）；
   出现 2FA checkpoint 时脚本报错退出，请改用 API key 路线。

脚本绝不打印凭据、cookie 或 key；日志里服务器用名字 + identifier。

## 接口（2026-12-12 公开 bundle 实证）

- `GET /api/client/extensions/megapanel-subscriptions/overview`
  → `servers[]`（`server_uuid`、`server.identifier`、`expires_at`、
  `can_renew`、`billing`、`deleting`；deleting 的跳过）
- `GET /api/client/extensions/megapanel-subscriptions/servers/{identifier}`
  → `limits{max_days,renew_until,max_runtime_days,...}`、`can.renew`、
  `record.source`
- `POST .../servers/{identifier}/renew`
  body `{"days":N,"idempotency_key":"<uuid4>","age_confirmed":false}`，
  成功响应含 `record.expires_at`

## 本地测试

纯标准库，无需安装依赖；mock 请求层，不打真实网络：

```bash
python3 -m unittest -q test_renew_megapanel.py
```

覆盖：窗口未开跳过、续期成功核实到期后移、续期天数上限 7、
已接受未核实不算失败、deleting 跳过、key 401 切 session、
bot-check PoW 求解、登录字段重试、凭据缺失报错。
