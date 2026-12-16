# AutoTrader AI

Private, personal-use autonomous trading research platform. M1 is a paper-only foundation, not a working trading bot. The configured AUD 50 is not a funded balance. No market feeds, order execution, learning or real broker access exist yet. Never expose the development service to the internet.

## Quick start (Windows PowerShell; Python 3.12/3.13, Node 22.12+ (22 LTS), Git)

From repository root, backend terminal:

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements-dev.lock
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

If only Python 3.13 is installed, substitute `py -3.13`. Use a second terminal at root:

```powershell
cd frontend
npm ci
npm run dev
```

Open http://127.0.0.1:5173. API docs: http://127.0.0.1:8000/docs. SQLite is a local development fallback only.

## PostgreSQL via Docker Compose (alternative)

Copy `.env.example` to `.env`, replace the password with a random URL-safe password (letters/digits; never commit it), then `docker compose up --build -d`. Open the same local dashboard address. Stop with `docker compose down`; do not delete the database volume unless intended. Requires Docker already available at no additional cost. Ports are loopback-only; the database is not published.

## Tests

Backend: `cd backend`, then activate the virtual environment or use its Python executable: `python -m pytest`, `ruff check .`, `mypy app`. Frontend: `cd frontend`, then `npm test` and `npm run build`. CI also exercises Compose. Dependencies are locked with integrity hashes. CI and Docker install from the committed lockfiles. Regenerate backend lockfiles with `uv pip compile pyproject.toml --universal --generate-hashes -o requirements.lock` and `uv pip compile pyproject.toml --extra dev --universal --generate-hashes -o requirements-dev.lock`; use `npm install` to refresh the frontend lockfile only during reviewed dependency changes. Run `npm audit --audit-level=low` after frontend dependency changes.

## Documentation

- [Requirements](docs/requirements/M0.md)
- [Architecture and decisions](docs/architecture/M0.md)
- [Development protocol](CONTRIBUTING.md)
- [Milestone tracker](docs/milestones/PROGRESS.md)
- [Development log](docs/DEVELOPMENT_LOG.md)
- [Security policy](SECURITY.md)

No software licence is granted; keep this repository private.
