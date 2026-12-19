# M2 infrastructure acceptance matrix

M2 is not complete. Scope is public-data-only, initially crypto BTCUSDT/ETHUSDT. PRs #2 through #7 accepted. AUD and coverage changes in review.

| Gate | Current evidence / remaining task |
|---|---|
| Normalised candles and bounded history recovery | Accepted #2/#3. Test freshness, duplicate IDs and missing intervals. |
| Higher-resolution trade and top-of-book collection | Accepted #3. Aggregate trades and sampled quotes, not individual executions. |
| Sequence-validated depth and resync | Accepted #4. Known-region sampled top-20, not full raw depth archive. |
| Stored candle coverage and native quote/AUD provenance | Accepted #4. Reference is indicative, not a conversion. |
| Independent same-instrument provider | #5 accepted; #6 adds OKX spot stream, per-venue qualification, source-specific cache. |
| Failover / recovery / disagreement | #5 accepted; #6 adds independently qualified backups, backup loss/switch, reconnect, cross-backup disagreement tests; always reference-only, never venue execution substitution. |
| Migrated SQLite and PostgreSQL persistence, offline CI | 0007 adds only sampled USDT/AUD quotes. Verify duplicate insertion and replay on both engines. |
| Operational runtime and redundancy readiness | Run 30-minute public-only soak on owner Windows/network; 95% poll health for each component, including at least one explicitly qualified backup for every configured symbol; individual venue metrics are diagnostic; if unmet, investigate without lowering safety thresholds. |
| Archive and replay expectations | [Archive specification and replay tests](M2_REPLAY.md) cover observed data, source isolation, delayed arrivals and integrity. Raw tick and depth replay remains outside current coverage. |
| Broader provider and market coverage | Other quote currencies, ASX/US shares, ETFs, commodities, forex planned under M12; no coverage claim for them. |
| Audit and production hardening | Lifecycle audit events exist; tamper evidence, backup restoration, authentication and operational monitoring remain future M11 requirements. |
| Review and merge | Exact reviewed head, all required CI jobs successful and explicit owner approval. |

## Additional operational evidence

- Preserve the 95% trade-only AUD threshold. Check `trade_only_aud_gate_passed` as well as combined indicative AUD health. An indicative midpoint cannot rescue a failed trade gate. Inspect `midpoint_selected_polls` and quote freshness separately.
- Verify both symbols have primary and backup observations and sampled AUD quotes. Any missing full candle minute, internal aggregate ID gap or failed archive round trip fails the soak. A window containing no full minute gives no evidence of candle completeness.
- A developer run cannot close owner-host acceptance. Record the commit, environment, duration, health, missing ranges, outages and availability of qualified backup references. Investigate failed gates before closing M2.

## Operational acceptance command (after reviewed PR merged)

From the backend directory in a locked Python 3.12 virtual environment, on owner Windows:

```powershell
.\.venv\Scripts\python.exe -m scripts.market_data_soak --seconds 1800 --warmup-seconds 60 | Tee-Object -Variable soakOutput
$soakOutput | Set-Clipboard
```

Uses temporary SQLite, no credentials or trading, removes temporary files, reports sample health, polling coverage, longest unhealthy streaks, CPU, peak temporary DB size, gap counters and a replay report per symbol. Record observed failures (including insufficient secondary-market trade frequency). No automated execution or learning until separately implemented and reviewed. A short developer soak is not equivalent to owner-host endurance verification.
