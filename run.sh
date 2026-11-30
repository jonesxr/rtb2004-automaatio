#!/bin/bash
# Helppokäyttöinen komentotiedosto RTB2004 -skripteille

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="$SCRIPT_DIR/venv/bin/python3"

if [ ! -f "$VENV_PYTHON" ]; then
    echo "Luodaan virtuaaliympäristö..."
    python3 -m venv "$SCRIPT_DIR/venv"
    "$SCRIPT_DIR/venv/bin/pip" install pyvisa pyvisa-py pyserial pyusb RsInstrument numpy matplotlib psutil zeroconf
fi

case "$1" in
    test)
        "$VENV_PYTHON" "$SCRIPT_DIR/test_connection.py"
        ;;
    screenshot)
        "$VENV_PYTHON" "$SCRIPT_DIR/take_screenshot.py"
        ;;
    measure)
        "$VENV_PYTHON" "$SCRIPT_DIR/measure_signals.py"
        ;;
    waveform)
        "$VENV_PYTHON" "$SCRIPT_DIR/capture_waveform.py"
        ;;
    *)
        if [ -n "$1" ] && [ -f "$1" ]; then
            "$VENV_PYTHON" "$1" "${@:2}"
        else
            echo "Käyttö:"
            echo "  ./run.sh test        - Testaa yhteys oskilloskooppiin"
            echo "  ./run.sh screenshot  - Ota kuvakaappaus ruudulta"
            echo "  ./run.sh measure     - Lue taajuus, Vpp, RMS jne."
            echo "  ./run.sh waveform    - Tallenna ja piirrä aaltomuoto (CSV + PNG)"
            echo "  ./run.sh <skripti>   - Aja oma Python-skripti virtuaaliympäristössä"
        fi
        ;;
esac
