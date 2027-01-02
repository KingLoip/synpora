## Latest verification — 2027-01-01 19:49 UTC

**Decision: HOLD — no production release approval.** PR #94 remains open, draft and unmerged. Exact verified head: `f6e866217c2c6b08c490e4436445ff235dcc1208`. Production API remains on main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; no merge or deployment was performed.

### GitHub checks on exact head
All five workflows completed successfully:
- Economic Validation `53189831870` — success; artifact `18422300496`.
- Isolated PostgreSQL Recovery `53189831761` — success.
- SYNPORA CI `53189831792` — success.
- Browser Smoke `53189831783` — success.
- CodeQL `53189831784` — success.
These are workflow execution results, not release-gate approval. Independent review remains outstanding.

### Economic Validation — report generated 2027-01-01 19:44:23 UTC
- 10,000 observations received; 1,224 rejected/duplicate; 8,776 usable external observations. Median interval 12.03 minutes; p90 15.07 minutes. Last market observation: 19:31:10 UTC.
- Across all four illustrative international tariff scenarios, joint production-corrected non-overlapping OOS results are identical:
  - 1h: 19 genuine model pairs; MAE skill +72.9815%; 1,596 persistence fallback pairs.
  - 6h: 5 genuine model pairs; MAE skill −3,777.0852%; 277 persistence fallback pairs.
  - 24h: 1 genuine model pair; MAE skill −11,194.1087%; 71 persistence fallback pairs.
  - 72h: 0 genuine model pairs; skill unavailable; 24 persistence fallback pairs.
- Every horizon remains ineligible. Joint confidence intervals remain unavailable because there are too few genuine pairs. The 1h percentage is not reliable release evidence at n=19.
- BTC 1h selector diagnostics remain weak: 66 accepted, 338 persistence-best, 245 holdout-instability rejections, and 937 below-5%-skill rejections. Structural BTC price/network mean holdout skill is −0.1657%; the network-hold candidate is −0.5853%; EWMA 0.5 is +1.1782%, below the 5% threshold.
- AI Compute 1h independent diagnostic remains +43.0937% skill over 510 pairs with lower 95% bound +30.6879%, but it does not validate the joint selector. AI Compute 6h remains −154.243% over 148 pairs.
- Investment readiness remains `not_investment_validated`; real GPU/BTC settlements, metered energy/export, capex/financing, and operating-cost evidence are missing.

### Release decision and safety
Keep `recommendation_only`, `hardware_write=false`, and `autonomous_control=false`. No merge/deployment, hardware write, trade or wallet action. Mandatory gates remain independent review, adequate horizon-specific OOS evidence, sustained provenance-verified hash-rate collection, verified email and tenant-safe persistence/recovery, recurring backup/PITR plus production restore, and actual settlement/cost evidence. No paid backup/PITR feature is enabled without explicit cost approval.

---

## Latest verification — 2027-01-01 19:36 UTC

**Decision: HOLD — no production release approval.** PR #94 remains open, draft and unmerged. Latest verified head: `b2416387f66abcdda93af10166252b963dd4700d`. Production API remains on main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; no merge or deployment was performed.

### GitHub checks on exact head
All five workflows completed successfully on `b2416387f66abcdda93af10166252b963dd4700d`:
- Browser Smoke `53188428038` — success.
- Isolated PostgreSQL Recovery `53188428014` — success.
- SYNPORA CI `53188428006` — success.
- CodeQL `53188427977` — success.
- Economic Validation `53188427994` — success; artifact `18421715097`.
These are technical workflow successes, not economic forecast approval. Independent review remains outstanding.

### Economic Validation — report generated 2027-01-01 19:32:38 UTC
- 10,000 observations received; 1,224 rejected/duplicate; 8,776 usable external observations. Median interval 12.03 minutes; p90 15.07 minutes.
- Moderate international reference, joint production-corrected non-overlapping OOS:
  - 1h: 19 genuine pairs; MAE skill +72.9815%; 1,596 persistence fallback pairs.
  - 6h: 5 genuine pairs; MAE skill −3,777.0852%; 277 fallback pairs.
  - 24h: 1 genuine pair; MAE skill −11,194.1087%; 71 fallback pairs.
  - 72h: 0 genuine pairs; skill unavailable; 24 fallback pairs.
- All four horizons remain ineligible. No joint-horizon 95% confidence intervals could be computed (0 bootstrap replicates); 1h's large positive percentage is not release evidence with 19 pairs.
- Investment readiness remains `not_investment_validated`. Missing evidence: actual GPU bookings/occupancy/settled payouts, BTC pool settlements/fees, metered all-in energy/export invoices, hardware invoices/installation/financing, operating/maintenance/facility costs/taxes/insurance, and battery meter/degradation data.

### Decision and safeguards
Keep `recommendation_only`, `hardware_write=false`, and `autonomous_control=false`. Do not merge or deploy. Mandatory gates remain independent review, adequate horizon-specific OOS evidence, sustained provenance-verified hash-rate collection, verified email and tenant-safe persistence/recovery, recurring backup/PITR plus production restore, and actual settlement/cost evidence. No paid backup/PITR feature is enabled without explicit cost approval.

---

# SYNPORA production acceptance checklist

## Latest verification — 2027-01-01 19:32 UTC

**Decision: HOLD — no production release approval.** PR #94 is open, draft, mergeable and unmerged. Current head `1f0a4d0a79b4f8242e71120390688ebc326cb758`; production API remains on main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`. No merge or deployment was performed.

### GitHub checks
All five workflows completed successfully on the current PR head:
- SYNPORA CI `53187864664` — success.
- CodeQL `53187864707` — success.
- Isolated PostgreSQL Recovery `53187864650` — success.
- Browser Smoke `53187864657` — success.
- Economic Validation `53187864682` — success; report artifact `18421067807`.
Independent review remains absent: zero submitted reviews and zero inline review threads.

