#!/usr/bin/env bash
#
# Run the test suite.
#
# The tests use the pytest-homeassistant plugin, which Home Assistant core
# publishes from packages/pytest-homeassistant. A core dev container already
# has it installed. Elsewhere, install the release matching the installed
# Home Assistant version (see requirements_test.txt).
#
# Usage:
#   scripts/run-tests.sh                        # everything
#   scripts/run-tests.sh tests/test_init.py     # one file
#   scripts/run-tests.sh -k device_registry     # any pytest arguments
#
# Override the interpreter with PYTHON.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${PYTHON:-python3}"

if ! "$PYTHON" -c 'import homeassistant' 2>/dev/null; then
    echo "error: homeassistant is not importable by '$PYTHON'." >&2
    echo "Run this inside the dev container, or set PYTHON to an interpreter" >&2
    echo "that has Home Assistant installed." >&2
    exit 1
fi

if ! "$PYTHON" -c 'import pytest_homeassistant' 2>/dev/null; then
    echo "error: pytest-homeassistant is not importable by '$PYTHON'." >&2
    echo "Install the release matching your Home Assistant version:" >&2
    echo "  pip install pytest-homeassistant==<home assistant version>" >&2
    exit 1
fi

if "$PYTHON" -c 'import pytest_homeassistant_custom_component' 2>/dev/null; then
    echo "error: pytest-homeassistant-custom-component is also installed." >&2
    echo "It supplies fixtures that overlap pytest-homeassistant; uninstall it." >&2
    exit 1
fi

cd "$REPO_ROOT"
exec "$PYTHON" -m pytest "$@"
