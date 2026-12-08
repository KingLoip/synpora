## Live release status — 2026-12-08

**Status: production services are online, but SYNPORA is not production-ready for autonomous dispatch or investment use.** Production still runs main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2` (Railway deployment `7d5bc66c-fed6-4259-bca6-bdc79462501e`, created 2026-11-22). PR #94 remains branch-only on `fix/btc-network-provenance-gating`; latest recorded head at this update is `f55b1ddfdb8ac1c1ae1731209d254d4705253918`. The previous branch commit `8f2f733` passed CI, CodeQL, PostgreSQL recovery and economic workflow execution, but the latest model-route hardening and its regression tests are undergoing a fresh CI run. The live-production smoke job was skipped by design. Do not describe the PR as deployed, reviewed or merged.

**Live service and collector:** Railway reports all three production services online, with no active Railway warning/critical notifications or recent failed deployments. The fallback monitor last completed successfully at 2026-12-08 20:00:51 UTC and logged PASS at 20:00:54 UTC. Earlier monitor logs show intermittent collector-quality failures; API logs show the `stratumv2.com/api/hashprice` fallback returning HTTP 404 and the collector retrying when market quality is not live. The latest branch adds sanitized diagnostics for the primary Startmining market-summary failure so its actual HTTP/error class is no longer silently discarded. This diagnostic change is not deployed; continue treating intermittent provider degradation as an operational issue, not as evidence of stable feed reliability.

**Market-data eligibility:** the 2026-12-08 validation used 6,339 usable external observations (median gap 12.04 minutes; p90 15.05 minutes). Global feed readiness remains distinct from site-specific learning eligibility. No historical snapshot with a verified site-specific electricity tariff has been established. Global feeds are live when available; site-specific tariff learning and owner-specific profitability remain unvalidated. Explicit constant-tariff backtests are allowed only when the assumption is stated; do not infer a tariff or silently treat one country's tariff as global.

**Empirical forecast gate — BLOCKED:** the latest 2026-12-08 report records 14 genuine non-overlapping pairs at 1h (39.40% observed MAE skill, but no computable confidence interval), 1 pair at 6h (49.12% observed skill, but no computable confidence interval), 0 at 24h and 0 at 72h. Each horizon requires at least 100 genuine out-of-sample pairs, at least 5% MAE skill over persistence, and a positive lower bound of the 95% block-bootstrap confidence interval. Therefore none of the four horizons is eligible. The 24h data-volume lower-bound estimate is 6,500 additional observations (~54 days); 72h is 31,599 additional observations (~264 days). These are data-volume estimates, not predictions of when the model will pass. The independent 1,975-decision bootstrap reports -21.54% MAE skill vs persistence; production parametric Monte Carlo reports approximately -1.04%. Zero regret is explicitly `low_information_single_strategy_dominance`, not validated regret evidence. The 2026-12-08 scheduled economic-validation workflow failed because this mandatory forecast gate remains blocked; this is an expected release-gate failure, not a syntax/CI failure.

**Model registry — fail closed:** the exact packaged backend source was extracted and inspected from `SYNPORA_1_0_1_DEPLOY_READY.zip` via a short-lived CI artifact. Its `app/model_registry.py` is a process-local dictionary with unvalidated registration and naive minimum-MAE selection; it has no durable storage, tenant isolation, independent-validation state or artifact freshness/integrity checks. The packaged `POST /api/v1/models/register` route is unauthenticated and calls an undefined helper; `GET /api/v1/models` also calls undefined helpers. Importing those legacy functions would remove NameErrors but expose an unsafe, non-persistent registry. PR #94 therefore keeps both endpoints at controlled HTTP 503 and adds regression tests. Do not enable either endpoint until a durable, tenant-safe, authorization-protected and independently validated registry contract is implemented. The temporary source-export CI step was removed after inspection.

**Email:** production readiness configuration is not proof of actual message delivery. A previous protected `POST /api/v1/system/email-connection-test` returned 403 on 2026-11-22, and no controlled mailbox receipt has been confirmed. Keep the endpoints admin-protected.

**Persistence and backup:** isolated PostgreSQL recovery tests have passed on earlier PR commits. This does not prove a restore from the live production database. The Railway database/backup tools are not enabled for this account, so the production backup schedule and a live backup/restore drill could not be verified. Do not claim those gates are complete.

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
- [ ] Both `GET /api/v1/models` and `POST /api/v1/models/register` return controlled 503 responses until the durable, tenant-safe, validated model registry is implemented.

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
