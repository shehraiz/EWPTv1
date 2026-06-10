#!/usr/bin/env bash
# run.sh — One command: checks deps, runs tests, starts the server, opens browser.
# Usage: ./run.sh [--test] [--no-open]

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

COLOUR_GREEN='\033[0;32m'
COLOUR_RED='\033[0;31m'
COLOUR_YELLOW='\033[0;33m'
COLOUR_RESET='\033[0m'

RUN_TESTS=false
OPEN_BROWSER=true
PORT=8732

for arg in "$@"; do
    case $arg in
        --test) RUN_TESTS=true ;;
        --no-open) OPEN_BROWSER=false ;;
        --port=*) PORT="${arg#*=}" ;;
    esac
done

echo -e "${COLOUR_RED}EWPT — Electronic Warfare Planning Tool${COLOUR_RESET}"
echo ""

# Check dependencies
echo -e "${COLOUR_YELLOW}Checking dependencies...${COLOUR_RESET}"
if ! command -v python3 &>/dev/null; then
    echo -e "${COLOUR_RED}python3 not found. Python 3.10+ required.${COLOUR_RESET}"
    exit 1
fi

if ! python3 -c "import numpy" 2>/dev/null; then
    echo -e "${COLOUR_YELLOW}numpy not found. Installing...${COLOUR_RESET}"
    pip3 install numpy
fi

echo -e "${COLOUR_GREEN}Dependencies OK.${COLOUR_RESET}"
echo ""

# Run tests if requested
if [ "$RUN_TESTS" = true ]; then
    echo -e "${COLOUR_YELLOW}Running test suite...${COLOUR_RESET}"
    python3 test_ewpt.py || {
        echo -e "${COLOUR_RED}Tests failed! Fix before deploying.${COLOUR_RESET}"
        exit 1
    }
    echo ""
fi

# Run reference scenarios
echo -e "${COLOUR_YELLOW}Running reference scenarios...${COLOUR_RESET}"
python3 scenario_reference.py || true
echo ""

# Start server
echo -e "${COLOUR_GREEN}Starting EWPT server on port ${PORT}...${COLOUR_RESET}"
echo -e "  COP UI:  ${COLOUR_GREEN}http://127.0.0.1:${PORT}/${COLOUR_RESET}"
echo -e "  API:     ${COLOUR_GREEN}http://127.0.0.1:${PORT}/api/radios${COLOUR_RESET}"
echo ""

if [ "$OPEN_BROWSER" = true ]; then
    (sleep 1 && python3 -m webbrowser "http://127.0.0.1:${PORT}/") &
fi

python3 server.py --port "$PORT" 2>/dev/null || python3 server.py
