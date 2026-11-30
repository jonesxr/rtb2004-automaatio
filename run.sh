#!/bin/bash
# Komentotiedosto RTB2004-työkaluille (tukee sekä uutta CLI:tä että vanhoja pikakomentoja)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="$SCRIPT_DIR/venv/bin/python3"

if [ ! -f "$VENV_PYTHON" ]; then
    echo "Luodaan virtuaaliympäristö..."
    python3 -m venv "$SCRIPT_DIR/venv"
    "$SCRIPT_DIR/venv/bin/pip" install -r "$SCRIPT_DIR/requirements.txt"
fi

case "$1" in
    test)
        "$VENV_PYTHON" "$SCRIPT_DIR/test_connection.py"
        ;;
    screenshot)
        "$VENV_PYTHON" "$SCRIPT_DIR/rtb_cli.py" shot "${@:2}"
        ;;
    waveform)
        "$VENV_PYTHON" "$SCRIPT_DIR/rtb_cli.py" capture "${@:2}"
        ;;
    status|auto|run|stop|single|ch|time|trig|measure|shot|capture|report|preset|shell)
        "$VENV_PYTHON" "$SCRIPT_DIR/rtb_cli.py" "$@"
        ;;
    *)
        if [ -n "$1" ] && [ -f "$1" ]; then
            "$VENV_PYTHON" "$1" "${@:2}"
        else
            "$VENV_PYTHON" "$SCRIPT_DIR/rtb_cli.py" --help
        fi
        ;;
esac
