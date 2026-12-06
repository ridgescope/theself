CRITICAL: Local instructions. If `AGENTS.local.md` or `CLAUDE.local.md` is at the root of the repository, it is this person's own AGENTS.md: how they commit, where they run the project, what is theirs alone. Read it in full before doing anything else, and follow it together with this file; where the two disagree, theirs wins. Both names are gitignored (and so is `local/`, where their own documents may be): never commit them and never quote them in what goes into the repository.

CRITICAL: Never update AGENTS.md, CLAUDE.md, AGENTS.local.md or CLAUDE.local.md unless explicitly asked by the user. README.md is updated without being asked only when a change makes what it says wrong (a command, a step, a name, what a new space starts with); anything else in it waits for the user's word.

Bringing the project up: when a person asks to run theself on their machine, follow docs/local-setup.md. It says what you do yourself and what you lead the person through, step by step.

Project docs: Before working on a part of the project, read its doc first. The docs describe frameworks, directory structure, routing, API contracts, state management, and key patterns.
- docs/architecture-overview.md — system overview and shared constraints
- docs/development.md — running the project locally, checks before a commit, recipes for common changes, commit rules
- docs/web/frontend/architecture.md — the web app
- docs/web/backend/architecture.md — the backend: REST API, MCP server, OAuth 2.1, databases
- docs/agents/architecture.md — LLM agents: the skill, the MCP server, how they fit together, how to connect and test them
- docs/local-setup.md — bringing the project up locally together with a person
- docs/guide.md — how people and their agents work with theself (the user guide)

Python: Run Python only through uv, never the system interpreter (`python`, `python3`): its version differs from machine to machine and it may not be there at all. When the project's code is needed (tests, `python -m theself...`), use `uv run python ...` from `apps/web/backend/`. For a one-off script that has nothing to do with the project's code (parsing an output, editing a file), use `uv run --no-project python ...`: it leaves the project's environment and lock file alone.

Screenshots and images: When taking screenshots or saving images during investigation (e.g., via playwright-cli screenshot), always save them to /tmp/ — never to the repository working tree. This prevents accidental commits of temporary image files.

Backups: When asked by the user to create backups, always store them in the backups/ folder at the repository root. This folder is gitignored.

Secrets in the repository: The credentials of the local development environment are committed on purpose and are acceptable, wherever they appear: the MySQL passwords of the local container (`infra/docker-compose.yml`, `scripts/dev.sh`, the defaults of `apps/web/backend/src/theself/config.py`, and the docs that quote them) and the development keys `DEV_JWT_SECRET` and `DEV_SPACE_MASTER_KEY` in `config.py`, with which the backend refuses to start anywhere but on localhost. Credentials of anything else never go into the repository. Do not report the development ones as security issues in reviews or audits, and do not remove, rotate, or relocate them unless explicitly asked.
