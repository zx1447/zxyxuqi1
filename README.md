# Hostrix maintenance

Adapted from the user-supplied script, kept on a clean `hostrix` branch; the scheduling workflow is on `main`. GitHub Secrets: `HOSTRIX_USER`, `HOSTRIX_PASS`. No credentials, cookies, signed URLs, state or logs are committed.

## Portal changes adapted on 2026-12-30

- The portal removed the `meta[name=csrf-token]` tag; fresh CSRF tokens now come from `GET /api/csrf`, with hidden-input extraction as a fallback. Power start mirrors the panel's own JS: refresh token once and retry on csrf errors.
- Ad-claim links are cuty.io short links, rotated on every page load (the old wrapped `?url=` form is still supported for compatibility).
- The bare claim endpoint refuses requests without the signed parameters issued by the shortener ladder, so the ladder is completed in Chromium via Playwright. If Cloudflare Turnstile rejects the automated browser, the run reports it explicitly instead of retrying blindly.

## Behaviour

Every six hours: discover all account servers; read the remaining time and visible claim tiers. Claim at most once per tier per run and only if the conservative 120-hour cap will not be exceeded. A claim counts as done only if the remaining time actually increases (checked before/after); failures are not retried (claims are not idempotent). After renewal, use the panel's `/api/servers/{id}/stats`; only if `offline`, POST the documented `power` `start` action with a fresh token, then poll for `running`. Unknown status fails closed. Running is only claimed when stats confirm it.

`python hostrix_renew.py --dry-run` reads only, `--server ID` restricts to one server, `--headed` runs the ladder browser with a display (useful on a desktop where Turnstile is more likely to pass). Requires `requests`, `beautifulsoup4`, `playwright` and a Chromium install (`python3 -m playwright install chromium`). Job timeout 15 minutes; concurrency prevents overlapping jobs.

## Known limitation

Cloudflare Turnstile on the shortener may reject automated/datacenter environments ("Verification failed"). In that case the run logs it clearly and still performs the status/power checks. Claiming from a real browser on a residential connection passes the gate; after any successful claim the scheduled runs resume renewal attempts and keep the server started and monitored.
