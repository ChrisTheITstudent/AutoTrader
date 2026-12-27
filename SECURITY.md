# Security policy

## Current local practice profile

[Local diagnostics](docs/milestones/M11.md) require a one-hour, randomly generated code sent only in the Authorization header. Use a private terminal and a trusted browser on the same machine. Lock or leave the page to clear its copy. Stop the backend to invalidate the code for everyone. Restart it if the code is exposed. Never share terminal output, browser network captures, clipboard contents or a screenshot containing a code. Do not place it in a URL, configuration, shell history or test record.

The optional [M13 synthetic tracker](docs/milestones/M13.md) uses the same local read guard. Its publisher is a separate explicit command. No HTTP route can start it or advance a checkpoint. Protect the practice checkout, including `tracker-m13.db`, its journal files and the pinned ledger. Refuse linked files. Do not assume a local digest can authenticate a wholesale rollback or defend against a privileged writer. Lock the tracker before leaving the computer. Never enter a code into a remote page.

Only the database liveness probe is public on the local API. Keep the dashboard and API on loopback. The synthetic examples and saved layouts are accessible to the local browser. This single-reader setup has no user identity, remote authentication or TLS. Do not expose development servers. Docker administrators control the container code and volume. Use a separate practice checkout and database. Never commit credentials, private archives, database files or market/account data. Report issues privately to the owner.

The [audit chain](docs/milestones/M11.md#audit-evidence) detects inconsistent records and checks continuity within a running engine. Restore verification also requires an independent checkpoint. Protect it separately. The local drill cannot establish the authenticity of replacement files if every trusted reference has also been replaced. Never re-seal historical rows or clear an emergency stop to recover availability. If verification fails, retain all records and stop the affected service.

Only paper mode and AUD 50 simulated capital are permitted in this profile. No collectors, orders, broker permissions, real funds, autonomous learning, ongoing optimisation or remote access. Future operational access requires a separate review of identity, transport, least privilege, durable audit checkpoints, backup recovery, secret handling and account reconciliation. The [M13 monitoring plan](docs/milestones/M13_MONITORING.md) grants no permissions.

The [M12 comparison](docs/milestones/M12.md) uses a fixed synthetic file in the reviewed frontend. It has no import facility, service credentials or account access. The backend check reads only the bundled file and reconstructs it from the synthetic source. Keep the project copy trusted. A digest detects a mismatched example within the reviewed build. It cannot authenticate a full replacement. Never disable the check, substitute private archives or connect these examples to a trading route.

[Exit lab](docs/milestones/M12_1.md) uses the same trust boundary.
Keep both halves of the reviewed checkout together. The only inputs
are the fixed synthetic paths. Offline fitting runs in memory during
reproduction. The browser receives a verified comparison with no model
loader, training route, execution control or external connection.
If verification fails, restore a trusted project copy separately.
Preserve the original files and keep all collection disabled.

[ML lab](docs/milestones/M12_2.md) rebuilds its own invented paths
and bounded models in memory. Only the reviewed results are loaded
by the dashboard. There is no deserialisation of model files,
background training, import, trading route or upload. Keep the
separate CPU experiment in its own disposable Linux environment.
Require the wheel hashes, dependency audit and environment check.
The [initial LightGBM audit](https://github.com/ChrisTheITstudent/AutoTrader/actions/runs/52114404109)
failed on CVE-2026-92786. Keep this package excluded pending a
reviewed fix. The Python CatBoost distribution was excluded because its
plotting dependencies introduce an [unpatched Pillow advisory](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9).
Reassess before introducing a dependency. Do not weaken the audit.

[Competition](docs/milestones/M12_3.md) uses a [reviewed registry](backend/app/competition/registry.py)
of versioned strategies. Add rules through code review and testing.
Never load user-supplied code, model files or external data through
the registry. Rankings, alerts and replay controls have no authority
to change the primary, relax risk limits, train a model or send orders.
If the bundled results fail verification, keep the original files
and restore a matching trusted checkout separately. Preserve earlier
versions and failed records during any investigation.

## Historical provider notes

The adapters below are disabled. Treat every external payload as untrusted. Exclude credentials, account details and raw payloads from logs. These notes grant no permission to collect data.

The redundant reference collector is read-only, opt-in and credentialless. Equivalent instruments must be explicitly verified and observed prices retain venue attribution. Failover is bounded, fail-closed on disagreement/staleness and never grants execution eligibility. Provider access/rate restrictions must be respected. No order endpoints or automated trade decisions are introduced.

OKX's fixed public spot metadata and WebSocket endpoints supply an independent aggregate-trade reference only. No credentials or order requests; bounded message sizes, connection timeout and backoff. Each backup requires its own prior primary agreement; comparable disagreement clears all anchors. No venue has execution eligibility.

Market archive files contain venue-specific research data. Keep them private and outside version control. The offline reader accepts bounded JSON records and checks the full file, schema, ordering, provenance and checksum before emitting events. SHA-256 here provides an integrity check only. Use trusted local inputs. The CLI supports no order submission, database import, execution or model updates.

The optional AUD quote worker subscribes only to public USDT/AUD data at wss://ws.kraken.com/v2. Quote and trade histories have separate identities. Basis audit records contain timing and selection metadata. The historical repair utility uses fixed public spot endpoints only with explicit --apply. Use a dedicated local database. No provider response bodies belong in audit records.

The M2 Windows runner uses a temporary virtual environment and a temporary database. Local reports and exported data are excluded from the backend Docker context. Only the documented PowerShell example copies report data to the clipboard. Treat the evidence as private and review it before sharing. The isolated failure drill cannot modify collectors or place orders.

Independent USDT/AUD trade collection is opt-in. Allow only public read-only HTTPS requests to api.independentreserve.com, api.btcmarkets.net, api.exchange.coinjar.com, data.exchange.coinjar.com and www.okx.com through the fixed adapters. No redirects, credential endpoints or user-selected URLs. Keep reports private. A backup must pass market identity, freshness and price checks before it can supply an indicative conversion.

The optional Kraken AUD stream uses only wss://ws.kraken.com/v2 with a fixed public trade subscription. Require online status, acknowledgement and a snapshot before updates. Bound message size, queue, handshake, idle time and timing history. Discard malformed batches. A conflicting price or timestamp for the current Kraken ID suppresses conversion until a newer validated trade arrives. Heartbeats never refresh trade age. Enabling the existing venue flag also contacts the OKX public instruments and trades endpoints.

The optional AUD book flag enables a fixed read-only GetOrderBook request to api.independentreserve.com for USDT/AUD. No credentials or redirects. The worker uses bounded responses, timeouts, independent backoff, strict order validation and the existing quote freshness and spread limits. A book and trade from that venue count as one source.