### Latest Economic Validation — 19:28 UTC
- 10,000 observations received; 1,225 rejected/duplicate; 8,775 usable external observations. Median interval 12.03 minutes; p90 15.07 minutes.
- Mempool daily history: 365 points; 2,797 backfilled observations. Timestamp alignment uses the latest completed daily bucket at or before each observation, maximum age 36h, no look-ahead.
- Moderate international reference, joint production-corrected non-overlapping OOS:
  - 1h: 19 genuine pairs; MAE skill +72.9815%; 1,596 persistence fallback pairs.
  - 6h: 5 genuine pairs; MAE skill −3,777.0852%; 276 fallback pairs.
  - 24h: 1 genuine pair; MAE skill −11,194.1087%; 71 fallback pairs.
  - 72h: 0 genuine pairs; skill unavailable; 24 fallback pairs.
- All four horizons remain ineligible. No joint-horizon bootstrap confidence intervals were available because the sample sizes were too small.
- 1h BTC selector: 66 accepted candidates from 1,586 origins; 338 persistence-best; 245 holdout-block-instability; 937 below-5%-skill rejections. Best-candidate holdout skill: structural BTC price/network −0.1657%; BTC price/network hold −0.5853%; EWMA 0.5 +1.1782%. None reaches the 5% holdout threshold consistently.
- 1h GPU selector: 510 accepted; median-24 holdout skill +29.7311%. Despite this internal selector result, joint OOS has only 19 pairs; independent 6h AI Compute OOS has 148 pairs but −154.243% skill. Do not treat in-selector holdout as outer OOS success.
- Independent paired bootstrap: 1,974 pairs; MAE skill −22.1179%; AI Compute selected in all pairs; status `low_information_single_strategy_dominance`, not validated strategy selection.
- Investment readiness remains `not_investment_validated`: no actual GPU bookings/settled payouts, BTC pool settlements, metered site energy/export, hardware capex/financing, operating-cost or battery meter/degradation evidence.

### Runtime — Railway production
Live environment status at 19:32 UTC:
- API `synpora`: online, deployment `7d5bc66c-fed6-4259-bca6-bdc79462501e`.
- PostgreSQL: online.
- Fallback monitor: latest cron succeeded at 19:30:33 UTC.
- 0 recent failures, 0 warnings, 0 criticals, 0 pending work.
- Production API remains on main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; PR changes are not deployed.
- Recurring backups/PITR and production-data restore remain unverified. Historical hardware `list_profiles` and legacy market-route fixes are still branch-only.

### Next technical focus
The BTC candidate family is now provenance-gated and correctly fails closed, but the latest empirical selector evidence shows that its predictive signal is weak: the BTC structural candidate and the best EWMA candidate both fail the untouched holdout acceptance threshold. The next model work must focus on new, independently justified features or a simpler BTC hashprice baseline, with walk-forward testing and no threshold relaxation. The GPU 6h outer OOS negative result also requires investigation rather than promotion of its positive internal holdout metric.

### Mandatory release gates
1. Independent review of PR #94; resolve findings and rerun checks on the final head.
2. Every required horizon independently: at least 100 genuine non-overlapping OOS pairs, at least 5% MAE skill over persistence, positive lower 95% confidence bound, no persistence fallback, and no negative/unavailable strategy result.
3. Sustained provenance-verified hash-rate collection.
4. Verified email/one-time verification, tenant-safe persistence, restart/recovery, recurring backups/PITR and production-data restore.
5. Actual GPU/BTC settlements, metered site energy/export, tariff, capex/financing and operating-cost evidence.
6. Explicit cost approval before paid Railway backup/PITR.

Do not merge/deploy or enable autonomous dispatch, trading, wallet transactions or hardware writes while any gate remains open.

---


## Latest verification — 2027-01-01 19:25 UTC

**Decision: HOLD — no production release approval.** PR #94 remains open, draft, mergeable and unmerged. Branch head verified as `67e8b0a5d6c9a2296b2adc84ec0956da7a1106ef`, 94 commits ahead of main and 0 behind. Production remains on main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; no merge or deployment was performed.

### GitHub checks on the exact branch head
- SYNPORA CI: success — run `53187025569`.
- CodeQL: success — run `53187025797`.
- Isolated PostgreSQL Recovery: success — run `53187025599`.
- Browser Smoke: success — run `53187025640`.
- Economic Validation report generation: success — run `53187025557`, artifact `18419044882`.
- Independent review remains absent: zero submitted reviews and zero inline review threads. Passing workflows do not replace independent review.

### Economic Validation — latest report
Generated 2027-01-01 19:23 UTC from 8,775 usable external observations (10,000 received; 1,225 rejected/duplicate). Median collection interval 12.03 minutes; p90 15.07 minutes. Source timestamp gate applied; zero stale BTC/GPU source observation pairs.

Moderate international reference scenario, joint production-corrected non-overlapping OOS:
- 1h: 19 genuine pairs; MAE skill +72.9815%; 1,596 persistence fallback pairs; no bootstrap CI (0 replicates).
- 6h: 5 genuine pairs; MAE skill −3,777.0852%; 276 fallback pairs; no bootstrap CI.
- 24h: 1 genuine pair; MAE skill −11,194.1087%; 71 fallback pairs; no bootstrap CI.
- 72h: 0 genuine pairs; skill unavailable; 24 fallback pairs; no bootstrap CI.
- All four horizons remain ineligible. Large positive/negative percentages with tiny samples are not release evidence.

Independent strategy diagnostics: AI Compute 1h has 510 pairs and +43.0937% skill with positive lower 95% bound (+30.6879%), but this is a per-strategy diagnostic and does not validate the joint selector. AI Compute 6h has 148 pairs and −154.243% skill; 24h has 35 pairs; 72h has 8 pairs. BTC Mining 1h has 66 pairs and −17.8616% skill; 6h has 10 pairs and +3.4064%; 24h has 2 pairs and −42.9805%; 72h has 1 pair and −3.2435%. The joint selector still has extensive persistence fallbacks. The rolling live-hashrate window change preserves eligible live windows but has not produced a valid BTC Mining forecast.

