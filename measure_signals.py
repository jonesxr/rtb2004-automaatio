#!/usr/bin/env python3
"""
Mittaa automaattisesti kanavan 1 (tai useamman) perussuureet:
- Taajuus (Freq)
- Huippu-huippu (Vpp)
- RMS-jännite (Vrms)
- Amplitudi (Ampl)
"""

import time
from scope_controller import RTB2004

def main():
    scope = RTB2004()
    print("=" * 50)
    print("Oskilloskooppi:", scope.get_id())
    print("=" * 50)

    # Mittaukset kanavalta 1
    channel = 1
    print(f"\nSuoritetaan mittaukset kanavalta CH{channel}...")
    
    vpp = scope.measure(slot=1, channel=channel, meas_type="PEAK")
    freq = scope.measure(slot=2, channel=channel, meas_type="FREQ")
    vrms = scope.measure(slot=3, channel=channel, meas_type="RMS")
    ampl = scope.measure(slot=4, channel=channel, meas_type="AMPL")

    print("\nTULOKSET:")
    print(f"  Vpp (Huippu-huippu): {vpp} V" if isinstance(vpp, (int, float)) else f"  Vpp: {vpp}")
    print(f"  Taajuus:             {freq} Hz" if isinstance(freq, (int, float)) else f"  Taajuus: {freq}")
    print(f"  Vrms:                {vrms} V" if isinstance(vrms, (int, float)) else f"  Vrms: {vrms}")
    print(f"  Amplitudi:           {ampl} V" if isinstance(ampl, (int, float)) else f"  Amplitudi: {ampl}")
    print("=" * 50)

    scope.close()

if __name__ == "__main__":
    main()
