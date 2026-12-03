# PulsedMC 4-day start check

Isolated `pulsedmc` branch; workflow in `zxyxuqi1/main`. Check only `42c6521b` (`maike`) every four days, first scheduled date 2026-12-07 at 02:14 UTC, then every four days. Daily UTC triggers skip non-due dates; manual runs always check. GitHub scheduled events can be delayed or dropped; a long delay past UTC midnight may cause the gate to skip a due check. This is not a continuous-uptime guarantee.

Credentials are stored only as Actions secrets `PULSEDMC_EMAIL` and `PULSEDMC_PASSWORD`. Real browser submits the ordinary login form and relies on normal site reCAPTCHA; no CAPTCHA bypass. A challenge requiring human action causes a visible failure. If logged in, read the server's resources state, only send `start` if actually offline and not suspended, and recheck until `running`. `starting` is not reported as running. Never stop, restart or change files. Unknown state or failed verification is an error. No self-dispatch, no job chaining, maximum 15 minutes per invocation.

Tests: `python -m unittest -q test_pulsedmc.py` (mocked, not live power verification). See Actions logs for actual login and power results.

Investigation 2026-12-03: GitHub hosted browser did not complete login within the timeout; reCAPTCHA response was absent. A separate ordinary browser attempt in the workspace also remained on the login page, with a reCAPTCHA challenge frame. Direct HTTP login without a reCAPTCHA response returned HTTP 500, not an authenticated session. This does not mean the user sees a challenge in their own browser or that their password is wrong. Current automated login and server state remain unverified; a client API key or an interactive authenticated session may be required.
