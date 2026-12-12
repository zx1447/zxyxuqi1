# MegaPanel 自动续期

megapanel.cloud 免费服续期脚本。干净分支：本分支只有本目录三件套
（`renew_megapanel.py`、`test_renew_megapanel.py`、`README.md`），
workflow 在 main 分支 `.github/workflows/renew_megapanel.yml`。

## 续期规则

- 免费服最长运行期 `max_runtime_days=7`，到期前需手动续期，每次最多续 7 天。
- **无冷却**：真实接口没有 cooldown 字段（2026-12-12 已登录 session 只读实测）。
  `limits.max_days` = 7 天上限减剩余时长的整数部分：剩余约 6.08 天时
  `max_days=0`、`renew_until=null`，此时 `can.renew=true` 但窗口未开。
- **节奏：每过 4 天续一次**。脚本仅当剩余 `remaining_seconds <= 3 天`
  （满 7 天后已过 4 天）且 `can.renew` 且 `max_days >= 1` 时才
  `POST renew` 续 `min(7, max_days)` 天续满，续后核实到期时间后移；
  剩余 >3 天打 ⏳ 跳过并注明预计续期时间（到期往前 3 天），
  `max_days < 1` 同样跳过，均不算失败。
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

## 接口（2026-12-12 真实响应实测）

响应有 `data` 包裹层，脚本解析同时兼容无包裹旧形状（防御）：

- `GET /api/client/extensions/megapanel-subscriptions/overview`
  → `data.servers[]`（`server_name`、`source`、`expires_at`、
  `remaining_seconds`、`deleting`、`server{identifier,name}`、`can_renew`；
  deleting 的跳过），另有 `data.expiring_seconds`
- `GET /api/client/extensions/megapanel-subscriptions/servers/{identifier}`
  → `data.record{source,expires_at,remaining_seconds}`、
  `data.price{daily_total}`、
  `data.limits{max_days,max_runtime_days,renew_until,auto_renew_min_days,auto_renew_max_days}`、
  `data.can{renew,...}`
- `POST .../servers/{identifier}/renew`
  body `{"days":N,"idempotency_key":"<uuid4>","age_confirmed":false}`，
  成功响应含 `data.record.expires_at`

## 本地测试

纯标准库，无需安装依赖；mock 请求层，不打真实网络：

```bash
python3 -m unittest -q test_renew_megapanel.py
```

覆盖：真实 data 包裹 JSON 形状解析、剩余约 6 天按 4 天节奏跳过、
剩余 2.9 天续 4 天、max_days=0 跳过、无包裹旧形状兼容、
续期成功核实到期后移、续期天数上限 7、已接受未核实不算失败、
deleting 跳过、key 401 切 session、bot-check PoW 求解、
登录字段重试、凭据缺失报错。
