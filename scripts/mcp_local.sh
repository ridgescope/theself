#!/bin/bash
# Point Claude Code, in one directory, at the MCP server of the local environment.
#
#   ./scripts/mcp_local.sh <directory> [email]
#
# The email is the user of the local copy the access is issued for: the argument, or else
# THESELF_EMAIL (from the environment or from .env.local at the root of the repository).
#
# Sessions opened in <directory> then work with the local copy (http://localhost:20001/mcp); the
# entry is made at local scope under the name `theself`, so in that directory it overrides the
# one at user scope, which may point to another instance. Sessions anywhere else are not affected.
#
# Each run revokes the access of the previous run and issues a
# new one: every space of the user, read, write and delete (it is a copy; let the agent try
# everything). The local environment must be running (./scripts/dev.sh start).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# What the environment says wins over .env.local
FROM_ENVIRONMENT="${THESELF_EMAIL:-}"
# shellcheck disable=SC1091  # the developer's own settings, not in the repository
[ -f "$ROOT/.env.local" ] && . "$ROOT/.env.local"

DIR="${1:?usage: $0 <directory> [email]}"
EMAIL="${2:-${FROM_ENVIRONMENT:-${THESELF_EMAIL:-}}}"
[ -n "$EMAIL" ] || { echo "whose access? pass the email, or set THESELF_EMAIL (see .env.local.example)" >&2; exit 1; }
NAME="Claude Code (local test)"
ADDRESS="http://localhost:20001"

[ -d "$DIR" ] || { echo "no such directory: $DIR" >&2; exit 1; }
curl -fs -m 5 -o /dev/null "$ADDRESS/api/v1/health" || { echo "the local backend does not answer; run ./scripts/dev.sh start" >&2; exit 1; }

# What it says about a failure is shown: that is the only way to learn why no access was issued
agents() { (cd "$ROOT/apps/web/backend" && uv run python -m theself.agents "$@"); }

# the access of an earlier run
EARLIER="$(agents list --user "$EMAIL")" || { echo "could not list the accesses of $EMAIL (is it a user of the local copy?)" >&2; exit 1; }
echo "$EARLIER" | awk -v name="$NAME" '$2 == "active" && substr($0, length($0) - length(name) - 1) == "  " name { print $1 }' | while read -r id; do
    agents revoke --id "$id"
done

TOKEN="$(agents create --user "$EMAIL" --name "$NAME" --can-delete)" || TOKEN=""
[ -n "$TOKEN" ] || { echo "no access was issued (is $EMAIL a user of the local copy?)" >&2; exit 1; }

cd "$DIR"
claude mcp remove --scope local theself >/dev/null 2>&1 || true
claude mcp add --transport http --scope local theself "$ADDRESS/mcp" --header "Authorization: Bearer $TOKEN" >/dev/null
echo "Sessions in $(pwd) now use the local copy:"
claude mcp list 2>/dev/null | grep '^theself'
