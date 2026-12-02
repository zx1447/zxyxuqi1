# bkt / BlackHost

独立 `bkt` 分支，workflow 位于 main；每 6 小时检查，job 不超过 15 分钟，无自派发。凭据使用现有 GitHub Secrets `BH_COOKIE`, `BH_PAT`, `BH_SERVER_ID`，不提交凭据或 Cookie。默认直连，不再内置或使用旧代理订阅。

续期使用现有浏览器模式，按站点 `canRenew` 判断，不在未到窗口时强行续；续期后重新读取 `activeUntil`，只有实际延后才算核实成功。续期失败、认证失败或无法读取时仍尽可能用 PAT 检查服务器；仅确认停机时发送一次 start，重新查询到 `running` 才算运行。HTTP 204 和 429 都不能替代状态复核。不可用/未知状态报错，不猜测。

本次调查发现 GitHub runner 的直连 HTTP 和普通 Chrome 均遇到 Cloudflare security verification，因此真实的 bkt 续期和运行状态目前不能核实；不要把自动化运行失败当作续期成功。上次已验证的续期是 2026-12-01 02:26 UTC，原脚本显示续期后到期 10:26 UTC；随后启动请求超时，未确认运行。

`python -m unittest -q test_bkt.py` 为模拟测试，并非真实续期或真实启动。GitHub 定时任务可能延迟，8 小时有效期与 6 小时任务间隔无法保证连续运行。当前脚本不再提交临时状态文件。