Investment readiness remains `not_investment_validated`: realized GPU bookings/payouts, BTC pool settlements, metered all-in electricity/export, hardware invoices/financing, operating costs and battery meter/degradation evidence remain missing.

### Release blockers and invariants
1. Independent review of PR #94; resolve findings and rerun checks on the final head.
2. Every required horizon must independently reach at least 100 genuine non-overlapping OOS pairs, at least 5% MAE skill over persistence, a positive lower 95% confidence bound, no persistence fallback, and no negative/unavailable strategy result.
3. Continue sustained provenance-verified hash-rate collection; preserve freshness and timestamp alignment.
4. Verify email delivery/one-time verification, tenant-safe persistence, restart/recovery, recurring backups/PITR and production-data restore.
5. Supply actual settled GPU/BTC revenue, metered energy/export, site tariff, capex/financing and operating-cost evidence.
6. Obtain explicit cost approval before paid Railway backup/PITR.

Do not merge/deploy or enable autonomous dispatch, trading, wallet transactions or hardware writes while any gate remains open.

---


## Latest verification — 2027-01-01 19:05 UTC

**Decision: HOLD — no production release approval.** This section supersedes earlier 2027-01-01 forecast and runtime measurements. Earlier sections are retained as historical evidence.

### GitHub / PR #94
- PR #94 remains open, draft and unmerged. Branch `fix/btc-network-provenance-gating`; main base `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`. Branch is 75 commits ahead and 0 behind.
- Current head: `eda467ae2f0b9e9332393ecc0ad1b0b477a76ea7`.
- All five workflows passed on this exact head: Browser Smoke `53184528994`, isolated PostgreSQL Recovery `53184528998`, CodeQL `53184529009`, SYNPORA CI `53184529056`, Economic Validation `53184529006`.
- SYNPORA CI's live-production smoke step was skipped. PostgreSQL recovery used an isolated test database, not production data. Economic Validation job success means report generation completed; it does not mean the forecast gate passed.
- Independent review remains absent: zero submitted reviews and zero inline review threads.

### Railway production — 2027-01-01 19:05 UTC
- API, PostgreSQL and fallback monitor are healthy; zero active warnings/criticals, zero recent failed deployments, no pending work. Monitor cron latest execution succeeded at 19:00:48 UTC.
- API deployment `7d5bc66c-fed6-4259-bca6-bdc79462501e` still runs main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; PR code is not live.
- The full-day RailQL sample still contains the six 5xx requests from 10:54:54–10:54:55 UTC, all from one client: two model-registry 503s, two hardware catalogue 500s and two legacy market-route 502s. The hardware traceback confirms missing `list_profiles`. No additional API 5xx rows were returned through 19:05 UTC. The PR contains guarded hardware/model routes and a market compatibility alias, not yet deployed.
- PostgreSQL has a 500 MB persistent volume. Recurring backups, PITR and a production-data restore remain unverified.

### Latest economic validation — run 53184529006 / artifact 18418754264
Generated 2027-01-01 19:00:42 UTC; artifact retained until 2027-01-03 19:02:05 UTC.
- 10,000 observations received; 1,226 rejected/duplicate; 8,774 usable external observations. Median interval 12.03 minutes; p90 15.07 minutes.
- Mempool history status `available`: 365 daily points received and 2,798 observations backfilled. Source timestamp gate applied; zero stale BTC/GPU source observation pairs were reported.
- Joint production-corrected OOS validation (non-overlapping windows):
  - 1h: 19 genuine pairs; MAE skill −1.2413%; 1,605 persistence fallbacks; not eligible.
  - 6h: 4 genuine pairs; MAE skill +95.2916%; 277 persistence fallbacks; not eligible because the sample is far below 100.
  - 24h: 0 genuine pairs; 72 persistence fallbacks; not eligible.
  - 72h: 0 genuine pairs; 24 persistence fallbacks; not eligible.
- Independent AI Compute diagnostics: 1h = 526 pairs, +33.941% MAE skill vs persistence, per-strategy diagnostic marked eligible; 6h = 123 pairs, −55.602%; 24h = 29 pairs, +43.619% but under-sampled; 72h = 3 pairs, +58.701% but under-sampled. These do not validate the joint selector or BTC Mining. Independent BTC Mining diagnostics: 1h = 62 pairs, −7.635%; 6h = 8 pairs, −6.603%; 24h/72h = 0 pairs.
- Calibration correction weights remain zero for AI Compute, BTC Mining, Battery and Grid; the calibrator requires at least 24 prior pairs before a non-zero correction. The joint forecast gate reports observed MAE skill 0.0% and remains blocked against the required 5% skill and 100-pair minimum.
- Selector bottleneck: at 1h the BTC selector accepted 62 origins and the GPU selector 526, but only 19 origins passed both; BTC's best-candidate holdout diagnostics were weak/negative across most candidates. At 6h the selectors accepted 8 BTC and 123 GPU origins, with only 4 joint pairs. This is a joint selector/strategy-quality issue, not a lack of raw market rows. Data-volume lower bounds estimate about 34 additional days for 100 horizon-separated 24h origins and 244 additional days for 72h; these estimates do not guarantee selector acceptance or forecast skill.
- Independent paired bootstrap: 1,974 pairs; −22.384% MAE skill vs persistence; AI Compute chosen in all 1,974 cases; status `low_information_single_strategy_dominance`. This is not validated strategy selection.
- Investment readiness remains `not_investment_validated`. Actual GPU bookings/payouts, BTC pool settlements, metered all-in electricity/export, capex/financing, maintenance/overhead, taxes/insurance and battery meter evidence remain missing. Zero-cost defaults and illustrative tariff/export values are not investment inputs.

