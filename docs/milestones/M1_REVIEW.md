# PR #1: M1 paper-only foundation

Target: main <- feature/m1-foundation. [GitHub PR](https://github.com/ChrisTheITstudent/AutoTrader/pull/1).

Scope: permanent requirements, backend read-only endpoints, startup audit, initial dashboard, locked dependencies, tests and CI. No broker credentials, financial actions or additional costs. Source imported from original bundle and local review of the hardened change completed.

Evidence: initial GitHub Actions run 49890504684 passed backend, frontend and Compose/PostgreSQL. Local hardened validation: 11 pytest tests, Ruff, mypy, one Vitest test, production build, npm audit (zero known vulnerabilities), pip-audit (no known vulnerabilities) and clean locked installs. Reviewed the workflow, Dockerfile and lock changes. Build environment differs from owner Windows PC; initial CI success is not certification of a future trading system.

Review disposition: HOLD MERGE until the latest head's required CI checks are green, review is recorded on PR, and owner's runtime is verified. No live activation or public deployment. Unresolved: complete image supply-chain hardening, authentication, immutable audit and comprehensive production security are future gates. No independent human approval is claimed.
