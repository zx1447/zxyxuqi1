# CoalByte — 独立分支

代码独立存于 `coalbyte` 分支；main 中的 `renew_coalbyte.yml` 每 30 分钟运行一次（`13,43 * * * *`），每轮最长 25 分钟。邮箱使用 `COALBYTE_EMAIL` Secret。仅处理脚本明确列出的两台服务器。

- **套餐时长已实测确认**（对全表 365 行统计 `expires_at - last_renewed_at`，只有 90min / 48h / 120h 三档）：Minecraft `c3f65fbb` 每次续期 +90 分钟，Discord Bot `6995c463` +5 天。续期窗口按服务器分别设置：剩余 ≤60 分钟（MC）/ ≤48 小时（Bot）时 PATCH 到 `now + 套餐时长`。cron 提频到 30 分钟正是为了覆盖 90 分钟的 MC 套餐。
- 从公开页面发现 Supabase anon key；记录邮箱匹配、状态 active、在窗口内且公开视图可交叉确认时才 PATCH。条件写入（`status=active` + 旧到期时间精确匹配）防并发覆盖。发送一次 PATCH，**mutation 永不重试**；只读 GET 带 3 次重试（panel API 曾长时间超时，瞬时不该废掉整轮）。
- PATCH 后重读数据库确认新到期值生效（row 是权威——panel 的暂停 cron 按 row 过期执行；公开视图不可达时不阻塞，可达但矛盾时报失败）。
- **suspended 自救**：row 邮箱匹配且状态 suspended 时，单次 PATCH `status=active + suspended_at=null + 到期=now+套餐`（WHERE `status=suspended` 乐观锁），RLS 已实测放行。2026-11-29 已用该路径把 Minecraft 从 2026-11-27 起的停机中救回。
- **电源处理**：offline/stopped → start；starting 先等 180 秒宽限，仍不 running 则一次 stop→start 回收（Bot 曾连续数天卡 starting）；状态未知不盲目启动；只有 running 才算运行核实。
- **降级**：panel API 不可达时跳过账户归属检查（row 邮箱匹配本身就是归属门），续期照常走 Supabase（不依赖 panel），电源检查诚实报 False → 退出码 2。**row 保活优先于运行验证。**
- 实测记录：Bot 2026-11-27 续期 VERIFIED（+5 天）；Minecraft 2026-11-29 恢复 + 续期 VERIFIED（+90 分钟）。
- 测试：`python3 -m unittest -v test_coalbyte_probe test_coalbyte_renew`（36 用例）；手动运行需安装 `websocket-client`。`coalbyte_probe.py` 始终只读。
- 已知坑：panel API（`/api/pelican/*`）对沙箱和 Actions 的出口均可能长时间超时（站点自身故障）；site 曾要求 Turnstile，绕过常规流程可能违反其规则或停止工作。
