## Live release status — 2026-12-11

**Status: production services are online, but SYNPORA is not production-ready for autonomous dispatch or investment use.** Production still runs main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; PR #94 remains an unmerged draft on `fix/btc-network-provenance-gating`, ahead of main with no commits behind at this review. The latest code-bearing branch commit `ecffff6daab95cad1002b0057d5b270fa68f19bc` passed SYNPORA CI, CodeQL, isolated PostgreSQL recovery and browser smoke on 2026-12-11. The separate economic-validation workflow is still running and is expected to remain blocked by the empirical forecast gate; a successful technical CI run is not economic validation. There are still no independent GitHub review submissions. The live-production smoke job was skipped by design. Do not describe the PR as deployed, reviewed or merged.

**Live service and collector:** the GitHub production monitor run `48712591090` completed successfully on 2026-12-11 04:21 UTC; both schedule-cadence and live-readiness/collector-freshness jobs passed. Railway fallback-monitor logs independently show repeated PASS entries through 2026-12-11 18:35:28 UTC, with `mode=recommendation_only`, `collector_quality=live`, `readiness=ready`, and latest recorded collector/market-data age approximately 510 seconds. API readiness, release and collector-status probes returned HTTP 200 in the latest observed checks. This is a point-in-time operational pass, not proof of long-term feed reliability or forecast validity.

**Database security — action pending:** the production PostgreSQL service still uses `ghcr.io/railwayapp-templates/postgres-ssl:18`; Railway's current remediation notice identifies PostgreSQL 18.6 as the current version and CVE-2026-116328 as HIGH, armed at 2026-12-09 07:58:29 UTC. The template's issue #166 was marked done after its maintainer confirmed the 18.7 image was published on 2026-12-07. Railway auto-update is configured for vulnerability updates, with the next configured window Saturday 2026-12-12 10:00–24:00 UTC and Sunday 00:00–18:00 UTC. The latest production Postgres deployment record is still the 2026-10-10 deployment of the floating `:18` image; the service config still reports currentVersion 18.6. Do not claim 18.7 is live until a post-update database version check confirms it. Do not force a production database restart or image change outside the planned maintenance window; preserve the volume and verify a restorable backup first.

**Database performance and hygiene:** installed Railway-managed `pg_stat_statements` 1.12 and created the concurrent, valid B-tree index `public.idx_market_snapshots_ts_desc` on `market_snapshots(ts)`. The live fallback monitor subsequently used the new index (4 recorded index scans); the audit no longer reports the missing-index/full-scan finding. Historical cumulative counters still show 32,585 sequential scans and approximately 892 MB of temp-file writes, so continue monitoring after the index and schema-cache changes are safely released. Remaining database warnings: two idle connections are approximately 19.4 days old; there are no idle-in-transaction or blocked queries and no deadlocks. Volume use is approximately 135.5 MB of 500 MB. Production has no backup schedule configured and PITR is disabled; isolated CI backup/restore success is not a substitute for production recovery evidence.

**Market-data eligibility:** the latest economic artifact (generated 2026-12-10 22:48 UTC) contains 6,558 usable external observations from 2026-10-10 through 2026-12-10, with a 12.04-minute median gap and 15.06-minute p90 gap. Of these, 3,715 are tagged as live `network_hashrate` and 2,843 as `mempool_daily_hashrate_history` backfill. Global market readiness is currently passing when live external sources are fresh, but this is distinct from site-specific learning eligibility. No historical snapshot with a verified site-specific electricity tariff has been established. Explicit constant-tariff backtests are allowed only when the assumption is stated; do not infer a tariff or silently treat one country's tariff as global. Legacy daily Mempool hashrate backfill and mixed live/daily observations remain excluded from high-frequency BTC structural selection.

**Empirical forecast gate — BLOCKED:** the latest completed scheduled economic validation is run `48666077079`, dated 2026-12-10 22:50 UTC. It failed intentionally at the mandatory forecast quality gate, not due to a Python syntax/import failure. The report records 14 genuine non-overlapping 1h pairs (39.405% observed MAE skill, no computable confidence interval), 1 genuine 6h pair (49.125% observed skill, no computable confidence interval), 0 at 24h and 0 at 72h. Each horizon requires at least 100 genuine out-of-sample pairs, at least 5% MAE skill over persistence, and a positive lower bound of the 95% block-bootstrap confidence interval; the 1h and 6h horizons also report BTC/GPU selector fallback to persistence. None of the four horizons is eligible. The 1h horizon had 1,212 horizon-matched origins but only 14 genuine model pairs; the selector fell back to persistence in 1,198 cases. The 6h horizon had 210 matched origins but only 1 genuine model pair; persistence fallback occurred in 209 cases. Thus 1h/6h are not blocked by raw observation count alone: selector eligibility is the dominant bottleneck. The 24h and 72h data-volume lower-bound estimates are approximately 6,281 and 31,380 additional observations respectively; these are data-volume estimates, not predictions of when the model will pass. The separate 1,975-decision walk-forward shrinkage report has -0.115% MAE skill versus persistence, and the independent paired bootstrap has -21.471% MAE skill. These are additional warnings against relying on the strategy selector even though some tiny horizon-specific subsets show positive point estimates. Never weaken the gate or manufacture repeated observations to make it pass. Keep the product recommendation-only.

**Model registry — fail closed:** the exact packaged backend source was extracted and inspected from `SYNPORA_1_0_1_DEPLOY_READY.zip` via a short-lived CI artifact. Its `app/model_registry.py` is a process-local dictionary with unvalidated registration and naive minimum-MAE selection; it has no durable storage, tenant isolation, independent-validation state or artifact freshness/integrity checks. The packaged `POST /api/v1/models/register` route is unauthenticated and calls an undefined helper; `GET /api/v1/models` also calls undefined helpers. Importing those legacy functions would remove NameErrors but expose an unsafe, non-persistent registry. PR #94 therefore keeps both endpoints at controlled HTTP 503 and adds regression tests. Do not enable either endpoint until a durable, tenant-safe, authorization-protected and independently validated registry contract is implemented.

**Email:** production readiness configuration is not proof of actual message delivery. A previous protected `POST /api/v1/system/email-connection-test` returned 403 on 2026-11-22, and no controlled mailbox receipt has been confirmed. Keep the endpoints admin-protected.

**Persistence and backup:** isolated PostgreSQL recovery tests passed on the PR branch, but this does not prove a restore from the live production database. The Railway database/backup tools are not enabled for this account, so the production backup schedule and a live backup/restore drill could not be verified. Do not claim those gates are complete.

Keep SYNPORA in recommendation-only mode until the empirical forecast gate and all applicable operational acceptance checks have evidence.

## Next operational action

1. Obtain an independent review for PR #94; no review submission exists yet. Keep the PR draft and do not merge until reviewed.
2. Continue collecting genuine, provenance-verified observations and rerun the daily horizon validator; do not weaken thresholds or manufacture history.
3. During the next configured Railway vulnerability-update window, verify PostgreSQL 18.7 is actually running, then run a controlled database health/schema check and confirm the production volume remains attached. Do not force a restart outside the maintenance window.
4. Enable/verify a production PostgreSQL backup schedule and complete a controlled restore test before relying on production data.
5. Complete one authorized end-to-end email delivery test to the preconfigured controlled mailbox using the protected admin endpoint from a trusted operator environment; never put the admin token in chat, commits or logs.
6. Supply a verified electricity tariff for each real farm/site before relying on site-specific profitability or learning.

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
