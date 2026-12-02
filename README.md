# Arkya free server renewal and status

This is an isolated `arkya` branch. The workflow on `main` runs every six hours and can also be dispatched manually. It needs the existing GitHub Secret `ARKYA_API_KEY` (write-capable). Optional existing `TG_BOT_TOKEN` and `TG_CHAT_ID` send a failure message. Job timeout is 15 minutes; no self-dispatch and no state commits.

For every listed free AGS game server, read the resource, the real free expiry, and the server-provided `freeRenewableAt`. If that time has arrived (or is null), attempt one free renewal. Re-read the resource and require a later `freeExpiresAt` before reporting a verified renewal; a 2xx HTTP response alone is not enough. A POST timeout is resolved by checking the server, never blindly replayed. A 429 is reported as not renewed and is tolerated only if expiry is more than 24 hours away. An unopened renewal window with less than 24 hours of expiry is a failure. Requests for paid services are refused.

Whether renewal succeeds or fails, read power state. If confirmed stopped/offline/exited, issue the official documented `POST /api/resources/:id/power` with `{"signal":"start"}` and poll for `running`. A transition or unknown state is not treated as running, and does not trigger a blind start. API power data may be cached; checkedAt is logged. Arkya's free game servers can automatically sleep after an hour without players: a six-hour check cannot keep one running continuously.

The four-day and six-hour timing guarantees are only schedules; GitHub Actions can be delayed or missed. It is not a guaranteed delivery system. The six-hour cadence gives more chances than the former three-day cron plus local three-day gate.

Local tests: `python -m unittest -v test_renew_arkya.py`. Existing `ARKYA_USER`, `ARKYA_PASS`, session cookies, proxy and `arkya_state.json` are not needed by this version.
