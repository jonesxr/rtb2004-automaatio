#!/usr/bin/env python3
"""
Kaappaa kanavan 1 aaltomuodon (waveform), tallentaa CSV-tiedostoksi ja piirtää kuvaajan.
"""

import os
from datetime import datetime
from scope_controller import RTB2004

def main():
    scope = RTB2004()
    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(script_dir, "data")
    os.makedirs(output_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_file = os.path.join(output_dir, f"waveform_ch1_{stamp}.csv")
    plot_file = os.path.join(output_dir, f"waveform_ch1_{stamp}.png")

    print("Haetaan mittauskäyrä CH1...")
    times, volts = scope.get_waveform(channel=1, save_csv=csv_file, save_plot=plot_file)
    print(f"Haettu {len(volts)} näytettä väliltä {times[0]*1e3:.3f} ms ... {times[-1]*1e3:.3f} ms")
    scope.close()

if __name__ == "__main__":
    main()
