#!/usr/bin/env python3
"""
Hakee oskilloskoopin ruudunkaappauksen ja tallentaa sen päivämäärällä varustettuna.
"""

import os
from datetime import datetime
from scope_controller import RTB2004

def main():
    scope = RTB2004()
    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.join(script_dir, "screenshots")
    os.makedirs(output_dir, exist_ok=True)
    filename = os.path.join(output_dir, f"scope_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
    scope.get_screenshot(filename)
    scope.close()

if __name__ == "__main__":
    main()
