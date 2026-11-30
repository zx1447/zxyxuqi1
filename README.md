# FreeHaven 挂机

[freehaven.org](https://freehaven.org) 免费 Eaglercraft / Minecraft 服务器托管：看广告赚积分，积分换服务器运行时长。

本分支跑 `freehaven_afk.py`；`main` 分支的 `renew_freehaven.yml` 每 2 小时触发一次，job 开头再随机睡 0~76 分钟，两次领积分的间隔随机（至少 44 分钟，平均约 2 小时）。每轮只领 1 次（50 积分），跑满每日 12 次后碰到 daily_limit 直接绿灯退出。

## 运作方式（2026-11-30 实测验证）

1. `POST /api/auth/login`，body `{identifier, password}`（identifier 可为用户名或邮箱）→ cookie 会话。**登录新会话不绑出口 IP**；此前 307 是因为复用了旧 `fh_session`，不是账号限制
2. `POST /api/credits/earn/start`（无 body）→ `{sessionId, watchSeconds, elapsedMs, earnedToday, limit}`
3. 等 `watchSeconds`（当前 30s；服务端只记墙钟时间，不需要真实广告曝光证明）
4. `POST /api/credits/earn/claim`，body `{"sessionId": "<25位cuid>"}`（就是抓包里那个 41 字节 body）→ `{reward, credits, earnedToday, limit}`

| 项 | 值 |
|---|---|
| 每次奖励 | 50 积分 |
| 每日上限 | 12 次 = 600 积分/天（日重置约 22.7h） |
| 失败分支 | `remainingSec`（等待不足）、`daily_limit`（当日封顶）、409/410/404（会话失效重开） |

## 凭据

仓库 secrets：`FREEHAVEN_IDENTIFIER` / `FREEHAVEN_PASSWORD`。当前填的是验证用探针号 `zxprobe01`，换成自己的账号即可（Settings → Secrets and variables → Actions）。

## 情报备注（2026-11-29 抓包 → 11-30 逆向修正）

- 广告为页面内嵌（provider `custom`，AdSense client `pub-8215950195545905`）；`pp_main_*` / `dom3ic8…` 等 cookie 是广告侧跟踪残留，挂机链路完全不需要
- `/api/me` 只回 `username`/`role`；积分余额看 claim 响应或 earn 页 RSC 数据
