# Hostrix maintenance

An adapted version of the user-supplied script, kept on a clean `hostrix` branch. The workflow is on `main`. GitHub Secrets: `HOSTRIX_USER`, `HOSTRIX_PASS`. No credentials, cookies, signed URLs, state or logs are committed.

Every six hours, discover all account servers; read the time and visible ad tiers. Claim at most once per tier per run and only if the conservative 120-hour cap will not be exceeded. The ad method deliberately follows the supplied script: extract the signed destination from the cuty.io URL and request it directly with its Referer header. This does **not** visit or display an advertisement; it must not be described as an ad being watched. Check server remaining time before and after each action; if it does not increase, mark the job failed, and do not retry a potentially non-idempotent claim.

The observed portal showed no plain +24h button; the script will not guess or invoke that POST. After attempted renewal, use the official panel's `/api/servers/{id}/stats` and, only if state is `offline`, the documented-by-frontend `power` action `start`; poll and report actual status. Running is only claimed when stats confirm it; `starting` is not reported as running. This is independent of renewal success. Unknown status fails closed.

`python hostrix_renew.py --dry-run` reads only, `--server ID` restricts to one server. Requires `requests` and `beautifulsoup4`. No daemon or local state gate: GitHub Actions runners are ephemeral; actual tier links/cooldowns are checked on each scheduled run. Concurrency prevents overlapping jobs. Job timeout 15 minutes.

## Verified run

On 2026-12-01 05:54 UTC, service `ac1eb5293807` went from 23.68h to 55.68h after the +32h direct claim, then to 79.68h after the +24h direct claim. Live `/stats` reported `running`. A later read-only check found no available ad links, consistent with cooldown, and still reported `running`. No ad page was visited. The automatic offline-start branch has not been tested against an actually stopped server. Telegram notifications from the supplied script are not configured or included.
