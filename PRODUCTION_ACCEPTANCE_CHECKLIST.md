# SYNPORA production acceptance checklist

## Current release status — 2026-12-28

**Decision: HOLD — not approved for full production release, investment use, automated trading or hardware dispatch.** Keep `recommendation_only`, `hardware_write=false` and `autonomous_control=false`.

### Branch and verification

- PR #94 remains draft, open and unmerged. Current reviewed branch head before this documentation refresh: `ca0e1f89658b1f71468f4a1dcff775286acf35e9`. No independent review submission or inline review thread exists.
- On that code head, all five workflows passed: SYNPORA CI, CodeQL, Browser Smoke, isolated PostgreSQL recovery and Economic Validation.
- The Economic Validation workflow completed successfully as a diagnostic/report job. Its empirical forecast release gate is still **BLOCKED**; a green workflow is not a model-quality pass.
- No PR code has been deployed. Railway production API remains on the 2026-11-22 main deployment, commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`.

### Production observations

- Railway reports all three production services online, no active warnings/criticals and no recent failed deployments.
- Fallback monitor logged 288 PASS results in the latest 24-hour query. The latest inspected checks at 19:45 UTC remained `recommendation_only`, readiness `ready`, collector quality `live`; collector and market snapshot ages were about 357 seconds.
- The latest 24-hour HTTP sample contained six 5xx responses, all from one external scanner at 2026-12-27 20:50 UTC: two intentional 503 responses from the fail-closed model registry, two 500 responses from legacy hardware catalogue routes, and two 502 responses from the legacy `/api/v1/market` route. The hardware errors included a missing `list_profiles` helper. These are production observations, not resolved in the live deployment.
- The PR branch now returns controlled 503 responses for the unsupported hardware catalogue routes and routes legacy `GET /api/v1/market` through the provenance-aware `/api/v1/market/live` handler. Regression tests cover route order and response behavior.
- Production logged repeated stale/unusable Frankfurter ECB observations on 2026-12-28 between 14:02 and 15:14 UTC; the collector subsequently returned to live quality and the fallback monitor passed. The pinned ECB endpoint returned an older daily observation beyond the 96-hour freshness limit. The branch now prefers a fresh ECB rate and falls back to Frankfurter's explicitly labelled blended EUR/USD endpoint only when the ECB observation is stale or unavailable. It never promotes a stale rate. Reference: https://frankfurter.dev/

### Latest empirical validation — 2026-12-28

Artifact from Economic Validation run `52372119475`, generated 2026-12-28 19:48:16 UTC; artifact ID `18083530105` (short-lived).

- 9,703 snapshots received; 1,309 rejected/duplicate; 8,394 usable external observations through 19:27:36 UTC. Median interval 12.04 minutes; p90 15.08 minutes.
- Joint production horizon pairs: 1h = 16, 6h = 2, 24h = 0, 72h = 0. All horizons remain ineligible because they have fewer than 100 genuine non-overlapping pairs, persistence/selector fallbacks remain, and the confidence requirement is not met.
- Independent diagnostics do not replace joint release approval: AI Compute 1h = 493 pairs, +37.63% skill, lower 95% CI +26.85%; BTC Mining 1h = 62 pairs, +3.10% skill, lower 95% CI -15.44%. AI Compute 6h = 128 pairs with -134.76% skill; 24h = 30 pairs with -57.89%; 72h = 7 pairs and is too small despite +40.01% observed skill.
- Data-only lower bounds estimate about 37.15 additional days for 100 non-overlapping 24h pairs and 246.92 days for 100 72h pairs at the current cadence. These estimates do not guarantee quality or release approval.
- Investment readiness remains `not_investment_validated`. Missing evidence includes actual GPU bookings and settled payouts, BTC pool settlements, metered all-in energy and export settlements, hardware invoices/financing, operating costs and battery outcomes.

### Mandatory release requirements

1. Obtain an independent review of PR #94. Resolve review comments and rerun all checks on the final head.
2. Keep the forecast gate unchanged. Each horizon must independently reach at least 100 genuine non-overlapping out-of-sample pairs, at least 5% MAE skill over persistence, a positive 95% confidence lower bound, no persistence fallback, and no negative/unavailable strategy result.
3. Complete production acceptance: verified email receipt and one-time verification; durable tenant-safe persistence; controlled restart/recovery; post-update backup and restore evidence; sustained collector reliability; and site-specific revenue, tariff, capex and operating-cost evidence.
4. Plan recurring backups/PITR and a production restore drill. Railway backup features may incur plan/storage costs; do not enable paid features or create paid backups without explicit cost approval.
5. Keep all recommendations advisory. Do not enable autonomous dispatch, hardware writes, trading or wallet transactions.

---


## Live release status — 2026-12-20

**Release decision: HOLD.** Production services are healthy, but SYNPORA is not approved for autonomous dispatch, automated trading, or investment decisions. Production still runs the 2026-11-22 application deployment from main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`. PR #94 (`fix/btc-network-provenance-gating`) remains open, draft and unmerged; the branch is ahead of main with no behind commits; see the live PR compare for the current count. No independent review submission exists. Do not merge or deploy until the review and release gates below are satisfied.

