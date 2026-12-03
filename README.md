# PulsedMC 4-day server check

Isolated `pulsedmc` branch; workflow in `zxyxuqi1/main`. Checks only `42c6521b` (`maike`) every four days, first scheduled date 2026-12-07 at 02:14 UTC, then every four days. The workflow is triggered daily but skips non-due dates; manual runs always check. GitHub scheduled events can be delayed or dropped; a long delay past UTC midnight may cause the gate to skip a due check. This is not a continuous-uptime guarantee.

Uses `PULSEDMC_API_KEY` Actions Secret, no browser login or cookie. Reads the official client API resource state, sends `start` only if offline and not suspended, then rechecks until `running`. `starting` is not reported as running. Never stops, restarts or modifies server files. Unknown state, suspension or failed verification produces an error; ambiguous power request is not blindly replayed. Max 15 minutes, no self-dispatch or job chaining.

2026-12-03: API read offline, power start returned 204, then independent resource polling confirmed `running`. HTTP 204 alone would not prove running. Unit tests (`python -m unittest -q test_pulsedmc.py`) are simulated; refer to Actions for each live result.
