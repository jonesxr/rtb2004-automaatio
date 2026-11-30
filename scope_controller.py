#!/usr/bin/env python3
"""
Rohde & Schwarz RTB2004 -ohjainluokka ja automaatiokirjasto.
Tukee USBTMC (/dev/usbtmc*), PyVISA (USB & LAN/TCPIP) sekä USB-VCP -yhteyksiä.
"""

import glob
import os
import re
import select
import time
import numpy as np

try:
    import pyvisa
except ImportError:
    pyvisa = None

try:
    import serial
except ImportError:
    serial = None


# R&S RTB2004 palauttaa ~9.91E+37 kun mittausarvoa ei voida laskea (NaN / invalid)
RS_NAN_THRESHOLD = 9.9e36

# Kanavien värit RTB2004:n etupaneelin/näytön mukaan (kuvaajia varten)
CHANNEL_PLOT_COLORS = {
    1: "#D4A017",  # Keltainen (luettava myös valkoisella taustalla)
    2: "#1B9E77",  # Vihreä
    3: "#E67E22",  # Oranssi
    4: "#2980B9",  # Sininen
}

COUPLING_MAP = {
    "DC": "DCL",
    "DCL": "DCL",
    "DCLIMIT": "DCL",
    "AC": "ACL",
    "ACL": "ACL",
    "ACLIMIT": "ACL",
    "GND": "GND",
}

COUPLING_DISPLAY = {
    "DCL": "DC",
    "DCLIM": "DC",
    "DCLIMIT": "DC",
    "DC": "DC",
    "ACL": "AC",
    "ACLIM": "AC",
    "ACLIMIT": "AC",
    "AC": "AC",
    "GND": "GND",
}

BANDWIDTH_MAP = {
    "FULL": "FULL",
    "OFF": "FULL",
    "B20": "B20",
    "20M": "B20",
    "20MHZ": "B20",
    "20": "B20",
}

SLOPE_MAP = {
    "POS": "POS",
    "POSITIVE": "POS",
    "RISE": "POS",
    "RISING": "POS",
    "+": "POS",
    "NEG": "NEG",
    "NEGATIVE": "NEG",
    "FALL": "NEG",
    "FALLING": "NEG",
    "-": "NEG",
    "EITH": "EITH",
    "EITHER": "EITH",
    "BOTH": "EITH",
}

TRIG_MODE_MAP = {
    "AUTO": "AUTO",
    "NORM": "NORM",
    "NORMAL": "NORM",
}


def parse_ieee_block(data_bytes):
    """Parsii standardin IEEE 488.2 binääriblokin (#<N><len><data>)."""
    if not data_bytes or not data_bytes.startswith(b"#") or len(data_bytes) < 2:
        return data_bytes
    try:
        num_digits = int(chr(data_bytes[1]))
    except ValueError:
        return data_bytes
    if num_digits == 0:
        # Indefinite length block (#0<data>\n)
        return data_bytes[2:].rstrip(b"\r\n")
    if len(data_bytes) < 2 + num_digits:
        return data_bytes
    length = int(data_bytes[2:2 + num_digits].decode("ascii"))
    start = 2 + num_digits
    return data_bytes[start:start + length]


def _normalize_source(source):
    """Muuntaa '1', 'ch1', 'CHAN1' -> ('CHAN1', 1)."""
    if isinstance(source, int):
        if 1 <= source <= 4:
            return f"CHAN{source}", source
        raise ValueError(f"Virheellinen kanava: {source} (sallitut 1-4)")
    s = str(source).strip().upper()
    m = re.fullmatch(r"(?:CHAN|CH)?([1-4])", s)
    if m:
        ch = int(m.group(1))
        return f"CHAN{ch}", ch
    # Muut lähteet (esim. EXT, LINE)
    return s, 1


def _choose_time_unit(times):
    """Valitsee kuvaajan aika-akselille sopivan yksikön (ns, us, ms, s)."""
    span = float(np.max(np.abs(times))) if len(times) else 0.0
    if span < 1e-6:
        return 1e9, "ns"
    if span < 1e-3:
        return 1e6, "µs"
    if span < 1.0:
        return 1e3, "ms"
    return 1.0, "s"