### Release blockers and invariants
1. Independent review of PR #94; resolve findings and rerun checks on the final head.
2. Keep the forecast gate unchanged: each required horizon independently needs at least 100 genuine non-overlapping OOS pairs, at least 5% MAE skill over persistence, a positive lower 95% confidence bound, no persistence fallback, and no negative/unavailable strategy result.
3. Continue sustained hashrate provider monitoring and preserve provenance/freshness/time-alignment checks.
4. Verify email delivery/one-time verification, tenant-safe persistence, restart/recovery, sustained collector reliability, recurring backups/PITR and production-data restore.
5. Supply actual settled GPU/BTC revenue, metered energy/export, site tariff, capex/financing and operating-cost evidence.
6. Obtain explicit cost approval before paid Railway backup/PITR.

Do not merge/deploy or enable autonomous dispatch, trading, wallet transactions or hardware writes while any gate remains open.

---


## Evening verification — 2027-01-01 18:58 UTC

**Decision: HOLD — no production release approval.** This is a new live check. Earlier dated sections remain historical evidence; they are not today's current measurements.

### GitHub / PR #94
- PR #94 remains open, draft, mergeable and unmerged. Branch: `fix/btc-network-provenance-gating`; base/main: `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`. The branch is 74 commits ahead and 0 behind main.
- Current PR head before this evidence refresh: `42332056fe170d2cea584cdc8760f80d7f4a67fe`.
- All five workflows passed on that exact head: Browser Smoke `53109211376`, CodeQL `53109211043`, isolated PostgreSQL Recovery `53109211050`, SYNPORA CI `53109211135`, Economic Validation `53109211035`.
- CI live-production smoke was skipped. PostgreSQL recovery used an isolated test database, not production data. The Economic Validation workflow job succeeded because it completed and uploaded the report; the empirical forecast gate in that report remains blocked.
- Independent review remains absent: zero submitted reviews and zero inline review threads.

### Railway production — 2027-01-01 18:55 UTC
- API, PostgreSQL and fallback monitor are healthy; zero active warnings/criticals, zero failed/crashed deployments in the last 24 hours, no pending work. Monitor's latest cron execution succeeded at 18:55:09 UTC.
- API deployment `7d5bc66c-fed6-4259-bca6-bdc79462501e` still runs main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; PR code is not live.
- The latest 24-hour RailQL query found six API HTTP 5xx requests at 10:54:54–10:54:55 UTC from the same client: two intentional model-registry 503s, two hardware catalogue 500s and two legacy market-route 502s. The runtime traceback confirms `NameError: name 'list_profiles' is not defined` in the legacy hardware profile handler. The PR branch contains fail-closed hardware/model guards and the legacy market route alias; its regression tests cover controlled hardware/model 503 responses and the market alias. Those branch fixes are not live until an approved release.
- PostgreSQL has a 500 MB persistent volume. Recurring backups, PITR, post-update production backup and a production-data restore remain unverified.

### Latest economic validation — run 53109211035 / artifact 18388903114
Generated 2027-01-01 07:50:30 UTC; artifact retained until 2027-01-03 07:52 UTC.
- Market history: 10,000 received, 1,249 rejected/duplicate, 8,751 usable external observations; median interval 12.04 minutes, p90 15.07 minutes.
- **Hashrate collection recovered in this run:** Mempool endpoint status `available`, 365 daily points received and 2,824 observations backfilled. Continue monitoring; one successful backfill does not establish sustained availability.
- Joint genuine non-overlapping horizon validation: 1h = 18 pairs, +38.312% skill, confidence interval unavailable; 6h = 5 pairs, −312.560% skill; 24h = 0 pairs; 72h = 0 pairs. Every horizon remains ineligible.
- Persistence selector fallbacks remain substantial: 1h BTC/GPU = 1,525/1,070; 6h = 263/152; 24h = 64/31; 72h = 18/6. Do not count fallback pairs as genuine model pairs.
- Independent AI Compute diagnostics do not validate the combined selector: 1h = 522 pairs, +36.356% skill, lower 95% CI +25.198% (strategy-only diagnostic); BTC Mining 1h = 67 pairs, +4.338%, lower CI −11.473%. At 6h, AI Compute has 122 pairs and −258.337% skill. At 24h, AI Compute has 34 pairs and +60.391% but is under-sampled; BTC Mining has 1 pair and −2.626%. At 72h, AI Compute has 12 pairs and no estimable confidence interval; BTC Mining has zero pairs.
- Global independent paired bootstrap: 1,974 pairs, −22.317% MAE skill versus persistence, with AI Compute selected in all 1,974 cases; status `low_information_single_strategy_dominance`. This does not validate strategy selection.
- Investment readiness remains `not_investment_validated`. Actual GPU bookings/payouts, BTC pool settlements, metered all-in electricity/export, capex/financing, operating/maintenance costs, taxes/insurance and battery meter evidence remain missing. Zero-cost defaults and illustrative tariff values are not investment inputs.

### Release blockers and invariants
1. Independent review of PR #94; resolve findings and rerun checks on the final head.
2. Keep the forecast gate unchanged: every horizon independently needs at least 100 genuine non-overlapping OOS pairs, at least 5% MAE skill over persistence, a positive lower 95% confidence bound, no persistence fallback, and no negative/unavailable strategy result.
3. Continue verifying network-hashrate source availability, provenance, timestamp alignment and freshness without weakening thresholds.
4. Verify email delivery/one-time verification, tenant-safe persistence, controlled restart/recovery, sustained collector reliability, recurring backups/PITR and a production-data restore.
5. Supply actual settled GPU/BTC revenue, metered energy/export, site tariff, capex/financing and operating-cost evidence.
6. Obtain explicit cost approval before paid Railway backup/PITR.

Do not merge/deploy or enable autonomous dispatch, trading, wallet transactions or hardware writes while any gate remains open.

---


## Morning verification — 2027-01-01 07:49 UTC

**Decision: HOLD — no production release approval.** Keep `recommendation_only`, `hardware_write=false` and `autonomous_control=false`.

