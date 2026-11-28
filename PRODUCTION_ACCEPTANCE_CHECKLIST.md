## Live release status — 2026-11-28

**Status: the live service is technically healthy; full forecast and business acceptance are not complete.** The current production deployment still runs main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2` (Railway deployment `7d5bc66c-fed6-4259-bca6-bdc79462501e`, created 2026-11-22). The BTC provenance fix is on PR #94, branch `fix/btc-network-provenance-gating`; the code/test commit is `7656b15fa360f1e59b0772e2939b87e0d02da00f`, and the current PR head is `c121cee65764a969c9814ed3f20252db8bc61397` after two documentation-only acceptance-checklist updates. The code changes through `7656b15` passed syntax/API, PostgreSQL integration, isolated recovery, browser/XSS, CodeQL, and the PR-mode economic-validation workflow. Important: that economic workflow completed successfully while its report still stated `Production horizon release gate: BLOCKED`; workflow success is not forecast approval. The documentation-only head is undergoing a fresh CI rerun. The PR's live-production smoke job was skipped by design, and independent review is still outstanding. Do not describe the PR as deployed or the skipped check as passed.

**Live production monitor:** the scheduled production monitor on 2026-11-28 passed. It confirmed release `1.3.3`, `mode=recommendation_only`, `hardware_write=false`, `autonomous_control=false`, PostgreSQL reachable/schema-ready, and fresh external hashprice, L40S and EUR/USD data. At that check, the collector was live with zero consecutive failures and its last successful collection was about two seconds old. The independent Railway fallback monitor also reported PASS at 2026-11-28 21:20 UTC, with live collector and market-data ages under two minutes. Public `/health`, homepage and `/ops` checks passed; probes for `.env` and `.git` paths returned 404. Railway recorded 1,735 HTTP requests in the last measured 24-hour window: 930 2xx, 805 4xx and 0 5xx. The 4xx traffic includes automated probes and must not be interpreted by itself as a compromise.

**Market-data eligibility:** global market readiness is distinct from site-specific learning eligibility. The live monitor scanned 100 recent snapshots for global readiness, while the data-health report showed zero verified site-tariff-eligible snapshots and 500 excluded/invalid snapshots. The response explicitly states that no historical snapshot has a verified site-specific electricity tariff. Global feeds are live; site-specific tariff learning and owner-specific profitability remain unvalidated. Explicit constant-tariff backtests are allowed only when the assumption is stated; do not infer a tariff or silently treat one country's tariff as global.

**Empirical forecast gate — BLOCKED:** the latest 2026-11-28 validation still does not satisfy the production forecast release gate. Genuine non-overlapping out-of-sample pairs were 14 at 1h, 2 at 6h, 0 at 24h and 0 at 72h, against a minimum of 100 at every horizon. The gate also requires at least 5% MAE skill over persistence and a positive lower bound of the 95% confidence interval; model fallbacks and negative/unavailable strategy skill remain blockers. The 72h data-volume projection estimates about 273 additional days at the current cadence as a lower bound, not a guarantee of passing. Do not create synthetic observations, duplicate daily values into intraday rows, weaken the thresholds, or label persistence fallbacks as validated forecasts.

**Email:** production readiness currently reports the provider configuration as ready, but that is not proof of actual message delivery. A previous protected `POST /api/v1/system/email-connection-test` returned 403 on 2026-11-22, and no `/api/v1/system/email-delivery-test` request was recorded in the last seven days. The endpoints must remain admin-protected. No controlled mailbox receipt has been confirmed.

**Persistence and backup:** the isolated PostgreSQL recovery workflow passed on the PR branch. This does not prove a restore from the live production database. The Railway database/backup tools are not enabled for this account, so the production backup schedule and a live backup/restore drill could not be verified. Do not claim those gates are complete.

Keep SYNPORA in recommendation-only mode until the empirical forecast gate and all applicable operational acceptance checks have evidence.

## Next operational action

1. Obtain the independent review for PR #94 and run a post-deploy live smoke check only after the reviewed code is safely released.
2. Continue collecting genuine, provenance-verified observations and rerun the daily horizon validator; do not weaken thresholds or manufacture history.
3. Complete one authorized end-to-end email delivery test to the preconfigured controlled mailbox using the protected admin endpoint from a trusted operator environment; never put the admin token in chat, commits or logs.
4. Enable/verify a production PostgreSQL backup schedule and complete a controlled restore test when the Railway database tools are available.
5. Supply a verified electricity tariff for each real farm/site before relying on site-specific profitability or learning.
 
## Safety invariants — must always pass

- [ ] Release endpoint reports `mode: recommendation_only`.
- [ ] `hardware_write=false` and `autonomous_control=false`.
- [ ] No production release is marked fully production-ready while any acceptance gate below is unverified.
- [ ] Secrets are stored only in Railway Variables. Never paste them into GitHub issues, commits, logs, or chat.

## Automated checks

- [ ] GitHub Actions syntax, import, API end-to-end, JWT/auth regression, dashboard, Docker build and release invariant checks pass.
- [ ] PostgreSQL integration tests pass, including persistence and repeatable/idempotent market migrations.
- [ ] CodeQL finishes successfully.
- [ ] Live production smoke test sees the expected commit on the public Railway URL.
- [ ] `/health`, `/api/v1/system/production-readiness`, `/api/v1/market/data-health` and `/ops` return their expected contracts.
- [ ] `/api/v1/system/collector-status` exposes attempt/success timestamps, quality, failure count and bounded retry timing; degraded data must not advance the last-success timestamp.
- [ ] The unauthenticated `POST /api/v1/system/email-connection-test` is rejected (403); this endpoint must remain protected.

## Live data quality and learning eligibility

- [ ] Production readiness reports PostgreSQL configured, reachable and schema-ready.
- [ ] Global market readiness requires explicit external provenance, valid finite values, and source-appropriate freshness for hashprice (15 minutes), GPU rental prices (15 minutes), and EUR/USD (96 hours).
- [ ] Austrian/aWATTar electricity pricing is not a global production requirement; energy cost must be supplied for the actual mining/compute site or tariff.
- [ ] Global market readiness reports a dedicated latest-ready snapshot age no greater than 900 seconds; this is distinct from learning eligibility.
- [ ] Learning/backtesting remains blocked unless the energy-cost observation used to settle a decision is verified, time-aligned, and appropriate to that site's tariff. Legacy Austrian observations must not be silently treated as international/site-specific training labels.
- [ ] Reference/fallback values remain clearly distinguished and are excluded from learning/backtesting.
- [ ] Review the collector status for repeated failures and confirm snapshots continue to arrive over time. A single fresh snapshot is not evidence of durable feed reliability.
- [ ] If GPU rental prices need to be live rather than reference estimates, configure a provider API key or an HTTPS custom feed with an exact host allowlist; do not weaken freshness limits to make readiness pass.

## Email — configuration is not delivery proof

- [ ] Production readiness reports `email_delivery_configured=true`, HTTPS public URL, and the required email-verification policy.
- [ ] Run the protected `POST /api/v1/system/email-connection-test` diagnostic from a trusted operator environment; do not expose the admin token in browser history, logs or chat.
- [ ] Understand the provider-specific behavior: Resend sends one harmless test message to the configured test recipient; SMTP performs a secure TLS/authentication handshake.
- [ ] Separately confirm actual receipt in the controlled mailbox, the valid HTTPS verification link, successful one-time verification, expiration behavior, and that tokens are not logged or cached.
- [ ] If the message is missing, check provider delivery events, spam/quarantine and sender-domain SPF/DKIM/DMARC. A configured API key or successful SMTP handshake is not proof of inbox placement.

## Persistence and user workflow

- [ ] Register a dedicated test account and verify duplicate registration is rejected safely.
- [ ] Verify login, email verification, password reset and one-time token consumption.
- [ ] Create/read a farm and asset; verify another account cannot access them.
- [ ] Verify account, farm, asset and market snapshot data persists across a controlled service restart.
- [ ] Verify password reset invalidates prior access tokens and throttling survives restarts via PostgreSQL-backed state.

## Performance and operational monitoring

- [ ] Review Railway service status, deployment logs, HTTP 5xx rate and latency percentiles after deployment.
- [ ] Confirm no repeated crash/restart loop and no unexplained rise in 5xx errors.
- [ ] Review collector last-attempt/last-success timestamps and consecutive failures.
- [ ] Review a sufficiently long operating window; a single smoke test or one-hour zero-error window is only a point-in-time signal.
- [ ] Check database backup/restore procedure and run a restore test before relying on production data.

## Decision engine and model validity

- [ ] Keep recommendations in paper/observation mode until enough verified, settled external observations exist.
- [ ] Run backtests only when eligible sample count is sufficient; record prediction error, regret and strategy-selection accuracy.
- [ ] Treat `insufficient_data` as a lack of evidence, not as a successful model validation.
- [ ] Review the assumptions, fees, downtime, power costs, and market/provider limitations before using financial estimates operationally.

## Release decision

The automated technical readiness status may be `ready` while business acceptance remains incomplete. Mark the product fully production-ready only after all applicable items above have evidence recorded, including actual mailbox receipt, production persistence/backup evidence, and an adequate period of live-data/collector observation.

The empirical forecast release gate is independent and mandatory: all required horizons (1h, 6h, 24h and 72h) must each have at least 100 genuine non-overlapping out-of-sample pairs, at least 5% MAE skill over persistence, a positive lower bound of the 95% confidence interval, and no persistence fallback or negative/unavailable strategy result. Do not count synthetic/backfilled repeated values as independent intraday observations. Keep the release status at `production_candidate` and dispatch in recommendation-only mode until these conditions are evidenced.
