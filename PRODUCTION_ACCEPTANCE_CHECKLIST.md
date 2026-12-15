## Live release status — 2026-12-15

**Release decision: HOLD.** Production services are healthy, but SYNPORA is not approved for autonomous dispatch, automated trading, or investment decisions. Production still runs the 2026-11-22 application deployment from main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`. PR #94 (`fix/btc-network-provenance-gating`) remains open, draft and unmerged; the branch is ahead of main with no behind commits. Treat the live PR head and compare view as authoritative rather than embedding a self-staling SHA or commit count in this checklist. No independent review submission exists. Do not merge or deploy until the review and release gates below are satisfied.

**Live Railway status:** all three production services were checked on 2026-12-15. The API and PostgreSQL are online; the fallback monitor's latest execution succeeded at 19:15:38 UTC. There are zero active warnings, criticals, recent failed deployments or pending changes. The monitor remains in `recommendation_only` mode. This is a point-in-time operational pass, not proof of forecast quality or long-term feed reliability.

**Database security and health:** PostgreSQL 18.7 is verified live (`serverVersionNum=180007`) after Railway vulnerability remediation on 2026-12-13. Current database stats show 3 connections (1 active, 2 idle), 99.99% cache hit rate, no blocked queries or deadlocks, and 0.6% connection use. Two idle sessions with `application_name=unknown` have been idle for about 2.4 days; their origin is unconfirmed and they were not terminated. No idle-in-transaction sessions were found. The database is approximately 26.1 MB; the market snapshot table has about 8,090 live rows and no dead rows.

**Database performance follow-up:** cumulative `pg_stat_statements` data since 2026-10-10 shows repeated base-schema DDL (about 26,000 executions per statement family) and approximately 933 MB of temporary-file writes. A market snapshot query variant averages about 1,656 rows per call and has a 1.37-second worst observed execution. These are cumulative observations, not proof of a current outage. The timestamp index is present and has 1,180 recorded scans. PR #94 contains a process-local per-database/per-schema migration guard intended to stop repeated DDL after a reviewed deployment; it has not been deployed, so its live effect is not yet measurable. Do not change Railway-managed `work_mem` or `random_page_cost`; manual changes are outside Railway support scope.

**Backup status:** one manual volume backup named `Pre-Security-Patch Backup` was created 2026-12-13 before the PostgreSQL security remediation. It is 136 MB and expires 2027-01-12. It is not a post-update backup. No recurring backup schedule is configured and PITR remains disabled. A production restore drill has not been demonstrated. Do not create paid backups, enable a paid schedule, or change plan/backup settings without explicit cost approval.

**Branch verification:** the latest branch head has successful runs for SYNPORA CI, CodeQL, isolated PostgreSQL recovery, browser smoke and the economic-validation workflow. The recovery test used a disposable CI database, not production. A green economic-validation workflow means the gate executed successfully; it does not mean the forecast gate passed. No live-production smoke test was performed by the PR workflow.

**Empirical forecast gate — BLOCKED (latest artifact 2026-12-15 19:33 UTC):** 7,084 usable external observations were recorded from 2026-10-10 16:24 UTC through 2026-12-15 19:28 UTC (median gap 12.04 minutes; p90 15.06 minutes). The global walk-forward has 1,975 next-snapshot pairs and 0.0% MAE skill versus persistence; the independent paired-bootstrap comparator reports -22.78% skill, with low-information single-strategy dominance (AI Compute selected in all 1,975 cases). Horizon detail: 1h has 15 genuine model pairs (38.73% observed skill) but 1,295 persistence fallbacks; 6h has 2 genuine pairs (25.15% skill) and 225 fallbacks; 24h has 0 genuine pairs and 58 fallbacks; 72h has 0 genuine pairs and 19 fallbacks. Each horizon requires at least 100 genuine non-overlapping out-of-sample pairs, at least 5% MAE skill and a positive 95% confidence lower bound. The current model/selector evidence is insufficient despite positive small-sample 1h/6h skill. Data-only lower-bound estimates suggest about 48 additional days for 100 24h pairs and 258 days for 100 72h pairs; these are not release predictions and do not address selector quality. Investment readiness remains `not_investment_validated`: realized GPU bookings/payouts, BTC pool settlements, metered electricity/export settlements, actual capex/financing, operating costs and battery meter evidence are missing. Do not weaken thresholds or manufacture observations.

**Safety posture:** keep `recommendation_only`; no autonomous dispatch, hardware writes, trades or wallet transactions. The legacy model registry remains fail-closed. Email configuration is not delivery proof; no controlled mailbox receipt has been confirmed. Site-specific profitability remains unvalidated until verified tariff and settlement evidence exist for each actual site.

## Next operational actions

1. Obtain an independent review of PR #94. Keep it draft and unmerged until review comments are resolved and the full checks rerun on the final head.
2. Continue collecting genuine, provenance-verified observations. Rerun the horizon validator without weakening thresholds.
3. Investigate the two unnamed idle database sessions without terminating them; correlate connection lifetime and application behavior with controlled observations.
4. After the schema-guard branch is independently reviewed and approved, deploy only through a controlled release, then compare DDL call rates and query performance against this baseline.
5. Establish a production backup/restore strategy only after the user approves any associated Railway plan or storage costs. Take and verify a post-update backup before a restore drill.
6. Complete one authorized end-to-end email delivery test to a controlled mailbox from a trusted operator environment; never put the admin token in chat, commits or logs.
7. Collect actual site tariffs, realized GPU/BTC revenue, energy/export settlements, capex and operating costs before enabling investment-facing claims.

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