### Fresh GitHub verification (2027-01-01)
- PR #94 is still open, draft and unmerged. Current head: `cb90ab820965865e612024350d3b86395bb49200`; base: `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`.
- All five workflows passed on the exact current PR head: Browser Smoke `52924830654`, CodeQL `52924830664`, isolated PostgreSQL Recovery `52924830671`, SYNPORA CI `52924830788`, Economic Validation `52924830617`. The CI job's live-production smoke step was skipped; the recovery test remains isolated and is not a production-data restore.
- Review API still reports zero submitted reviews and zero inline review threads. Independent review remains missing.

### Fresh Railway production verification (2027-01-01 07:49 UTC)
- Three services are healthy: API online (1/1), PostgreSQL online (1/1), fallback monitor latest cron succeeded at 07:45:24 UTC. Zero active warnings/criticals, zero recent failed deployments in the last 24h, no pending work.
- API deployment remains `7d5bc66c-fed6-4259-bca6-bdc79462501e`, created 2026-11-22, from main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`. PR #94 is not deployed.
- RailQL search from 2026-12-31 07:45 UTC through 2027-01-01 07:49 UTC returned zero API HTTP 5xx rows and zero API error-level log rows. This is a one-day observation only, not a long-term reliability claim.
- PostgreSQL still has a 500 MB persistent volume. Recurring backups, PITR, post-update backup and production-data restore remain unverified.

### Latest economic validation artifact
Run `52924830617`, artifact `18312428431`, generated 2026-12-31 07:39:37 UTC; artifact retained until 2027-01-02 07:41 UTC.
- History: 10,000 received, 1,340 rejected/duplicate, 8,660 usable external observations; median gap 12.04 minutes, p90 15.24 minutes.
- Critical data-provider issue: network hashrate history reports `unavailable:URLError`, only 4 observations backfilled, and 0 points received from the configured Mempool endpoint in this run. Provenance/freshness gating must remain fail-closed.
- Joint genuine non-overlapping model pairs: 1h=18, 6h=2, 24h=0, 72h=0. All horizons remain ineligible. 1h skill +38.312% and 6h +25.155% are tiny-sample diagnostics, not release evidence. No lower 95% confidence bound is available for the 1h joint sample.
- The global independent paired-bootstrap diagnostic has 1,974 pairs but reports -22.342% MAE skill versus persistence and `low_information_single_strategy_dominance`; AI Compute is selected in all 1,974 cases. This is not a successful strategy-selection validation.
- Investment readiness remains `not_investment_validated`. The artifact explicitly says realized cashflow is not validated; actual GPU bookings/payouts, BTC pool settlements, metered all-in electricity/export, capex/financing, operating costs and battery meter evidence are missing. Zero-capex defaults and illustrative tariff/export/battery values are not investment inputs.

### Release blockers and invariants
1. Independent review of PR #94 and resolution of findings.
2. Keep the forecast gate unchanged: every horizon independently needs at least 100 genuine non-overlapping OOS pairs, at least 5% MAE skill over persistence, positive lower 95% confidence bound, no persistence fallback, and no negative/unavailable strategy result.
3. Investigate and restore reliable network-hashrate collection; verify source provenance, timestamp alignment and freshness without relaxing thresholds.
4. Verify email delivery/one-time verification, durable tenant-safe persistence, controlled restart/recovery, sustained collector reliability, recurring backups/PITR and a production-data restore.
5. Supply actual settled GPU/BTC revenue, metered energy/export, site tariff, capex/financing and operating-cost evidence.
6. Obtain explicit cost approval before paid Railway backup/PITR.

Do not merge/deploy or enable dispatch, trading, wallet transactions or hardware writes while any gate remains open.

---


## Current release status — 2026-12-29

**Decision: HOLD — not approved for full production release, investment use, automated trading or hardware dispatch.** Keep `recommendation_only`, `hardware_write=false` and `autonomous_control=false`.

### Branch and verification

- PR #94 remains draft, open and unmerged. Latest code-bearing head: `a6ae8d29cb8eb39ae4078392b0bd61d22b3faccc`; the branch tip also contains subsequent documentation-only evidence refreshes. GitHub review API confirms zero submitted reviews and zero inline review threads; owner-authored issue comments are not independent review.
- All five workflows passed on this exact head on 2026-12-29: SYNPORA CI run `52603214370`, CodeQL `52603214502`, Browser Smoke `52603214350`, isolated PostgreSQL recovery `52603214240`, and Economic Validation `52603214518`. The economic report job succeeded, but its empirical forecast release gate remains **BLOCKED**.
- A Railway isolated sandbox was built from the same commit with a fresh empty PostgreSQL instance. The sandbox check passed 5/5: DATABASE_URL connectivity, /health HTTP 200, PostgreSQL readiness, API readiness and image fingerprint. This is not a production-data restore or proof of tenant-safe persistence on the live database.
- Added regression tests cover Frankfurter ECB HTTP 404 and 503 fallback to a fresh blended rate. The branch also contains fail-closed hardware/model catalogue guards and the legacy market route alias.
- No PR code has been deployed. Railway production API remains on the 2026-11-22 main deployment, commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`.

### Production observations

- Live Railway recheck at 2026-12-29 20:13 UTC: all three services online/healthy, zero active warnings/criticals, zero failed deployments in the last 24 hours, and no pending work. PostgreSQL has one running replica and a 500 MB persistent volume; no recurring backup schedule or PITR evidence is configured. The fallback monitor's last observed run succeeded at 20:10:45 UTC in `recommendation_only` mode; collector and market-data ages were 220.4/220.5 seconds.
- The latest 24-hour HTTP sample contained six 5xx responses at 2026-12-29 08:07 UTC, all from one external scanner: two intentional model-registry 503 responses, two hardware-catalogue 500 responses (including missing `list_profiles`), and two legacy `/api/v1/market` 502 responses. These are not fixed in the live deployment.
- The PR branch returns controlled fail-closed 503 responses for unsupported hardware catalogue routes and routes legacy `GET /api/v1/market` through the provenance-aware live handler. The catalogue remains intentionally unavailable until a trusted implementation exists.
- The branch prefers a fresh ECB EUR/USD observation and falls back to Frankfurter's explicitly labelled blended multi-provider rate only when the ECB observation is stale or unavailable. Both are rejected if older than 96 hours.

