# FreeHaven 挂机（占位分支）

[freehaven.org](https://freehaven.org) 免费 Eaglercraft / Minecraft 服务器托管：看广告赚积分，积分换服务器运行时长。

本分支是干净孤儿分支，预留给 FreeHaven 的挂机自动化。当前仓库模式：`main` 放 workflow，站点分支放各自的脚本。

## 已摸到的情报（2026-11-29）

| 项 | 结论 |
|---|---|
| 技术栈 | Next.js（RSC）+ Cloudflare，API 路由 `/api/*` |
| 赚分入口 | `POST /api/credits/earn/claim`，JSON body（41 字节，具体字段待抓包确认） |
| 会话 | cookie `fh_session`，**疑似绑定出口 IP**——同一 cookie 从别的出口访问 `/dashboard/earn` 直接 307 → /login |
| 广告体系 | PropellerAds（earn 页带 `pp_main_*` / `pp_sub_*` / `dom3ic8…` 跟踪 cookie），不是 Adsterra |
| 防护 | 主站与静态资源无 CF 挑战（curl 可直接 200）；`/api/credits/earn/claim` 需真实浏览器上下文验证 |
| 站点页面 | `/dashboard/earn`（referer 见抓包） |

## 待办

- [ ] 抓 `/dashboard/earn` 页面 JS，确认 claim body 的字段与广告门控（是否要求真实广告曝光 token）
- [ ] 确认积分获取节奏（冷却时间 / 每日上限）与消耗方式（续期服务器时长）
- [ ] CI 可行性：登录态获取（需要账号密码 secret）、出口 IP 要求、风控强度
- [ ] 落地 `freehaven_keepalive.py` + `renew_freehaven.yml`（沿用 coalbyte / gemhost 的守门与退出码约定）
