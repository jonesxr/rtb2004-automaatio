#!/usr/bin/env python3
"""
Rohde & Schwarz RTB2004 -ohjainluokka ja automaatiokirjasto.
Tukee sekä USBTMC/VISA- että USB-VCP (virtuaalisarjaporta) -yhteyksiä.
"""

import time
import glob
import struct
import numpy as np
import matplotlib.pyplot as plt

try:
    import pyvisa
except ImportError:
    pyvisa = None

try:
    import serial
except ImportError:
    serial = None


def parse_ieee_block(data_bytes):
    """Parsii standardin IEEE 488.2 binääriblokin (#<N><len><data>)."""
    if not data_bytes or not data_bytes.startswith(b'#'):
        return data_bytes
    num_digits = int(chr(data_bytes[1]))
    length = int(data_bytes[2:2 + num_digits].decode('ascii'))
    start = 2 + num_digits
    return data_bytes[start:start + length]


class RTB2004:
    def __init__(self, resource=None):
        self.backend = None
        self.scope = None
        self.rm = None
        self.connect(resource)

    def connect(self, resource=None):
        """Etsii ja yhdistää oskilloskooppiin."""
        # 1. Jos resurssi on annettu eksplisiittisesti
        if resource:
            if resource.startswith("/dev/usbtmc"):
                self._connect_usbtmc_file(resource)
            elif resource.startswith("/dev/tty"):
                self._connect_serial(resource)
            else:
                self._connect_visa(resource)
            return

        # 2. Yritetään suoraa /dev/usbtmc* -laitetiedostoa
        tmc_devs = glob.glob("/dev/usbtmc*")
        for dev in tmc_devs:
            try:
                self._connect_usbtmc_file(dev)
                return
            except Exception:
                pass

        # 3. Yritetään VISA-resursseja (USBTMC)
        if pyvisa:
            try:
                self.rm = pyvisa.ResourceManager("@py")
                resources = self.rm.list_resources()
                for r in resources:
                    if "0x0AAD" in r or "0x0aad" in r:
                        print(f"Löytyi R&S RTB2004 VISA-resurssi: {r}")
                        self._connect_visa(r)
                        return
            except Exception as e:
                print(f"VISA-haku: {e}")

        # 3. Yritetään sarjaportteja (USB VCP)
        if serial:
            ports = glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*")
            for p in ports:
                print(f"Testataan sarjaportti {p}...")
                try:
                    s = serial.Serial(p, 115200, timeout=1)
                    s.write(b"*IDN?\n")
                    resp = s.readline().decode('utf-8', errors='ignore').strip()
                    s.close()
                    if "RTB" in resp or "Rohde" in resp:
                        print(f"Löytyi R&S RTB2004 portista {p}")
                        self._connect_serial(p)
                        return
                except Exception:
                    continue

        raise ConnectionError(
            "Oskilloskooppia ei löytynyt!\n"
            "Varmista, että oskilloskoopin USB-tila on 'USB TMC' tai 'USB VCP' "
            "(Setup -> Interface -> USB -> Parameter)."
        )

    def _connect_usbtmc_file(self, dev_path):
        self.scope = open(dev_path, "r+b", buffering=0)
        self.backend = "usbtmc_file"
        print(f"Yhdistetty suoraan USBTMC-laitteeseen {dev_path}: {self.get_id()}")

    def _connect_visa(self, res_name):
        if not self.rm:
            self.rm = pyvisa.ResourceManager("@py")
        self.scope = self.rm.open_resource(res_name)
        self.scope.timeout = 5000
        self.backend = "visa"
        print(f"Yhdistetty VISA-laitteeseen: {self.get_id()}")

    def _connect_serial(self, port):
        self.scope = serial.Serial(port, 115200, timeout=5)
        self.backend = "serial"
        print(f"Yhdistetty sarjaporttiin {port}: {self.get_id()}")

    def write(self, cmd):
        """Lähettää SCPI-komennon oskilloskoopille."""
        if self.backend == "visa":
            self.scope.write(cmd)
        elif self.backend == "usbtmc_file":
            cmd_bytes = (cmd.strip() + "\n").encode("utf-8")
            self.scope.write(cmd_bytes)
            time.sleep(0.01)
        elif self.backend == "serial":
            cmd_str = cmd.strip() + "\n"
            self.scope.write(cmd_str.encode("utf-8"))
            time.sleep(0.02)

    def query(self, cmd):
        """Lähettää SCPI-kyselyn ja palauttaa merkkijonon."""
        if self.backend == "visa":
            return self.scope.query(cmd).strip()
        elif self.backend == "usbtmc_file":
            cmd_bytes = (cmd.strip() + "\n").encode("utf-8")
            self.scope.write(cmd_bytes)
            time.sleep(0.02)
            resp = self.scope.read(4096)
            return resp.decode("utf-8", errors="ignore").strip()
        elif self.backend == "serial":
            self.scope.reset_input_buffer()
            cmd_str = cmd.strip() + "\n"
            self.scope.write(cmd_str.encode("utf-8"))
            resp = self.scope.readline().decode("utf-8", errors="ignore").strip()
            return resp

    def query_binary(self, cmd):
        """Lukee binäärilohkon (esim. kuvakaappaus tai käyrädata)."""
        if self.backend == "visa":
            self.scope.write(cmd)
            raw = self.scope.read_raw()
            return parse_ieee_block(raw)
        elif self.backend == "usbtmc_file":
            cmd_bytes = (cmd.strip() + "\n").encode("utf-8")
            self.scope.write(cmd_bytes)
            time.sleep(0.05)
            # Luetaan alku (#<N><len>)
            header = self.scope.read(2)
            if header.startswith(b'#'):
                num_digits = int(chr(header[1]))
                len_bytes = self.scope.read(num_digits)
                data_len = int(len_bytes.decode('ascii'))
                data = bytearray()
                while len(data) < data_len:
                    chunk = self.scope.read(min(32768, data_len - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                # Syödään mahdollinen perässä tuleva rivinvaihto
                self.scope.read(1)
                return bytes(data)
            else:
                return header + self.scope.read(65536)
        elif self.backend == "serial":
            self.scope.reset_input_buffer()
            self.scope.write((cmd.strip() + "\n").encode("utf-8"))
            header = self.scope.read(2)
            if header.startswith(b'#'):
                num_digits = int(chr(header[1]))
                len_bytes = self.scope.read(num_digits)
                data_len = int(len_bytes.decode('ascii'))
                data = bytearray()
                while len(data) < data_len:
                    chunk = self.scope.read(min(4096, data_len - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                # Syödään mahdollinen perässä tuleva \n
                self.scope.read(1)
                return bytes(data)
            else:
                rest = self.scope.readline()
                return header + rest

    def get_id(self):
        """Palauttaa *IDN? -tunnistetiedon."""
        return self.query("*IDN?")

    def reset(self):
        """Palauttaa oskilloskoopin tehdasasetuksiin (*RST)."""
        self.write("*RST")
        time.sleep(1)

    def run(self):
        """Käynnistää jatkuvan mittauksen (:RUN)."""
        self.write(":RUN")

    def stop(self):
        """Pysäyttää mittauksen (:STOP)."""
        self.write(":STOP")

    def single(self):
        """Tekee yksittäisen mittauksen (:SINGle)."""
        self.write(":SINGle")

    def wait_complete(self):
        """Odottaa, että komento on valmistunut (*OPC?)."""
        return self.query("*OPC?")

    def configure_channel(self, channel=1, scale=None, offset=None, state=True, coupling=None):
        """
        Konfiguroi kanavan (1-4).
        scale: V/div (esim. 0.5 = 500 mV/div)
        offset: V
        coupling: 'AC' tai 'DC'
        """
        ch_str = f"CHAN{channel}"
        self.write(f":{ch_str}:STAT {'ON' if state else 'OFF'}")
        if scale is not None:
            self.write(f":{ch_str}:SCAL {scale}")
        if offset is not None:
            self.write(f":{ch_str}:OFFS {offset}")
        if coupling is not None:
            self.write(f":{ch_str}:COUP {coupling.upper()}")

    def configure_timebase(self, scale=None, position=None):
        """
        Konfiguroi aika-akselin.
        scale: s/div (esim. 1e-3 = 1 ms/div)
        position: viive sekunneissa
        """
        if scale is not None:
            self.write(f":TIM:SCAL {scale}")
        if position is not None:
            self.write(f":TIM:POS {position}")

    def configure_trigger(self, source="CHAN1", mode="AUTO", level=0.0, slope="POS"):
        """
        Konfiguroi liipaisimen (Edge).
        slope: 'POS' (nouseva) tai 'NEG' (laskeva)
        mode: 'AUTO' tai 'NORM'
        """
        self.write(f":TRIG:A:MODE {mode}")
        self.write(f":TRIG:A:SOUR {source}")
        self.write(f":TRIG:A:TYPE EDGE")
        self.write(f":TRIG:A:EDGE:SLOP {slope}")
        self.write(f":TRIG:A:LEV {level}")

    def measure(self, slot=1, channel=1, meas_type="PEAK"):
        """
        Tekee automaattimittauksen.
        meas_type vaihtoehtoja:
        - PEAK (huippu-huippu Vpp)
        - FREQ (taajuus)
        - PER (jaksonaika)
        - RMS (RMS-jännite)
        - MEAN (keskiarvo)
        - HIGH (ylätaso)
        - LOW (alataso)
        - AMPL (amplitudi)
        """
        self.write(f":MEAS{slot}:SOUR CH{channel}")
        self.write(f":MEAS{slot}:MAIN {meas_type}")
        self.write(f":MEAS{slot}:STAT ON")
        time.sleep(0.1)
        res = self.query(f":MEAS{slot}:RES?")
        try:
            return float(res)
        except ValueError:
            return res

    def get_screenshot(self, filepath="screenshot.png"):
        """Ottaa kuvakaappauksen oskilloskoopin näytöstä ja tallentaa sen tiedostoon."""
        self.write(":HCOP:FORM PNG")
        data = self.query_binary(":HCOP:DATA?")
        if not data:
            raise RuntimeError("Kuvakaappausdatan haku epäonnistui!")
        with open(filepath, "wb") as f:
            f.write(data)
        print(f"Kuvakaappaus tallennettu: {filepath}")
        return filepath

    def get_waveform(self, channel=1, save_csv=None, save_plot=None):
        """
        Lukee raakadatan annetulta kanavalta ja palauttaa (time_array, voltage_array).
        Haluttaessa tallentaa CSV- tai PNG-kuvaajaan.
        """
        # Asetetaan binäärimuoto (32-bit float, MSBF)
        self.write(":FORM REAL,32")
        self.write(":FORM:BORD MSBF")

        # Luetaan otsaketiedot: XStart, XStop, RecordLength, PointsPerSample
        head = self.query(f":CHAN{channel}:DATA:HEAD?")
        parts = [p.strip() for p in head.split(",")]
        if len(parts) >= 3:
            x_start = float(parts[0])
            x_stop = float(parts[1])
            samples = int(parts[2])
        else:
            raise RuntimeError(f"Virheellinen otsakedata: {head}")

        # Haetaan binääriset näytteet
        data_block = self.query_binary(f":CHAN{channel}:DATA?")
        voltages = np.frombuffer(data_block, dtype=">f4")
        times = np.linspace(x_start, x_stop, len(voltages))

        if save_csv:
            matrix = np.column_stack((times, voltages))
            np.savetxt(save_csv, matrix, delimiter=",", header="Time_s,Voltage_V", comments="")
            print(f"Käyrädata tallennettu CSV-tiedostoon: {save_csv}")

        if save_plot:
            plt.figure(figsize=(10, 5))
            plt.plot(times * 1e3, voltages, label=f"CH{channel}")
            plt.title(f"RTB2004 - Kanava {channel} mittauskäyrä")
            plt.xlabel("Aika (ms)")
            plt.ylabel("Jännite (V)")
            plt.grid(True)
            plt.legend()
            plt.tight_layout()
            plt.savefig(save_plot)
            plt.close()
            print(f"Käyräkuvaaja tallennettu: {save_plot}")

        return times, voltages

    def close(self):
        """Sulkee yhteyden."""
        if self.backend == "visa" and self.scope:
            self.scope.close()
        elif self.backend == "usbtmc_file" and self.scope:
            self.scope.close()
        elif self.backend == "serial" and self.scope:
            self.scope.close()
        if self.rm:
            self.rm.close()
        print("Yhteys suljettu.")