### Latest empirical validation — 2026-12-29

Economic Validation run `52603214518`, artifact `18179776155`, generated 2026-12-29 20:08:00 UTC (artifact retained until 2026-12-31 20:08 UTC).

- The report records 8,503 external observations each for BTC price, network hashrate and difficulty. Investment readiness remains `not_investment_validated`.
- Joint genuine non-overlapping horizon pairs: 1h = 17, 6h = 2, 24h = 0, 72h = 0. Every horizon remains ineligible because it is below the 100-pair minimum and has unresolved selector/persistence fallback, skill and/or confidence blockers.
- 1h joint MAE skill is +38.880%, but the lower 95% confidence bound is unavailable and 17 pairs are insufficient. Independent diagnostics: GPU 1h = 504 pairs, +37.321% skill, lower 95% CI +26.369%; BTC 1h = 63 pairs, +4.132% skill, lower 95% CI -12.483%. This does not approve the combined selector.
- Other independent diagnostics remain ineligible: GPU 6h = 129 pairs with -131.482% skill; GPU 24h = 30 pairs with -57.892%; GPU 72h = 8 pairs, too few despite +36.908%. BTC Mining diagnostics are also under-sampled or negative.
- Data-volume lower bounds estimate about 36.24 additional days for 100 non-overlapping 24h pairs and 246.01 days for 100 72h pairs at the current cadence. These estimates do not guarantee model quality or release approval.
- Missing investment evidence includes settled GPU bookings/payouts, BTC pool settlements, metered all-in energy/export, hardware capex/financing, operating costs and battery outcomes.

### Mandatory release requirements

1. Obtain independent review of PR #94. Resolve review comments and rerun all checks on the final head.
2. Keep the forecast gate unchanged. Each horizon must independently reach at least 100 genuine non-overlapping out-of-sample pairs, at least 5% MAE skill over persistence, a positive lower 95% confidence bound, no persistence fallback, and no negative/unavailable strategy result.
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


## Daily verification — 2026-12-30 08:35 Europe/Vienna

**Decision remains HOLD — no production release approval.** This is a new live check; prior dated observations below are retained as history and must not be read as today's measurements.

### Current GitHub evidence

- PR #94 is still open, draft, mergeable, and unmerged. Branch: `fix/btc-network-provenance-gating`; current head: `78e0fde08d70cb2a5975b8ad96cf305471808b06`; base main SHA: `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`.
- Five workflows completed successfully on the current PR head: SYNPORA CI run `52604874194`, CodeQL `52604874258`, Browser Smoke `52604874266`, Isolated PostgreSQL Recovery `52604874256`, and Economic Validation `52604875813`. Workflow success confirms report/test execution, not forecast approval.
- Review API still reports zero submitted reviews and zero inline review threads. Independent code review remains outstanding.

### Current Railway production evidence

