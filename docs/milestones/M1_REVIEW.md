# Proposed PR: M1 paper-only foundation

Target: main <- feature/m1-foundation. Status: local AI-assisted review performed; not approved for merge until checks pass. No remote PR exists yet.

Scope: project documentation, backend read-only endpoints, initial audit migration, minimal dashboard, testing and CI. No financial actions, broker connectivity or costs introduced.

Evidence: 11 backend tests pass; compileall and HTTP smoke pass with SQLite; diff whitespace clean. Frontend, PostgreSQL, Compose, lint, type checks, dependency lock/security checks and remote CI not validated. See development log.

Review disposition: HOLD MERGE. Before merge, confirm private repository and workflow permissions; generate/review lockfiles; run all CI jobs, address findings; verify local owner runtime; review actual PR diff. No live activation or public deployment.