**Live Railway status:** all three production services were checked on 2026-12-20. The API and PostgreSQL are online; the fallback monitor last succeeded at 21:20:23 UTC in `recommendation_only` mode, with live collector data and readiness=ready. There are zero active warnings, criticals, recent failed deployments or pending changes. The monitor runs every five minutes; the application market collector is configured for a 12-minute interval, leaving a three-minute buffer against the 15-minute freshness gate. This is a point-in-time operational pass, not proof of forecast quality or long-term feed reliability.

**HTTP/security telemetry:** in the last 24 hours, the production API recorded 940 HTTP 200, 3 HTTP 401, 212 HTTP 404, 1 HTTP 405 and **zero HTTP 5xx** in the 24-hour sample; the seven-day 5xx count was also zero. Sampled 404s were automated probes for `.env`, Git metadata, WordPress and guessed API/config paths; these were rejected. Googlebot also requested a missing `/robots.txt`. No successful sensitive-file access is indicated by the sampled records.

**Database security and health:** PostgreSQL 18.7 is verified live (`serverVersionNum=180007`) after Railway vulnerability remediation on 2026-12-13. Current database stats show 3 connections (1 active, 2 idle), 99.99% cache hit rate, no blocked queries or deadlocks, and 0.6% connection use. Two idle sessions with `application_name=unknown` have been idle for about 7.4 days; their origin is unconfirmed and they were not terminated. No idle-in-transaction sessions were found. The database is approximately 26.1 MB; `market_snapshots` has 8,700 live rows and no dead rows.

**Database performance follow-up:** cumulative `pg_stat_statements` data since 2026-10-10 shows repeated base-schema DDL (about 28,000 executions per statement family) and approximately 933 MB of temporary-file writes. A large market-history query variant has 720 calls, averages about 1,747 rows per call and has a 1.37-second worst observed execution. The descending timestamp index is present, valid and has 2,710 recorded scans. These are cumulative observations, not proof of a current outage. PR #94 contains a process-local per-database/per-schema migration guard intended to stop repeated DDL after a reviewed deployment; it has not been deployed, so its live effect is not yet measurable. The exact source of the historical temp spill still needs a safe plan-level diagnosis. Do not change Railway-managed `work_mem` or `random_page_cost`; manual changes are outside Railway support scope.

**Backup status:** the only recorded volume backup is named `Pre-Security-Patch Backup`, created 2026-12-13 before the PostgreSQL security remediation. It is 136 MB and expires 2027-01-12. It is not a post-update backup. No recurring backup schedule is configured and PITR remains disabled. A production restore drill has not been demonstrated. Do not create paid backups, enable a paid schedule, or change plan/backup settings without explicit cost approval.