- At 2026-12-30 08:35 Europe/Vienna, Railway reports all three services healthy: API online (1/1), PostgreSQL online (1/1), and fallback monitor last execution succeeded at 07:30:19 UTC. Zero active warnings/criticals, zero recent failed/crashed deployments in the last 24 hours, and no pending work.
- The latest live API deployment is still `7d5bc66c-fed6-4259-bca6-bdc79462501e`, branch `main`, commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`, created 2026-11-22 09:13:34 UTC. PR #94 head is not deployed.
- The 24-hour HTTP query returned six 5xx requests, all from one external client at 2026-12-29 08:07 UTC: two intentional model-registry 503s, two hardware profile/adapter 500s, and two legacy market-route 502s. No further 5xx rows appeared in the queried interval. Runtime logs identify the hardware error as `NameError: name 'list_profiles' is not defined`. These requests are still part of the 24-hour evidence window; branch fixes are not live.
- The monitor service had a successful redeployment at 02:00 UTC and its latest cron execution succeeded at 07:30:19 UTC. This does not substitute for sustained collector reliability evidence.
- PostgreSQL remains online with a persistent volume. Recurring backups, PITR, post-update production backup, and a production-data restore drill remain unverified.

### Latest economic artifact — run 52604875813

- Artifact `18179962128` was generated 2026-12-29 20:15:51 UTC. Market history: 9,825 received, 1,321 rejected/duplicate, 8,504 usable external observations; median gap 12.04 minutes, p90 15.13 minutes. Network-hashrate history reports 365 received daily points and 2,844 backfilled observations, using completed daily buckets with a maximum age of 36 hours.
- Joint genuine non-overlapping model pairs: 1h = 17, 6h = 2, 24h = 0, 72h = 0. Joint 1h MAE skill is +38.880% but no 95% confidence interval is estimable from the sample. Joint 6h skill is +25.155% on only two pairs. All four horizons remain ineligible.
- Independent AI Compute 1h diagnostic: 504 pairs, +37.321% MAE skill, lower 95% CI +26.369% (research-only, not approval of the combined selector). BTC Mining 1h: 63 pairs, +4.132%, lower 95% CI −12.483%. AI Compute 6h: 129 pairs, −131.482%; 24h: 30 pairs, −57.892%; 72h: 8 pairs, +36.868% but under-sampled. Do not extrapolate the 1h AI Compute result to BTC Mining or longer horizons.
- The validator's global forecast-quality gate remains blocked: 1,974 paired walk-forward observations in the independent comparator yield −22.388% MAE skill versus persistence; production corrected horizon validation remains ineligible. No horizon meets the required 100 genuine non-overlapping pairs plus at least 5% skill and positive lower 95% confidence bound without persistence fallback.
- Investment readiness remains `not_investment_validated`. Missing evidence still includes settled GPU bookings/payouts, BTC pool settlements, metered all-in electricity/export, capex/financing, operating/maintenance costs, and battery meter data. Illustrative tariff scenarios are not site-specific quotes.

### Release gates unchanged

Independent review; all-horizon forecast criteria; real settlement/cost evidence; verified email receipt and one-time verification; tenant-safe durable persistence; sustained collector operation; recurring backup/PITR plan and production restore evidence remain required. Do not merge or deploy, do not enable autonomous dispatch/hardware writes/trading/wallet actions, and do not activate paid infrastructure without explicit approval.


### Evidence integrity note — documentation commit

The checklist refresh above was committed as `352d1a0ba04a25b4823fc22e1c406d861fb5fee4`, which is now the PR branch tip. A fresh workflow lookup for this documentation-only commit returned no workflow runs. The five successful runs listed above are on its parent `78e0fde08d70cb2a5975b8ad96cf305471808b06`; they verify the unchanged code-bearing tree but are not claimed as checks on the final documentation commit. Rerun the five workflows on the final PR head before merge/release.


## Daily verification — 2026-12-31 08:36 Europe/Vienna

**Decision: HOLD — no production release approval.** All evidence below was checked live on 2026-12-31; older sections are historical snapshots.

### GitHub / PR #94
- PR #94 is open, draft, mergeable and unmerged. Branch `fix/btc-network-provenance-gating`; head `f529424030a7c73bd7081975d1e8d64b066afcc5`; base main `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`.
- All five workflows now passed on this exact head on 2026-12-30: CI run `52704319887`, CodeQL `52704319884`, Browser Smoke `52704319847`, isolated PostgreSQL recovery `52704319848`, Economic Validation `52704319845`. CI's live-production smoke job was skipped. Recovery exercised a disposable PostgreSQL container, not the production database.
- The Economic Validation workflow job succeeded because it completed the validator and uploaded its report; the empirical forecast release gate inside the report is still BLOCKED.
- Review API: zero submitted reviews and zero inline review threads. Independent review remains outstanding.

### Railway / production logs
- At 08:36 Europe/Vienna: API, PostgreSQL and fallback monitor all report healthy; zero active warnings/criticals, zero failed/crashed deployments in the last 24h, no pending work. Monitor last cron execution succeeded at 07:35:58 UTC.
- API deployment remains `7d5bc66c-fed6-4259-bca6-bdc79462501e`, running main commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`; PR #94 is not deployed.
- The 24h HTTP 5xx query returned exactly six requests, all on 2026-12-30 19:56:48–19:56:50 UTC from the same client: `GET /api/v1/models` 503 twice, `GET /api/v1/hardware/adapters` 500, `GET /api/v1/hardware/device-profiles` 500, and `GET /api/v1/market` 502 twice. Runtime trace for the hardware adapter route reports `TypeError: list_adapters() missing 2 required positional arguments: 'db' and 'farm_id'`. This is a new confirmed live API defect; do not claim it is fixed by PR #94 without a matching regression test and current-head code evidence.
- Separate error logs show automated sensitive-path reconnaissance (environment and PHP diagnostic paths) detected and rejected with 404s; no successful sensitive-file access is indicated by these events.
- PostgreSQL remains on a 500 MB persistent volume. Recurring backups, PITR, a post-update production backup and a production-data restore drill remain unverified.

### Latest economic validation — run 52704319845
- Artifact `18222050808`, created 2026-12-30 07:38:34 UTC, expires 2027-01-01 07:38:33 UTC.
- External observations: BTC price 8,550; network hashrate 8,550; difficulty 8,550.
- For each international tariff reference scenario, joint genuine non-overlapping OOS pairs are 1h=18, 6h=2, 24h=0, 72h=0. The 1h joint skill is +38.312% but the lower 95% confidence bound is unavailable; 6h is +25.155% on two pairs; 24h/72h have no eligible joint estimate. All horizons remain blocked.
- Independent diagnostics: BTC 1h 66 pairs, +3.835% skill, lower 95% CI -12.675%; GPU 1h 507 pairs, +37.193%, lower CI +26.549% (research-only). BTC 6h 6 pairs, -0.026%; GPU 6h 131 pairs, -131.202%. BTC 24h 1 pair, -0.521%; GPU 24h 31 pairs, -53.971%. BTC 72h 0 pairs; GPU 72h 8 pairs, +35.081% but under-sampled. Per-series GPU results do not replace the joint BTC+GPU release gate.
- The validator's 1h joint result has 18 genuine pairs; the 6h result has 2; 24h and 72h have zero. The 5% MAE-skill threshold, positive lower 95% confidence bound, 100-pair minimum and no-persistence-fallback requirements remain unchanged.
- Investment validation remains separate and unapproved: no verified realized GPU payouts, BTC pool settlements, all-in metered electricity invoices or settled battery outcomes were evidenced by this run.

### Actions / release gates
- Updated this checklist with today's verified evidence. No application code was changed, merged or deployed.
- Keep `recommendation_only`, `hardware_write=false`, `autonomous_control=false`.
- Before release: independent review; resolve the live hardware adapter 500 with regression coverage; verify all required SaaS/auth/tenant and email flows; prove recurring backup/PITR and production restore; gather real site-specific revenue/cost evidence; and keep all four empirical forecast horizons blocked until they independently pass the unchanged criteria.
- No paid Railway backup/PITR feature was enabled. No trade, wallet, dispatch or hardware write was performed.


## Daily verification — 2027-01-02 08:02 Europe/Vienna

**Decision: HOLD — no production release approval.** This section records only evidence freshly rechecked on this run. PR #94 remains open, draft and unmerged. Exact head at check: `42484ca02dde0ca11f65fded526bff086c37b3fc`; base/main: `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2` (98 commits ahead, 0 behind). Railway API is still deployed from `main` at `63966cd...`; PR #94 is not deployed.

### GitHub checks and review

All five workflows completed successfully on the exact PR head `42484ca02dde0ca11f65fded526bff086c37b3fc`:
- Economic Validation `53190365506` — success; artifact `18421946254`.
- Browser Smoke `53190365475` — success.
- Isolated PostgreSQL Recovery `53190365445` — success (isolated test recovery, not a production-data restore).
- CodeQL `53190365511` — success.
- SYNPORA CI `53190365483` — success.