class RTB2004:
    """Ohjainluokka Rohde & Schwarz RTB2004 -oskilloskoopille."""

    def __init__(self, resource=None, host=None, timeout=5.0, quiet=False):
        self.backend = None
        self.scope = None
        self.rm = None
        self.timeout = timeout
        self.quiet = quiet
        self.resource_name = None
        if host and not resource:
            resource = f"TCPIP::{host}::INSTR"
        self.connect(resource)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False

    def _log(self, msg):
        if not self.quiet:
            print(msg)

    def connect(self, resource=None):
        """Etsii ja yhdistää oskilloskooppiin."""
        # 1. Eksplisiittisesti annettu resurssi
        if resource:
            if resource.startswith("/dev/usbtmc"):
                self._connect_usbtmc_file(resource)
            elif resource.startswith("/dev/tty"):
                self._connect_serial(resource)
            else:
                self._connect_visa(resource)
            return

        # 2. Suora /dev/usbtmc* -laitetiedosto
        for dev in sorted(glob.glob("/dev/usbtmc*")):
            try:
                self._connect_usbtmc_file(dev)
                return
            except Exception:
                pass

        # 3. PyVISA USBTMC -resurssit
        if pyvisa:
            try:
                self.rm = pyvisa.ResourceManager("@py")
                for r in self.rm.list_resources():
                    if "0x0AAD" in r or "0x0aad" in r:
                        self._log(f"Löytyi R&S RTB2004 VISA-resurssi: {r}")
                        self._connect_visa(r)
                        return
            except Exception as e:
                self._log(f"VISA-haku: {e}")

        # 4. Sarjaportit (USB VCP)
        if serial:
            ports = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*"))
            for p in ports:
                self._log(f"Testataan sarjaportti {p}...")
                try:
                    with serial.Serial(p, 115200, timeout=1) as s:
                        s.reset_input_buffer()
                        s.write(b"*IDN?\n")
                        resp = s.readline().decode("utf-8", errors="ignore").strip()
                    if "RTB" in resp or "Rohde" in resp:
                        self._log(f"Löytyi R&S RTB2004 portista {p}")
                        self._connect_serial(p)
                        return
                except Exception:
                    continue

        raise ConnectionError(
            "Oskilloskooppia ei löytynyt!\n"
            "Varmista, että oskilloskoopin USB-tila on 'USB TMC' tai 'USB VCP' "
            "(Setup -> Interface -> USB -> Parameter), tai anna --host <IP>."
        )

    def _connect_usbtmc_file(self, dev_path):
        self.scope = open(dev_path, "r+b", buffering=0)
        self.backend = "usbtmc_file"
        self.resource_name = dev_path
        idn = self.get_id()
        self._log(f"Yhdistetty suoraan USBTMC-laitteeseen {dev_path}: {idn}")

    def _connect_visa(self, res_name):
        if not pyvisa:
            raise RuntimeError("pyvisa ei ole asennettu.")
        if not self.rm:
            self.rm = pyvisa.ResourceManager("@py")
        self.scope = self.rm.open_resource(res_name)
        self.scope.timeout = int(self.timeout * 1000)
        self.backend = "visa"
        self.resource_name = res_name
        idn = self.get_id()
        self._log(f"Yhdistetty VISA-laitteeseen ({res_name}): {idn}")

    def _connect_serial(self, port):
        if not serial:
            raise RuntimeError("pyserial ei ole asennettu.")
        self.scope = serial.Serial(port, 115200, timeout=self.timeout)
        self.backend = "serial"
        self.resource_name = port
        idn = self.get_id()
        self._log(f"Yhdistetty sarjaporttiin {port}: {idn}")

    def _usbtmc_read(self, size, timeout=None):
        """Lukee /dev/usbtmc-laitteesta aikakatkaisulla."""
        t = self.timeout if timeout is None else timeout
        ready, _, _ = select.select([self.scope], [], [], t)
        if not ready:
            return b""
        return self.scope.read(size)

    def write(self, cmd):
        """Lähettää SCPI-komennon oskilloskoopille."""
        if self.backend == "visa":
            self.scope.write(cmd)
        elif self.backend == "usbtmc_file":
            self.scope.write((cmd.strip() + "\n").encode("utf-8"))
            time.sleep(0.005)
        elif self.backend == "serial":
            self.scope.write((cmd.strip() + "\n").encode("utf-8"))
            time.sleep(0.01)

    def query(self, cmd):
        """Lähettää SCPI-kyselyn ja palauttaa merkkijonon."""
        if self.backend == "visa":
            return self.scope.query(cmd).strip()
        elif self.backend == "usbtmc_file":
            self.scope.write((cmd.strip() + "\n").encode("utf-8"))
            time.sleep(0.01)
            resp = self._usbtmc_read(4096)
            return resp.decode("utf-8", errors="ignore").strip()
        elif self.backend == "serial":
            self.scope.reset_input_buffer()
            self.scope.write((cmd.strip() + "\n").encode("utf-8"))
            return self.scope.readline().decode("utf-8", errors="ignore").strip()
        return ""

    def query_binary(self, cmd):
        """Lukee IEEE 488.2 -binäärilohkon (kuvakaappaus tai aaltomuotodata)."""
        if self.backend == "visa":
            self.scope.write(cmd)
            raw = self.scope.read_raw()
            return parse_ieee_block(raw)

        if self.backend == "usbtmc_file":
            self.scope.write((cmd.strip() + "\n").encode("utf-8"))
            time.sleep(0.02)
            header = self._usbtmc_read(2)
            if not header:
                return b""
            if header.startswith(b"#"):
                num_digits = int(chr(header[1]))
                len_bytes = self._usbtmc_read(num_digits)
                data_len = int(len_bytes.decode("ascii"))
                data = bytearray()
                while len(data) < data_len:
                    chunk = self._usbtmc_read(min(32768, data_len - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                # Luetaan mahdollinen perässä tuleva rivinvaihto lyhyellä aikakatkaisulla
                self._usbtmc_read(1, timeout=0.05)
                return bytes(data)
            return header + self._usbtmc_read(65536, timeout=0.5)

        if self.backend == "serial":
            self.scope.reset_input_buffer()
            self.scope.write((cmd.strip() + "\n").encode("utf-8"))
            header = self.scope.read(2)
            if header.startswith(b"#"):
                num_digits = int(chr(header[1]))
                len_bytes = self.scope.read(num_digits)
                data_len = int(len_bytes.decode("ascii"))
                data = bytearray()
                while len(data) < data_len:
                    chunk = self.scope.read(min(4096, data_len - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                self.scope.read(1)
                return bytes(data)
            return header + self.scope.readline()

        return b""

    # ------------------------------------------------------------------
    # Peruskomennot ja synkronointi
    # ------------------------------------------------------------------

    def get_id(self):
        """Palauttaa *IDN? -tunnistetiedon."""
        return self.query("*IDN?")

    def clear_status(self):
        """Tyhjentää virhejonon ja tilarekisterit (*CLS)."""
        self.write("*CLS")

    def check_errors(self):
        """Lukee kaikki laitteen SCPI-virhejonossa olevat virheet."""
        errors = []
        for _ in range(10):
            err = self.query(":SYST:ERR?")
            if not err or err.startswith("0,") or err.startswith("+0,"):
                break
            errors.append(err)
        return errors

    def reset(self):
        """Palauttaa oskilloskoopin tehdasasetuksiin (*RST) ja odottaa valmistumista."""
        self.write("*RST")
        self.wait_complete()

    def autoset(self):
        """Ajaa automaattisen signaalihaun (:AUT) ja odottaa valmistumista."""
        self.write(":AUT")
        self.wait_complete()

    def run(self):
        """Käynnistää jatkuvan mittauksen (:RUN)."""
        self.write(":RUN")

    def stop(self):
        """Pysäyttää mittauksen (:STOP)."""
        self.write(":STOP")

    def single(self, wait=False):
        """Tekee yksittäisen mittauksen (:SINGle)."""
        self.write(":SINGle")
        if wait:
            return self.wait_complete()
        return None

    def wait_complete(self):
        """Odottaa, että komento on valmistunut (*OPC?)."""
        return self.query("*OPC?")

    def get_acquisition_state(self):
        """Palauttaa kaappaustilan (esim. RUN, STOP, COMP)."""
        try:
            return self.query(":ACQ:STAT?").upper()
        except Exception:
            return "UNKNOWN"

    # ------------------------------------------------------------------
    # Kanavien, aika-akselin ja triggerin konfiguraatio
    # ------------------------------------------------------------------

    def configure_channel(
        self,
        channel=1,
        scale=None,
        offset=None,
        position=None,
        state=True,
        coupling=None,
        bandwidth=None,
        probe=None,
        label=None,
    ):
        """
        Konfiguroi kanavan (1-4).
        state: True/False/None (None = älä muuta tilaa)
        scale: V/div (esim. 0.5 = 500 mV/div)
        offset: V
        position: ruudun jakoja (div)
        coupling: 'DC' ('DCL'), 'AC' ('ACL') tai 'GND'
        bandwidth: 'FULL' tai 'B20' (20 MHz)
        probe: vaimennuskerroin (esim. 1, 10, 100)
        label: kanavan nimi näytöllä
        """
        ch_str = f"CHAN{channel}"
        if state is not None:
            self.write(f":{ch_str}:STAT {'ON' if state else 'OFF'}")
        if probe is not None:
            self.write(f":PROB{channel}:SET:ATT:MAN {float(probe):g}")
        if coupling is not None:
            coup_key = str(coupling).strip().upper()
            coup_val = COUPLING_MAP.get(coup_key, coup_key)
            self.write(f":{ch_str}:COUP {coup_val}")
        if bandwidth is not None:
            bw_key = str(bandwidth).strip().upper()
            bw_val = BANDWIDTH_MAP.get(bw_key, bw_key)
            self.write(f":{ch_str}:BAND {bw_val}")
        if scale is not None:
            self.write(f":{ch_str}:SCAL {scale}")
        if offset is not None:
            self.write(f":{ch_str}:OFFS {offset}")
        if position is not None:
            self.write(f":{ch_str}:POS {position}")
        if label is not None:
            clean_label = str(label).replace('"', "")
            self.write(f':{ch_str}:LAB "{clean_label}"')
            self.write(f":{ch_str}:LAB:STAT {'ON' if clean_label else 'OFF'}")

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

    def configure_trigger(self, source="CHAN1", mode="AUTO", level=None, slope="POS"):
        """
        Konfiguroi reunalaukaisun (Edge).
        source: 1..4, 'ch1'..'ch4' tai 'CHAN1'..'CHAN4'
        mode: 'AUTO' tai 'NORM'
        level: liipaisutaso voltteina
        slope: 'POS' (rising), 'NEG' (falling) tai 'EITH' (both)
        """
        src_str, ch_num = _normalize_source(source)
        mode_val = TRIG_MODE_MAP.get(str(mode).strip().upper(), str(mode).strip().upper())
        slope_val = SLOPE_MAP.get(str(slope).strip().upper(), str(slope).strip().upper())

        self.write(f":TRIG:A:MODE {mode_val}")
        self.write(f":TRIG:A:SOUR {src_str}")
        self.write(":TRIG:A:TYPE EDGE")
        self.write(f":TRIG:A:EDGE:SLOP {slope_val}")
        if level is not None:
            self.write(f":TRIG:A:LEV{ch_num} {level}")

    # ------------------------------------------------------------------
    # Tilan luku (4 kanavaa, aika-akseli, triggeri) ja presetit
    # ------------------------------------------------------------------

    def _query_float(self, cmd, default=None):
        try:
            val = float(self.query(cmd))
            if abs(val) >= RS_NAN_THRESHOLD:
                return default
            return val
        except Exception:
            return default

    def get_channel_state(self, channel):
        """Lukee yhden kanavan (1-4) nykyiset asetukset."""
        ch = f"CHAN{channel}"
        raw_stat = self.query(f":{ch}:STAT?").strip().upper()
        enabled = raw_stat in ("1", "ON")
        raw_coup = self.query(f":{ch}:COUP?").strip().upper()
        coupling = COUPLING_DISPLAY.get(raw_coup, raw_coup)
        raw_bw = self.query(f":{ch}:BAND?").strip().upper()
        bandwidth = "20M" if "20" in raw_bw else "FULL"
        scale = self._query_float(f":{ch}:SCAL?")
        offset = self._query_float(f":{ch}:OFFS?", 0.0)
        position = self._query_float(f":{ch}:POS?", 0.0)
        probe = self._query_float(f":PROB{channel}:SET:ATT:MAN?", 1.0)
        label = ""
        try:
            lab_stat = self.query(f":{ch}:LAB:STAT?").strip().upper()
            if lab_stat in ("1", "ON"):
                label = self.query(f":{ch}:LAB?").strip().strip('"')
        except Exception:
            label = ""

        return {
            "channel": channel,
            "enabled": enabled,
            "scale": scale,
            "offset": offset,
            "position": position,
            "coupling": coupling,
            "bandwidth": bandwidth,
            "probe": probe,
            "label": label,
        }

    def get_active_channels(self):
        """Palauttaa listan päällä olevista kanavista (esim. [1, 2])."""
        active = []
        for ch in range(1, 5):
            raw_stat = self.query(f":CHAN{ch}:STAT?").strip().upper()
            if raw_stat in ("1", "ON"):
                active.append(ch)
        return active

    def get_timebase_state(self):
        """Lukee aika-akselin nykyiset asetukset."""
        return {
            "scale": self._query_float(":TIM:SCAL?"),
            "position": self._query_float(":TIM:POS?", 0.0),
        }

    def get_trigger_state(self):
        """Lukee liipaisimen nykyiset asetukset."""
        raw_src = self.query(":TRIG:A:SOUR?").strip().upper()
        src_str, ch_num = _normalize_source(raw_src)
        mode = self.query(":TRIG:A:MODE?").strip().upper()
        slope = self.query(":TRIG:A:EDGE:SLOP?").strip().upper()
        level = self._query_float(f":TRIG:A:LEV{ch_num}?")
        if level is None:
            level = self._query_float(":TRIG:A:LEV?")
        return {
            "source": src_str,
            "mode": mode,
            "slope": slope,
            "level": level,
        }

    def get_status(self):
        """Lukee koko 4-kanavaisen oskilloskoopin tilan sanakirjana."""
        return {
            "id": self.get_id(),
            "resource": self.resource_name,
            "acquisition": self.get_acquisition_state(),
            "timebase": self.get_timebase_state(),
            "trigger": self.get_trigger_state(),
            "channels": {str(ch): self.get_channel_state(ch) for ch in range(1, 5)},
        }

    def apply_preset(self, preset):
        """Asettaa skoopin tilan preset-sanakirjan mukaan."""
        channels = preset.get("channels", {})
        for ch_key, cfg in channels.items():
            ch = int(ch_key)
            if isinstance(cfg, bool):
                self.configure_channel(channel=ch, state=cfg)
                continue
            enabled = cfg.get("enabled", True)
            if not enabled:
                self.configure_channel(channel=ch, state=False)
            else:
                self.configure_channel(
                    channel=ch,
                    state=True,
                    scale=cfg.get("scale"),
                    offset=cfg.get("offset"),
                    position=cfg.get("position"),
                    coupling=cfg.get("coupling"),
                    bandwidth=cfg.get("bandwidth"),
                    probe=cfg.get("probe"),
                    label=cfg.get("label"),
                )

        tb = preset.get("timebase")
        if tb:
            self.configure_timebase(
                scale=tb.get("scale"),
                position=tb.get("position"),
            )

        trig = preset.get("trigger")
        if trig:
            self.configure_trigger(
                source=trig.get("source", "CHAN1"),
                mode=trig.get("mode", "AUTO"),
                level=trig.get("level"),
                slope=trig.get("slope", "POS"),
            )

        acq = str(preset.get("acquisition", "")).strip().upper()
        if acq == "RUN":
            self.run()
        elif acq == "STOP":
            self.stop()
        elif acq == "SINGLE":
            self.single(wait=False)

        self.wait_complete()

    # ------------------------------------------------------------------
    # Automaattimittaukset
    # ------------------------------------------------------------------

    def measure(self, slot=1, channel=1, meas_type="PEAK"):
        """
        Tekee automaattimittauksen ja palauttaa float-arvon (tai None jos ei mitattavissa).
        meas_type vaihtoehtoja:
        PEAK (Vpp), FREQ (Hz), PER (s), RMS (V), MEAN (V),
        HIGH (V), LOW (V), AMPL (V), DTY (duty cycle %)
        """
        self.write(f":MEAS{slot}:SOUR CH{channel}")
        self.write(f":MEAS{slot}:MAIN {meas_type}")
        self.write(f":MEAS{slot}:STAT ON")
        self.wait_complete()
        time.sleep(0.08)
        res = self.query(f":MEAS{slot}:RES?")
        try:
            val = float(res)
            if abs(val) >= RS_NAN_THRESHOLD:
                return None
            return val
        except ValueError:
            return None

    def measure_channel(self, channel=1, meas_types=("PEAK", "RMS", "MEAN", "FREQ")):
        """Mittaa useamman suureen annetulta kanavalta."""
        results = {}
        # Konfiguroidaan enintään 4 slottia kerrallaan (RTB2004:ssä 4 mittauspaikkaa)
        batch = list(meas_types)
        for i in range(0, len(batch), 4):
            chunk = batch[i:i + 4]
            for idx, mtype in enumerate(chunk, start=1):
                self.write(f":MEAS{idx}:SOUR CH{channel}")
                self.write(f":MEAS{idx}:MAIN {mtype}")
                self.write(f":MEAS{idx}:STAT ON")
            self.wait_complete()
            time.sleep(0.12)
            for idx, mtype in enumerate(chunk, start=1):
                res = self.query(f":MEAS{idx}:RES?")
                try:
                    val = float(res)
                    results[mtype] = None if abs(val) >= RS_NAN_THRESHOLD else val
                except ValueError:
                    results[mtype] = None
        return results

    # ------------------------------------------------------------------
    # Kuvakaappaus ja aaltomuodot
    # ------------------------------------------------------------------

    def get_screenshot(self, filepath="screenshot.png"):
        """Ottaa kuvakaappauksen oskilloskoopin näytöstä ja tallentaa sen tiedostoon."""
        parent = os.path.dirname(os.path.abspath(filepath))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.write(":HCOP:FORM PNG")
        data = self.query_binary(":HCOP:DATA?")
        if not data:
            raise RuntimeError("Kuvakaappausdatan haku epäonnistui!")
        with open(filepath, "wb") as f:
            f.write(data)
        self._log(f"Kuvakaappaus tallennettu: {filepath}")
        return filepath

    def get_waveform(self, channel=1, save_csv=None, save_plot=None, fft=False):
        """
        Lukee raakadatan annetulta kanavalta ja palauttaa (time_array, voltage_array).
        Haluttaessa tallentaa CSV- tai PNG-kuvaajaan (automaattisella aikayksiköllä).
        """
        self.write(":FORM REAL,32")
        self.write(":FORM:BORD MSBF")

        head = self.query(f":CHAN{channel}:DATA:HEAD?")
        parts = [p.strip() for p in head.split(",")]
        if len(parts) >= 3:
            x_start = float(parts[0])
            x_stop = float(parts[1])
        else:
            raise RuntimeError(f"Virheellinen otsakedata (CH{channel}): {head}")

        data_block = self.query_binary(f":CHAN{channel}:DATA?")
        voltages = np.frombuffer(data_block, dtype=">f4")
        times = np.linspace(x_start, x_stop, len(voltages))

        if save_csv:
            parent = os.path.dirname(os.path.abspath(save_csv))
            if parent:
                os.makedirs(parent, exist_ok=True)
            matrix = np.column_stack((times, voltages))
            np.savetxt(save_csv, matrix, delimiter=",", header="Time_s,Voltage_V", comments="")
            self._log(f"Käyrädata tallennettu CSV-tiedostoon: {save_csv}")

        if save_plot:
            self._save_waveforms_plot(
                {channel: (times, voltages)},
                save_plot,
                fft=fft,
            )

        return times, voltages

    def get_waveforms(self, channels=None, save_csv=None, save_plot=None, single=False, fft=False):
        """
        Lukee usean kanavan aaltomuodot synkronoidusti ja palauttaa {ch: (times, voltages)}.
        Jos channels=None, haetaan kaikki päällä olevat kanavat.
        """
        if channels is None:
            channels = self.get_active_channels()
        if not channels:
            raise RuntimeError("Yhtään kanavaa ei ole päällä!")

        was_running = self.get_acquisition_state() == "RUN"
        if single:
            self.single(wait=True)
        elif was_running:
            self.stop()

        waveforms = {}
        try:
            for ch in channels:
                times, volts = self.get_waveform(channel=ch)
                waveforms[ch] = (times, volts)
        finally:
            if was_running and not single:
                self.run()

        if save_csv:
            parent = os.path.dirname(os.path.abspath(save_csv))
            if parent:
                os.makedirs(parent, exist_ok=True)
            first_ch = channels[0]
            ref_times = waveforms[first_ch][0]
            min_len = min(len(waveforms[ch][1]) for ch in channels)
            cols = [ref_times[:min_len]] + [waveforms[ch][1][:min_len] for ch in channels]
            header = "Time_s," + ",".join(f"CH{ch}_V" for ch in channels)
            np.savetxt(save_csv, np.column_stack(cols), delimiter=",", header=header, comments="")
            self._log(f"Monikanavadata tallennettu CSV-tiedostoon: {save_csv}")

        if save_plot:
            self._save_waveforms_plot(waveforms, save_plot, fft=fft)

        return waveforms

    def _save_waveforms_plot(self, waveforms, filepath, fft=False):
        """Piirtää yhden tai useamman kanavan aaltomuodon (ja halutessa FFT-spektrin)."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        parent = os.path.dirname(os.path.abspath(filepath))
        if parent:
            os.makedirs(parent, exist_ok=True)

        first_times = next(iter(waveforms.values()))[0]
        scale, unit = _choose_time_unit(first_times)

        rows = 2 if fft else 1
        fig, axes = plt.subplots(rows, 1, figsize=(11, 5 * rows), squeeze=False)
        ax_time = axes[0][0]

        for ch, (times, volts) in waveforms.items():
            color = CHANNEL_PLOT_COLORS.get(ch)
            ax_time.plot(times * scale, volts, label=f"CH{ch}", color=color, linewidth=1.2)

        ch_list = ", ".join(f"CH{ch}" for ch in waveforms)
        ax_time.set_title(f"RTB2004 – Aaltomuoto ({ch_list})")
        ax_time.set_xlabel(f"Aika ({unit})")
        ax_time.set_ylabel("Jännite (V)")
        ax_time.grid(True, alpha=0.35)
        ax_time.legend(loc="upper right")

        if fft:
            ax_fft = axes[1][0]
            for ch, (times, volts) in waveforms.items():
                if len(times) < 8:
                    continue
                dt = float(times[1] - times[0])
                if dt <= 0:
                    continue
                v_ac = volts - np.mean(volts)
                window = np.hanning(len(v_ac))
                spec = np.abs(np.fft.rfft(v_ac * window)) / (np.sum(window) / 2.0)
                freqs = np.fft.rfftfreq(len(v_ac), d=dt)
                spec_db = 20.0 * np.log10(np.maximum(spec, 1e-12))
                color = CHANNEL_PLOT_COLORS.get(ch)
                ax_fft.plot(freqs / 1e3, spec_db, label=f"CH{ch}", color=color, linewidth=1.1)
            ax_fft.set_title("Taajuusspektri (FFT)")
            ax_fft.set_xlabel("Taajuus (kHz)")
            ax_fft.set_ylabel("Taso (dBV)")
            ax_fft.grid(True, alpha=0.35)
            ax_fft.legend(loc="upper right")

        fig.tight_layout()
        fig.savefig(filepath, dpi=150)
        plt.close(fig)
        self._log(f"Käyräkuvaaja tallennettu: {filepath}")

    def close(self):
        """Sulkee yhteyden turvallisesti."""
        if self.scope:
            try:
                self.scope.close()
            except Exception:
                pass
            self.scope = None
        if self.rm:
            try:
                self.rm.close()
            except Exception:
                pass
            self.rm = None
        self._log("Yhteys suljettu.")
