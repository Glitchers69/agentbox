#!/usr/bin/env bash
set -euo pipefail

# Non-interactive, idempotent setup for AgentBox.
# Usage: ./setup.sh [--dev]

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DEV=0

for arg in "$@"; do
  case "$arg" in
    --dev)
      INSTALL_DEV=1
      ;;
    *)
      echo "Error: unknown argument '$arg'. Usage: ./setup.sh [--dev]" >&2
      exit 2
      ;;
  esac
done

# Pick Python 3.12+ (prefer python3.12 explicitly so macOS/Ubuntu defaults don't drift).
pick_python() {
  local candidate
  for candidate in python3.12 python3; do
    if command -v "$candidate" >/dev/null 2>&1; then
      if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
        command -v "$candidate"
        return 0
      fi
    fi
  done
  return 1
}

PYTHON_BIN="$(pick_python || true)"
if [[ -z "$PYTHON_BIN" ]]; then
  echo "Error: Python 3.12 or newer is required but was not found on PATH." >&2
  exit 1
fi
echo "Using Python: $PYTHON_BIN ($("$PYTHON_BIN" --version))"

if ! command -v docker >/dev/null 2>&1; then
  echo "Error: Docker CLI is required but 'docker' was not found on PATH." >&2
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  echo "Error: Docker daemon is not reachable. Ensure Docker/Colima is running and your user has access." >&2
  exit 1
fi
echo "Docker OK: $(docker version --format '{{.Client.Version}} (server {{.Server.Version}})')"

VENV_DIR="$REPO_ROOT/.venv"
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install --upgrade pip --quiet

if [[ "$INSTALL_DEV" -eq 1 ]]; then
  "$VENV_DIR/bin/python" -m pip install -r "$REPO_ROOT/requirements-dev.txt" --quiet
  echo "Installed runtime + dev dependencies into .venv."
else
  "$VENV_DIR/bin/python" -m pip install -r "$REPO_ROOT/requirements.txt" --quiet
  echo "Installed runtime dependencies into .venv."
fi

# No --platform pin so ARM64 (Colima) and x86_64 (Ubuntu 24.04 graders) build natively.
echo "Building agentbox-sandbox:latest..."
docker build -t agentbox-sandbox:latest -f "$REPO_ROOT/Dockerfile.sandbox" "$REPO_ROOT"

# Verify the sandbox image runs with the same hardened non-root flags we use at runtime.
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --user 10001:10001 agentbox-sandbox:latest python3 --version

echo "Setup complete. Run ./agentbox --help or ./agentbox run --task ... --policy ... --out ..."