GitHub review lookup returned zero submitted reviews. Independent code review remains outstanding. Workflow success is not a forecast or production-release pass.

### Economic Validation — artifact generated 2027-01-01 19:48:52 UTC

- 10,000 observations received; 1,224 rejected/duplicate; 8,776 usable external observations. Median interval 12.03 minutes; p90 15.07 minutes. Last observation timestamp 2027-01-01 19:31:10 UTC.
- Network hashrate history: 365 daily points and 2,797 backfilled observations, aligned to the latest completed daily bucket (maximum age 36h, no look-ahead). These are daily historical values, not intraday live measurements.
- Joint production-corrected non-overlapping OOS (same result across all four illustrative tariff scenarios):
  - 1h: 19 genuine pairs; MAE skill +72.9815%; 1,596 persistence fallback pairs; no confidence interval (0 bootstrap replicates).
  - 6h: 5 genuine pairs; MAE skill −3,777.0852%; 277 persistence fallback pairs; no confidence interval.
  - 24h: 1 genuine pair; MAE skill −11,194.1087%; 71 persistence fallback pairs; no confidence interval.
  - 72h: 0 genuine pairs; skill unavailable; 24 persistence fallback pairs.
- Every horizon remains ineligible. BTC 1h independent diagnostic: 66 pairs, −17.8616% skill, lower 95% bound −70.497%; AI Compute 1h diagnostic: 510 pairs, +43.0937%, lower 95% bound +30.6879% (this does not validate the joint selector). AI Compute 6h remains −154.243% over 148 pairs.
- Investment readiness remains `not_investment_validated`. Real GPU bookings/settled payouts, BTC pool settlements/fees, metered electricity/export settlements, hardware purchase/installation/financing, and actual operating costs remain absent. Capex/tariff/utilization and export assumptions are illustrative, not verified cashflows or site quotes.

### Railway production — current inventory and deployment comparison

- Railway production environment inventory returned three live services, no staged changes, and no pending work. Environment status summary: 3 services, 0 services with issues, 0 failures.
- API service `synpora`: live, one replica, source `main`, latest deployment `7d5bc66c-fed6-4259-bca6-bdc79462501e`, status SUCCESS, created 2026-11-22 09:13:34 UTC. Deployment metadata identifies commit `63966cd6796c3f6d9fe410b590fc7fec4e3bb3e2`. Custom domain `synpora.com` and Railway service domain are configured.
- PostgreSQL: live, one replica; persistent volume `postgres-volume` is 500 MB and mounted at `/var/lib/postgresql/data`.
- Fallback monitor: live; cron schedule `*/5 * * * *`; latest deployment status SUCCESS (2027-01-01 15:35:17 UTC). Its configured monitor asserts recommendation-only mode, disabled hardware/autonomous control, collector freshness and external market-data freshness. This configuration is not itself proof of a successful current cron execution; this run did not retrieve a fresh runtime log tail.
- Backup inventory: one manual backup `Pre-Security-Patch Backup`, created 2026-12-13, size 136 MB, expiry 2027-01-12; no recurring backup schedules returned. PITR and a production-data restore remain unverified. The isolated GitHub recovery workflow does not close this production gate.
- No production deployment, rollback, configuration change or paid infrastructure change was performed.

### Mandatory blockers and safeguards — unchanged

1. Independent review of PR #94; resolve findings and rerun checks on the final head.
2. Every required forecast horizon must independently meet the existing minimum of 100 genuine non-overlapping OOS pairs, at least 5% MAE skill over persistence, positive lower 95% confidence bound, no persistence fallback, and no negative/unavailable strategy result.
3. Prove sustained provenance-verified hash-rate collection, not merely daily backfilled history or a single fresh snapshot.
4. Verify actual email receipt and one-time verification, tenant isolation, durable persistence/restart recovery, recurring backups/PITR and production-data restoration.
5. Supply real GPU/BTC settlements and actual site-specific energy, export, capex/financing and operating-cost evidence.
6. Obtain explicit cost approval before enabling paid backup/PITR.

Keep `recommendation_only`, `hardware_write=false`, and `autonomous_control=false`. Do not merge or deploy while any gate remains open; do not activate autonomous trading, wallet or hardware actions.


### Runtime incident update — 2027-01-02 08:05 Europe/Vienna

A fresh RailQL review of the production API's HTTP and error logs found a new repeat of the known hardware-route defect. Between 2027-01-01 07:00 UTC and 2027-01-02 07:02 UTC, 12 HTTP 5xx requests were recorded in two six-request bursts (2027-01-01 10:54:54 UTC and 2027-01-02 00:11:52 UTC), from two external client IPs. Each burst included:
- `GET /api/v1/hardware/adapters` — HTTP 500.
- `GET /api/v1/hardware/device-profiles` — HTTP 500.
- `GET /api/v1/market` — HTTP 502 (two requests).
- `GET /api/v1/models` — HTTP 503 (two requests; guarded fail-closed behavior).

Production API error logs at 2027-01-02 00:11:52 UTC identify `TypeError: list_adapters() missing 2 required positional arguments: 'db' and 'farm_id'` in the `hardware_adapters` handler. This confirms the hardware adapter defect is still live; the guarded model 503s are intentional, while the market 502s require separate investigation. The PR #94 changed-file comparison does not include `backend/app/main.py`, so its current diff does not establish a fix for this runtime hardware defect. Do not describe the defect as fixed or release the branch as a remedy for it.

The fallback monitor logs show repeated PASS executions on 2027-01-02, including 07:00:42 UTC with recommendation-only mode, live collector quality, readiness ready, and collector/market-data ages around 226 seconds. This confirms monitor success at that timestamp, but does not negate the API 5xx incidents above or prove forecast quality.

No runtime configuration or application code was changed in response to these incidents. Treat hardware adapter 500s and market-route 502s as additional release blockers until a code change is made with regression coverage and verified on a current branch head.
