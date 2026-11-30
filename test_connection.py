#!/usr/bin/env python3
"""
Testiyhteys Rohde & Schwarz RTB2004 -oskilloskoopille.
Tarkistaa USB-tilan (USBTMC, VCP tai MTP) ja testaa SCPI-viestinnän (*IDN?).
"""

import sys
import glob
import subprocess

def check_usb_devices():
    print("=" * 60)
    print("1. Tarkistetaan kytketyt USB-laitteet...")
    res = subprocess.run(["lsusb"], capture_output=True, text=True)
    scope_found = False
    for line in res.stdout.splitlines():
        if "0aad" in line.lower() or "rohde" in line.lower():
            print(f"   LÖYTYI: {line}")
            scope_found = True
    if not scope_found:
        print("   VAROITUS: Rohde & Schwarz -laitetta ei havaittu lsusb-listauksessa!")
        print("   Tarkista, että USB-kaapeli on kiinni oskilloskoopin takapaneelin Device-portissa.")
    return scope_found

def check_usbtmc_device():
    print("\n" + "=" * 60)
    print("2. Tarkistetaan Linuxin /dev/usbtmc* -laite...")
    tmc_devs = glob.glob("/dev/usbtmc*")
    if not tmc_devs:
        print("   Ei havaittu /dev/usbtmc* -laitetiedostoja.")
        return False
    
    print(f"   Löytyi laitetiedosto: {tmc_devs}")
    for dev in tmc_devs:
        try:
            with open(dev, "r+b", buffering=0) as f:
                f.write(b"*IDN?\n")
                import time
                time.sleep(0.05)
                resp = f.read(1024).decode("utf-8", errors="ignore").strip()
                print(f"   ==> ONNISTUI (/dev/usbtmc): {resp}")
                return True
        except PermissionError:
            print(f"   HUOMIO: Laitetiedosto {dev} löytyy, mutta käyttöoikeus evätty (Permission denied)!")
            print(f"   Linux asetti laitteelle oletuksena vain root-käyttöoikeudet.")
            return "permission_denied"
        except Exception as e:
            print(f"   Virhe laitteessa {dev}: {e}")
    return False

def check_vcp():
    print("\n" + "=" * 60)
    print("3. Tarkistetaan virtuaaliset sarjaportit (USB VCP -tila)...")
    ports = glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*")
    if not ports:
        print("   Ei havaittu /dev/ttyACM* tai /dev/ttyUSB* laitteita.")
        return False
    
    print(f"   Löytyi portit: {ports}")
    try:
        import serial
        for p in ports:
            print(f"   Kokeillaan porttia {p}...")
            try:
                with serial.Serial(p, 115200, timeout=2) as ser:
                    ser.reset_input_buffer()
                    ser.reset_output_buffer()
                    ser.write(b"*IDN?\n")
                    resp = ser.readline().decode("utf-8", errors="ignore").strip()
                    if resp:
                        print(f"   ==> ONNISTUI (VCP): Vastasi portissa {p}: {resp}")
                        return True
            except Exception as e:
                print(f"   Virhe portissa {p}: {e}")
    except ImportError:
        print("   pyserial ei ole asennettu.")
    return False

def check_pyvisa():
    print("\n" + "=" * 60)
    print("4. Tarkistetaan PyVISA / USBTMC -tila...")
    try:
        import pyvisa
        rm = pyvisa.ResourceManager("@py")
        resources = rm.list_resources()
        print("   Havaitut VISA-resurssit:")
        visa_ok = False
        for r in resources:
            if "0x0AAD" in r or "0x0aad" in r or "USB" in r:
                print(f"   * {r}")
                try:
                    inst = rm.open_resource(r)
                    inst.timeout = 3000
                    idn = inst.query("*IDN?")
                    inst.close()
                    print(f"   ==> ONNISTUI (USBTMC): {idn.strip()}")
                    visa_ok = True
                except Exception as e:
                    print(f"   Virhe kyselyssä {r}: {e}")
        if not visa_ok:
            print("   Ei toimivia suoria USBTMC-resursseja (USB0::...).")
        rm.close()
        return visa_ok
    except Exception as e:
        print(f"   PyVISA-tarkistusvirhe: {e}")
        return False

def main():
    print("ROHDE & SCHWARZ RTB2004 - YHTEYDEN TESTAUS")
    scope_usb = check_usb_devices()
    tmc_ok = check_usbtmc_device()
    vcp_ok = check_vcp()
    visa_ok = check_pyvisa()

    print("\n" + "=" * 60)
    print("YHTEENVETO:")
    if tmc_ok is True or vcp_ok or visa_ok:
        print("Yhteys oskilloskooppiin toimii! Voit ajaa mittausskriptejä.")
    elif tmc_ok == "permission_denied":
        print("Oskilloskooppi on USB TMC -tilassa ja /dev/usbtmc0 on luotu,")
        print("mutta Linux vaatii käyttöoikeuden (udev-sääntö).")
        print("\nRatkaisut:")
        print("Vaihtoehto 1 (Suositus USB TMC:lle): Aja terminaalissa komento käyttöoikeuksien avaamiseksi:")
        print("  echo 'SUBSYSTEM==\"usbmisc\", KERNEL==\"usbtmc*\", MODE=\"0666\", GROUP=\"plugdev\"' | sudo tee /etc/udev/rules.d/99-usbtmc.rules && sudo udevadm control --reload-rules && sudo udevadm trigger")
        print("\nVaihtoehto 2 (Ei vaadi sudoa): Vaihda oskilloskoopista tilaksi 'USB VCP'")
        print("  (Setup -> Interface -> USB -> Parameter -> USB VCP)")
        print("  Tällöin laite näkyy sarjaporttina /dev/ttyACM0, johon käyttäjälläsi on jo valmiit oikeudet.")
    else:
        print("Oskilloskooppi on kytketty, mutta se on todennäköisesti 'MTP'-tilassa.")
        print("\nOHJE ASETUSTEN MUUTTAMISEEN OSKILLOSKOOPISTA:")
        print("1. Paina oskilloskoopin etupaneelista [SETUP]-näppäintä (tai kosketa näytön oikean yläkulman liityntäkuvaketta).")
        print("2. Valitse kosketusnäytöltä: [Interface] -> [USB] -> [Parameter].")
        print("3. Vaihda tilaksi joko:")
        print("   - 'USB TMC' (suositeltu VISA/USBTMC-ohjaukseen)")
        print("   - 'USB VCP' (virtuaalinen sarjaportti /dev/ttyACM0)")
        print("4. Aja tämä testi uudelleen: ./run.sh test")

if __name__ == "__main__":
    main()