**Branch verification:** on head `e08cd6b25037d914bd8fd9948413e95fdda30b76`, all five workflows passed: SYNPORA CI, CodeQL, isolated PostgreSQL recovery, Browser Smoke and Economic Validation. The live-production smoke step was skipped; the recovery test used a disposable CI database, not production. The fresh Economic Validation artifact (run 50681238140) was generated at 2026-12-20 21:18:33 UTC and is retained for two days. A green economic-validation workflow means the gate executed successfully; it does not mean the forecast gate passed.

**Empirical forecast gate — BLOCKED (latest artifact generated 2026-12-20 21:18:33 UTC):** 8,700 market snapshots were received from 2026-10-10 16:24 UTC through 2026-12-20 21:16 UTC; 1,073 were rejected or duplicate, leaving 7,627 usable external observations. Median snapshot gap is 12.04 minutes (p90 15.06 minutes). The hashrate history contains 2,844 daily backfilled observations, which are time-aligned but are not fresh intraday measurements. The global next-snapshot walk-forward contains 1,975 pairs, 0.0% MAE skill versus persistence, and an independent paired-bootstrap comparator reports -22.66% skill; AI Compute was selected in all 1,975 cases, so strategy-selection evidence remains low-information.

Horizon-specific joint production results:
- 1h: 15 genuine joint model pairs and 1,394 persistence fallbacks; observed joint skill +38.73%, but the sample is too small for release. In the separate per-strategy diagnostic, AI Compute alone has 425 pairs, +37.83% skill and a positive 95% CI lower bound (+25.77%); BTC Mining has 60 pairs, +3.45% skill and a negative CI lower bound (-15.74%). This is a promising AI Compute-only research result, not approval of the combined strategy selector.
- 6h: 2 genuine joint pairs and 243 fallbacks; +25.15% joint skill on a tiny sample. AI Compute's independent diagnostic has 114 pairs but -132.74% skill (95% CI lower bound -398.17%); BTC Mining has only 5 pairs and -2.04% skill.
- 24h: 0 genuine joint pairs and 62 fallbacks. AI Compute has 26 independent pairs and -85.12% skill; BTC Mining has 1 pair and -0.52% skill.
- 72h: 0 genuine joint pairs and 21 fallbacks. AI Compute has 7 independent pairs and +40.01% skill, but the sample is far too small; BTC Mining has 0 pairs.

Each joint horizon requires at least 100 genuine non-overlapping out-of-sample pairs, at least 5% MAE skill and a positive 95% confidence lower bound, with no persistence fallback or negative/unavailable strategy result. Data-only lower-bound estimates suggest about 43.57 additional days to reach 100 24h pairs and 253.34 days for 100 72h pairs at the current cadence. These estimates do not guarantee that the selectors will become accurate; the 6h AI Compute result already shows that more data alone is not enough. Do not weaken thresholds or manufacture observations.

**Investment readiness:** remains `not_investment_validated`. Actual GPU bookings and settled payouts, BTC pool settlements, metered all-in electricity and export settlements, hardware invoices/financing, operating costs and battery meter evidence are missing. Zero-cost model defaults are not investment inputs.

**Safety posture:** keep `recommendation_only`; no autonomous dispatch, hardware writes, trades or wallet transactions. The legacy model registry remains fail-closed. Email configuration is not delivery proof; no controlled mailbox receipt has been confirmed. Site-specific profitability remains unvalidated until verified tariff and settlement evidence exist for each actual site.

## Next operational actions

1. Obtain an independent review of PR #94. Keep it draft and unmerged until review comments are resolved and the full checks rerun on the final head.
2. Keep the 1h AI Compute result as a separately labeled research diagnostic; do not extend it to BTC Mining, 6h, 24h or 72h, and do not claim investment validation.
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
