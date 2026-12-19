# M2 infrastructure acceptance matrix

M2 is not complete. Scope is public-data-only, initially crypto BTCUSDT/ETHUSDT. Owner approved merge of PR #4; PR #5 is a candidate, not approved.

| Gate | Current evidence / remaining task |
|---|---|
| Normalised candles and bounded history recovery | Accepted #2/#3. Test freshness, duplicate IDs and missing intervals. |
| Higher-resolution trade and top-of-book collection | Accepted #3. Aggregate trades and sampled quotes, not individual executions. |
| Sequence-validated depth and resync | Accepted #4. Known-region sampled top-20, not full raw depth archive. |
| Stored candle coverage and native quote/AUD provenance | Accepted #4. Reference is indicative, not a conversion. |
| Independent same-instrument provider | #5 candidate; verify instrument identity, freshness, provenance, retention. |
| Failover / recovery / disagreement | #5 candidate; deterministic simulated faults and stale/recovery tests; always reference-only, never venue execution substitution. |
| Migrated SQLite and PostgreSQL persistence, offline CI | #5 local tests and remote CI must pass; migration 0006 tested against existing schema. |
| Operational runtime and redundancy readiness | Run 30-minute public-only soak on owner Windows/network; 95% poll health for each component, including secondary ready; if unmet, investigate without lowering safety thresholds. |
| Archive and replay expectations | Sampled/bounded archives are not complete. Specify raw archival coverage needed for backtest and replay before declaring scalp-ready; no complete tick/depth history claim. |
| Broader provider and market coverage | Other quote currencies, ASX/US shares, ETFs, commodities, forex planned under M12; no coverage claim for them. |
| Audit and production hardening | Lifecycle audit events exist; tamper evidence, backup restoration, authentication and operational monitoring remain future M11 requirements. |
| Review and merge | Exact reviewed head, all required CI jobs successful and explicit owner approval. |

## Operational acceptance command (after reviewed PR merged)

From the backend directory in a locked Python 3.12 virtual environment, on owner Windows:

```powershell
.\.venv\Scripts\python.exe -m scripts.market_data_soak --seconds 1800 --warmup-seconds 60 | Tee-Object -Variable soakOutput
$soakOutput | Set-Clipboard
```

Uses temporary SQLite, no credentials or trading, removes temporary files, reports sample health, CPU, peak temporary DB size and gap counters. Record observed failures (including insufficient secondary-market trade frequency). No automated execution or learning until separately implemented and reviewed. A short developer soak is not equivalent to owner-host endurance verification.
