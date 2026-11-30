#!/usr/bin/env python3
"""
RTB2004 Premium CLI — Helppokäyttöinen 4-kanavainen komentoriviohjain
Rohde & Schwarz RTB2004 -oskilloskoopille.
"""

import argparse
import json
import math
import os
import re
import shlex
import sys
import time
from datetime import datetime

from scope_controller import RTB2004

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich import box
    HAS_RICH = True
except ImportError:
    HAS_RICH = False


SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PRESETS_DIR = os.path.join(SCRIPT_DIR, "presets")
DEFAULT_SHOTS_DIR = os.path.join(SCRIPT_DIR, "screenshots")
DEFAULT_DATA_DIR = os.path.join(SCRIPT_DIR, "data")
DEFAULT_REPORTS_DIR = os.path.join(SCRIPT_DIR, "reports")

# RTB2004 kanavavärit Rich-terminaaliin
CH_STYLES = {
    1: "bold yellow",
    2: "bold green",
    3: "bold dark_orange",
    4: "bold dodger_blue1",
}

console = Console() if HAS_RICH else None


# ======================================================================
# Ihmisluettavien yksiköiden parsiminen ja muotoilu
# ======================================================================

_UNIT_FACTORS = {
    "n": 1e-9,
    "u": 1e-6,
    "µ": 1e-6,
    "μ": 1e-6,
    "m": 1e-3,
    "": 1.0,
    "k": 1e3,
    "M": 1e6,
}


def parse_voltage(text):
    """Parsii jännitteen: '500mV', '-1.5V', '20mv', '0.5' -> float (V)."""
    if text is None or isinstance(text, (int, float)):
        return None if text is None else float(text)
    s = str(text).strip().replace(",", ".")
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([nuµμmkM]?)[vV]?", s)
    if not m:
        raise ValueError(f"Virheellinen jännitearvo: '{text}' (esim. 500mV, 1.5V, -2V)")
    val = float(m.group(1))
    prefix = m.group(2)
    return val * _UNIT_FACTORS[prefix]


def parse_time(text):
    """Parsii ajan: '500us', '2ms', '200ns', '1s', '1e-3' -> float (s)."""
    if text is None or isinstance(text, (int, float)):
        return None if text is None else float(text)
    s = str(text).strip().replace(",", ".")
    m = re.fullmatch(r"([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*([nuµμm]?)[sS]?", s)
    if not m:
        raise ValueError(f"Virheellinen aika-arvo: '{text}' (esim. 500us, 2ms, 200ns, 1s)")
    val = float(m.group(1))
    prefix = m.group(2)
    return val * _UNIT_FACTORS[prefix]


def parse_probe(text):
    """Parsii mittapään vaimennuksen: '10x', '1X', '10' -> float."""
    if text is None or isinstance(text, (int, float)):
        return None if text is None else float(text)
    s = str(text).strip().lower().rstrip("x").replace(",", ".")
    try:
        val = float(s)
        if val <= 0:
            raise ValueError
        return val
    except ValueError:
        raise ValueError(f"Virheellinen mittapääkerroin: '{text}' (esim. 1x, 10x, 100x)")


def parse_channel_num(text):
    """Parsii kanavanumeron: '1', 'ch1', 'CHAN2' -> int (1..4)."""
    s = str(text).strip().upper()
    m = re.fullmatch(r"(?:CHAN|CH)?([1-4])", s)
    if not m:
        raise ValueError(f"Virheellinen kanava: '{text}' (sallitut 1-4)")
    return int(m.group(1))


def fmt_voltage(val):
    if val is None:
        return "—"
    a = abs(val)
    if a == 0:
        return "0 V"
    if a < 1e-3:
        return f"{val * 1e6:.1f} µV"
    if a < 1.0:
        return f"{val * 1e3:.1f} mV"
    return f"{val:.3f} V"


def fmt_time(val):
    if val is None:
        return "—"
    a = abs(val)
    if a == 0:
        return "0 s"
    if a < 1e-6:
        return f"{val * 1e9:.1f} ns"
    if a < 1e-3:
        return f"{val * 1e6:.1f} µs"
    if a < 1.0:
        return f"{val * 1e3:.2f} ms"
    return f"{val:.3f} s"


def fmt_freq(val):
    if val is None:
        return "—"
    a = abs(val)
    if a >= 1e6:
        return f"{val / 1e6:.3f} MHz"
    if a >= 1e3:
        return f"{val / 1e3:.3f} kHz"
    return f"{val:.2f} Hz"


def fmt_percent(val):
    if val is None:
        return "—"
    return f"{val:.1f} %"


def sanitize_slug(name):
    """Muuntaa nimen turvalliseksi tiedostonimeksi."""
    s = re.sub(r"[^a-zA-Z0-9_\-äöåÄÖÅ]+", "_", str(name).strip())
    return s.strip("_") or "mittaus"


# ======================================================================
# Presettien haku, lataus ja tallennus
# ======================================================================

def discover_presets():
    """Etsii kaikki JSON-presetit kansiosta presets/ (builtin, projects/*, custom)."""
    found = {}
    if not os.path.isdir(PRESETS_DIR):
        return found

    for root, _, files in os.walk(PRESETS_DIR):
        for fname in sorted(files):
            if not fname.endswith(".json"):
                continue
            full_path = os.path.join(root, fname)
            rel_dir = os.path.relpath(root, PRESETS_DIR)
            preset_name = os.path.splitext(fname)[0]
            try:
                with open(full_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            name = data.get("name") or preset_name
            found[name] = {
                "name": name,
                "category": rel_dir.replace(os.sep, "/"),
                "path": full_path,
                "description": data.get("description", ""),
                "data": data,
            }
    return found


def resolve_preset(name_or_path):
    """Hakee presetin joko tiedostopolusta tai nimellä presets/-kansiosta."""
    if os.path.isfile(name_or_path):
        with open(name_or_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {
            "name": data.get("name", os.path.splitext(os.path.basename(name_or_path))[0]),
            "category": "file",
            "path": os.path.abspath(name_or_path),
            "description": data.get("description", ""),
            "data": data,
        }

    presets = discover_presets()
    if name_or_path in presets:
        return presets[name_or_path]

    # Case-insensitive haku
    low = name_or_path.lower()
    for k, v in presets.items():
        if k.lower() == low:
            return v

    available = ", ".join(sorted(presets.keys())) or "(ei presettejä)"
    raise FileNotFoundError(
        f"Presetiä '{name_or_path}' ei löytynyt.\nSaatavilla olevat: {available}"
    )


# ======================================================================
# Tulostusapufunktiot (Rich + teksti-fallback)
# ======================================================================

def print_info(msg, style="cyan"):
    if HAS_RICH:
        console.print(f"[{style}]{msg}[/{style}]")
    else:
        print(msg)


def print_ok(msg):
    if HAS_RICH:
        console.print(f"[bold green]OK:[/bold green] {msg}")
    else:
        print(f"OK: {msg}")


def print_err(msg):
    if HAS_RICH:
        console.print(f"[bold red]VIRHE:[/bold red] {msg}", file=sys.stderr)
    else:
        print(f"VIRHE: {msg}", file=sys.stderr)


def render_status(status):
    """Tulostaa koko 4-kanavaisen oskilloskoopin tilan siistinä taulukkona."""
    tb = status["timebase"]
    trig = status["trigger"]
    header_text = (
        f"Laite: {status['id']}\n"
        f"Tila: {status['acquisition']}   |   "
        f"Aika-akseli: {fmt_time(tb.get('scale'))}/div (pos: {fmt_time(tb.get('position'))})\n"
        f"Triggeri: {trig.get('source')}  {trig.get('mode')}  "
        f"{trig.get('slope')}  @ {fmt_voltage(trig.get('level'))}"
    )

    if HAS_RICH:
        console.print(Panel(header_text, title="RTB2004 Tilannekuva", border_style="bright_blue"))
        table = Table(box=box.ROUNDED, show_header=True, header_style="bold")
        table.add_column("Kanava", width=8)
        table.add_column("Tila", width=6)
        table.add_column("Asteikko", justify="right")
        table.add_column("Offset", justify="right")
        table.add_column("Kytkentä", justify="center")
        table.add_column("Kaista", justify="center")
        table.add_column("Mittapää", justify="right")
        table.add_column("Nimi / Tunniste")

        for ch in range(1, 5):
            c = status["channels"][str(ch)]
            style = CH_STYLES[ch] if c["enabled"] else "dim"
            state_str = "[bold green]ON[/bold green]" if c["enabled"] else "[dim]OFF[/dim]"
            probe_str = f"{c['probe']:g}x" if c.get("probe") else "—"
            table.add_row(
                f"[{style}]CH{ch}[/{style}]",
                state_str,
                f"{fmt_voltage(c['scale'])}/div" if c["enabled"] else "—",
                fmt_voltage(c["offset"]) if c["enabled"] else "—",
                c["coupling"] if c["enabled"] else "—",
                c["bandwidth"] if c["enabled"] else "—",
                probe_str if c["enabled"] else "—",
                c.get("label") or "—",
            )
        console.print(table)
    else:
        print("=" * 72)
        print(header_text)
        print("-" * 72)
        print(f"{'CH':<5} {'Tila':<5} {'Asteikko':<14} {'Offset':<10} {'Kytk.':<6} {'Kaista':<6} {'Probe':<6} Nimi")
        for ch in range(1, 5):
            c = status["channels"][str(ch)]
            st = "ON" if c["enabled"] else "OFF"
            sc = f"{fmt_voltage(c['scale'])}/div" if c["enabled"] else "-"
            of = fmt_voltage(c["offset"]) if c["enabled"] else "-"
            pr = f"{c['probe']:g}x" if c.get("probe") and c["enabled"] else "-"
            print(f"CH{ch:<3} {st:<5} {sc:<14} {of:<10} {c['coupling']:<6} {c['bandwidth']:<6} {pr:<6} {c.get('label', '')}")
        print("=" * 72)


def render_preset_guide(preset_info):
    """Tulostaa presetin kuvauksen ja koepisteiden kytkentäohjeen."""
    data = preset_info["data"]
    lines = []
    if preset_info.get("description"):
        lines.append(preset_info["description"])

    tb = data.get("timebase", {})
    trig = data.get("trigger", {})
    if tb:
        lines.append(f"Aika-akseli: {fmt_time(tb.get('scale'))}/div")
    if trig:
        lines.append(
            f"Triggeri:    {trig.get('source', 'CHAN1')} | {trig.get('mode', 'AUTO')} | "
            f"{trig.get('slope', 'POS')} @ {fmt_voltage(trig.get('level'))}"
        )

    probe_notes = data.get("probe_guide", {})
    channels = data.get("channels", {})

    if HAS_RICH:
        console.print(
            Panel(
                "\n".join(lines),
                title=f"Preset: {preset_info['name']} ({preset_info['category']})",
                border_style="green",
            )
        )
        table = Table(box=box.SIMPLE_HEAVY, show_header=True)
        table.add_column("Kanava", width=8)
        table.add_column("Tila", width=6)
        table.add_column("Asetukset")
        table.add_column("Koepiste / Kytkentäohje")

        for ch in range(1, 5):
            cfg = channels.get(str(ch), {"enabled": False})
            enabled = cfg if isinstance(cfg, bool) else cfg.get("enabled", True)
            style = CH_STYLES[ch] if enabled else "dim"
            if enabled and isinstance(cfg, dict):
                parts = []
                if cfg.get("scale") is not None:
                    parts.append(f"{fmt_voltage(cfg['scale'])}/div")
                if cfg.get("coupling"):
                    parts.append(cfg["coupling"].upper())
                if cfg.get("bandwidth"):
                    parts.append(f"BW:{cfg['bandwidth']}")
                if cfg.get("probe"):
                    parts.append(f"{cfg['probe']:g}x")
                if cfg.get("offset") is not None:
                    parts.append(f"offs {fmt_voltage(cfg['offset'])}")
                cfg_str = ", ".join(parts)
            else:
                cfg_str = "—"
            note = probe_notes.get(str(ch)) or (cfg.get("label", "") if isinstance(cfg, dict) else "")
            table.add_row(
                f"[{style}]CH{ch}[/{style}]",
                "[bold green]ON[/bold green]" if enabled else "[dim]OFF[/dim]",
                cfg_str,
                note or "—",
            )
        console.print(table)
    else:
        print(f"=== Preset: {preset_info['name']} ({preset_info['category']}) ===")
        for ln in lines:
            print(" ", ln)
        for ch in range(1, 5):
            cfg = channels.get(str(ch), {"enabled": False})
            enabled = cfg if isinstance(cfg, bool) else cfg.get("enabled", True)
            note = probe_notes.get(str(ch), "")
            print(f"  CH{ch}: {'ON' if enabled else 'OFF'}  {note}")


def render_measurements(results_by_ch, gain_pair=None):
    """Tulostaa mittaustulokset 1-4 kanavalle ja valinnaisen dB-vahvistuksen."""
    if HAS_RICH:
        table = Table(title="Automaattimittaukset", box=box.ROUNDED)
        table.add_column("Kanava", width=8)
        table.add_column("Vpp", justify="right")
        table.add_column("Vrms", justify="right")
        table.add_column("Vmean", justify="right")
        table.add_column("Vhigh", justify="right")
        table.add_column("Vlow", justify="right")
        table.add_column("Taajuus", justify="right")
        table.add_column("Duty", justify="right")

        for ch, m in results_by_ch.items():
            style = CH_STYLES.get(ch, "bold")
            table.add_row(
                f"[{style}]CH{ch}[/{style}]",
                fmt_voltage(m.get("PEAK")),
                fmt_voltage(m.get("RMS")),
                fmt_voltage(m.get("MEAN")),
                fmt_voltage(m.get("HIGH")),
                fmt_voltage(m.get("LOW")),
                fmt_freq(m.get("FREQ")),
                fmt_percent(m.get("DTY")),
            )
        console.print(table)
    else:
        print(f"{'CH':<5} {'Vpp':>10} {'Vrms':>10} {'Vmean':>10} {'Taajuus':>12} {'Duty':>8}")
        for ch, m in results_by_ch.items():
            print(
                f"CH{ch:<3} {fmt_voltage(m.get('PEAK')):>10} {fmt_voltage(m.get('RMS')):>10} "
                f"{fmt_voltage(m.get('MEAN')):>10} {fmt_freq(m.get('FREQ')):>12} {fmt_percent(m.get('DTY')):>8}"
            )

    if gain_pair:
        ch_in, ch_out = gain_pair
        v_in = results_by_ch.get(ch_in, {}).get("PEAK")
        v_out = results_by_ch.get(ch_out, {}).get("PEAK")
        if v_in and v_out and v_in > 0:
            ratio = v_out / v_in
            db = 20.0 * math.log10(ratio)
            print_ok(f"Vahvistus CH{ch_out} / CH{ch_in}: {ratio:.2f}x ({db:+.2f} dB)")
        else:
            print_info(f"Vahvistusta CH{ch_out}/CH{ch_in} ei voitu laskea (puuttuva Vpp).", style="yellow")


# ======================================================================
# Kuvakaappauksen tallennusapuri
# ======================================================================

def save_named_screenshot(scope, name=None, out_dir=None):
    target_dir = out_dir or DEFAULT_SHOTS_DIR
    os.makedirs(target_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = sanitize_slug(name) if name else "scope"
    filepath = os.path.join(target_dir, f"{stamp}_{suffix}.png")
    scope.get_screenshot(filepath)
    print_ok(f"Kuvakaappaus tallennettu: {filepath}")
    return filepath


# ======================================================================
# Komentojen toteutukset
# ======================================================================

def _open_scope(args, existing_scope=None):
    if existing_scope is not None:
        return existing_scope, False
    scope = RTB2004(
        resource=getattr(args, "resource", None),
        host=getattr(args, "host", None),
        timeout=getattr(args, "timeout", 5.0),
        quiet=True,
    )
    return scope, True


def cmd_status(args, existing_scope=None):
    scope, should_close = _open_scope(args, existing_scope)
    try:
        render_status(scope.get_status())
    finally:
        if should_close:
            scope.close()


def cmd_simple_acq(args, existing_scope=None):
    scope, should_close = _open_scope(args, existing_scope)
    try:
        action = args.command
        if action == "auto":
            print_info("Ajetaan Autoset...")
            scope.autoset()
            print_ok("Autoset valmis.")
            render_status(scope.get_status())
        elif action == "run":
            scope.run()
            print_ok("Jatkuva kaappaus (RUN) käynnistetty.")
        elif action == "stop":
            scope.stop()
            print_ok("Kaappaus pysäytetty (STOP).")
        elif action == "single":
            print_info("Odotetaan yksittäistä liipaisua (SINGLE)...")
            scope.single(wait=True)
            print_ok("Yksittäinen liipaisu kaapattu.")
            if getattr(args, "shot", None) is not None:
                shot_name = args.shot if args.shot != "__AUTO__" else "single"
                save_named_screenshot(scope, name=shot_name, out_dir=args.dir)
    finally:
        if should_close:
            scope.close()


def cmd_channel(args, existing_scope=None):
    channels = [parse_channel_num(c) for c in args.channels]
    state = None
    if args.state:
        state = args.state.lower() == "on"
    elif any(x is not None for x in (args.scale, args.offset, args.pos, args.coupling, args.bw, args.probe, args.label)):
        state = True

    scale = parse_voltage(args.scale) if args.scale is not None else None
    offset = parse_voltage(args.offset) if args.offset is not None else None
    probe = parse_probe(args.probe) if args.probe is not None else None

    scope, should_close = _open_scope(args, existing_scope)
    try:
        for ch in channels:
            scope.configure_channel(
                channel=ch,
                state=state,
                scale=scale,
                offset=offset,
                position=args.pos,
                coupling=args.coupling,
                bandwidth=args.bw,
                probe=probe,
                label=args.label,
            )
        scope.wait_complete()
        ch_list = ", ".join(f"CH{c}" for c in channels)
        print_ok(f"Päivitetty {ch_list}.")
        render_status(scope.get_status())
    finally:
        if should_close:
            scope.close()


def cmd_timebase(args, existing_scope=None):
    scale = parse_time(args.scale)
    pos = parse_time(args.pos) if args.pos is not None else None
    scope, should_close = _open_scope(args, existing_scope)
    try:
        scope.configure_timebase(scale=scale, position=pos)
        scope.wait_complete()
        print_ok(f"Aika-akseli asetettu: {fmt_time(scale)}/div")
    finally:
        if should_close:
            scope.close()


def cmd_trigger(args, existing_scope=None):
    level = parse_voltage(args.level) if args.level is not None else None
    scope, should_close = _open_scope(args, existing_scope)
    try:
        scope.configure_trigger(
            source=args.source,
            mode=args.mode,
            level=level,
            slope=args.slope,
        )
        scope.wait_complete()
        print_ok(
            f"Triggeri asetettu: {args.source.upper()} | {args.mode.upper()} | "
            f"{args.slope} @ {fmt_voltage(level) if level is not None else '(nykyinen)'}"
        )
    finally:
        if should_close:
            scope.close()


def cmd_measure(args, existing_scope=None):
    scope, should_close = _open_scope(args, existing_scope)
    try:
        channels = [parse_channel_num(c) for c in args.ch] if args.ch else scope.get_active_channels()
        if not channels:
            print_err("Yhtään kanavaa ei ole päällä! Kytke kanava päälle esim: ./rtb ch 1 on")
            return

        gain_pair = None
        if args.gain:
            gain_pair = (parse_channel_num(args.gain[0]), parse_channel_num(args.gain[1]))
            for gch in gain_pair:
                if gch not in channels:
                    channels.append(gch)
            channels.sort()

        meas_types = ("PEAK", "RMS", "MEAN", "HIGH", "LOW", "FREQ", "DTY")
        interval = parse_time(args.interval) if args.interval else 1.0

        def do_one_pass():
            results = {}
            for ch in channels:
                results[ch] = scope.measure_channel(channel=ch, meas_types=meas_types)
            render_measurements(results, gain_pair=gain_pair)
            return results

        if args.watch:
            print_info("Jatkuva mittaus käynnissä (lopeta Ctrl+C)...")
            try:
                while True:
                    if HAS_RICH:
                        console.clear()
                    do_one_pass()
                    time.sleep(max(0.2, interval))
            except KeyboardInterrupt:
                print_info("\nSeuranta lopetettu.")
        else:
            do_one_pass()
            if args.shot is not None:
                shot_name = args.shot if args.shot != "__AUTO__" else "measure"
                save_named_screenshot(scope, name=shot_name, out_dir=args.dir)
    finally:
        if should_close:
            scope.close()


def cmd_shot(args, existing_scope=None):
    scope, should_close = _open_scope(args, existing_scope)
    try:
        if args.after_single:
            print_info("Odotetaan SINGLE-liipaisua ennen kuvakaappausta...")
            scope.single(wait=True)
            save_named_screenshot(scope, name=args.name or "single", out_dir=args.dir)
            return

        if args.interval:
            iv = parse_time(args.interval)
            count = args.count or 0
            taken = 0
            print_info(
                f"Automaattinen kuvakaappaus {fmt_time(iv)} välein "
                f"({f'{count} kuvaa' if count else 'Ctrl+C lopettaa'})..."
            )
            try:
                while count == 0 or taken < count:
                    taken += 1
                    base = f"{args.name}_{taken:03d}" if args.name else f"auto_{taken:03d}"
                    save_named_screenshot(scope, name=base, out_dir=args.dir)
                    if count == 0 or taken < count:
                        time.sleep(max(0.2, iv))
            except KeyboardInterrupt:
                print_info(f"\nLopetettu ({taken} kuvaa tallennettu).")
            return

        save_named_screenshot(scope, name=args.name, out_dir=args.dir)
    finally:
        if should_close:
            scope.close()


def cmd_capture(args, existing_scope=None):
    scope, should_close = _open_scope(args, existing_scope)
    try:
        channels = [parse_channel_num(c) for c in args.ch] if args.ch else scope.get_active_channels()
        if not channels:
            print_err("Yhtään kanavaa ei ole päällä!")
            return

        out_dir = args.dir or DEFAULT_DATA_DIR
        os.makedirs(out_dir, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = sanitize_slug(args.name) if args.name else "ch" + "".join(str(c) for c in channels)
        csv_file = os.path.join(out_dir, f"{stamp}_{slug}.csv")
        plot_file = os.path.join(out_dir, f"{stamp}_{slug}.png")

        print_info(f"Kaapataan kanavat {', '.join(f'CH{c}' for c in channels)}...")
        wfs = scope.get_waveforms(
            channels=channels,
            save_csv=csv_file,
            save_plot=plot_file,
            single=args.single,
            fft=args.fft,
        )
        first_ch = channels[0]
        n_pts = len(wfs[first_ch][1])
        print_ok(f"Kaapattu {n_pts} näytettä/kanava:")
        print_info(f"  CSV:    {csv_file}")
        print_info(f"  Kuva:   {plot_file}")

        if args.shot:
            shot_file = os.path.join(out_dir, f"{stamp}_{slug}_screen.png")
            scope.get_screenshot(shot_file)
            print_info(f"  Ruutu:  {shot_file}")
    finally:
        if should_close:
            scope.close()


def cmd_report(args, existing_scope=None):
    scope, should_close = _open_scope(args, existing_scope)
    try:
        channels = [parse_channel_num(c) for c in args.ch] if args.ch else scope.get_active_channels()
        if not channels:
            print_err("Yhtään kanavaa ei ole päällä!")
            return

        base_dir = args.dir or DEFAULT_REPORTS_DIR
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = sanitize_slug(args.name)
        report_dir = os.path.join(base_dir, f"{stamp}_{slug}")
        os.makedirs(report_dir, exist_ok=True)

        print_info(f"Luodaan mittausraportti kansioon: {report_dir}")

        if args.single:
            print_info("Odotetaan SINGLE-liipaisua...")
            scope.single(wait=True)

        status = scope.get_status()

        # 1. Ruudunkaappaus
        shot_path = os.path.join(report_dir, "screenshot.png")
        scope.get_screenshot(shot_path)

        # 2. Automaattimittaukset
        meas_types = ("PEAK", "RMS", "MEAN", "HIGH", "LOW", "FREQ", "DTY")
        measurements = {}
        for ch in channels:
            measurements[ch] = scope.measure_channel(channel=ch, meas_types=meas_types)

        # 3. Aaltomuodot
        csv_path = os.path.join(report_dir, "waveform.csv")
        plot_path = os.path.join(report_dir, "waveform.png")
        scope.get_waveforms(
            channels=channels,
            save_csv=csv_path,
            save_plot=plot_path,
            single=False,
            fft=args.fft,
        )

        # 4. JSON + Markdown-yhteenveto
        json_path = os.path.join(report_dir, "measurements.json")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "name": args.name,
                    "timestamp": datetime.now().isoformat(),
                    "status": status,
                    "measurements": {str(k): v for k, v in measurements.items()},
                },
                f,
                indent=2,
                ensure_ascii=False,
            )

        md_lines = [
            f"# Mittausraportti: {args.name}",
            "",
            f"- **Aika:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"- **Laite:** {status['id']}",
            f"- **Aika-akseli:** {fmt_time(status['timebase'].get('scale'))}/div",
            f"- **Triggeri:** {status['trigger'].get('source')} {status['trigger'].get('mode')} "
            f"{status['trigger'].get('slope')} @ {fmt_voltage(status['trigger'].get('level'))}",
            "",
            "## Automaattimittaukset",
            "",
            "| Kanava | Vpp | Vrms | Vmean | Vhigh | Vlow | Taajuus | Duty |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for ch, m in measurements.items():
            md_lines.append(
                f"| CH{ch} | {fmt_voltage(m.get('PEAK'))} | {fmt_voltage(m.get('RMS'))} | "
                f"{fmt_voltage(m.get('MEAN'))} | {fmt_voltage(m.get('HIGH'))} | "
                f"{fmt_voltage(m.get('LOW'))} | {fmt_freq(m.get('FREQ'))} | {fmt_percent(m.get('DTY'))} |"
            )

        md_lines.extend([
            "",
            "## Oskilloskoopin ruutu",
            "",
            "![Oskilloskoopin ruutu](screenshot.png)",
            "",
            "## Kaapattu aaltomuoto",
            "",
            "![Aaltomuoto](waveform.png)",
            "",
        ])

        md_path = os.path.join(report_dir, "summary.md")
        with open(md_path, "w", encoding="utf-8") as f:
            f.write("\n".join(md_lines))

        render_measurements(measurements)
        print_ok(f"Raportti valmis: {report_dir}")
    finally:
        if should_close:
            scope.close()


def cmd_preset(args, existing_scope=None):
    action = args.preset_action

    if action == "list":
        presets = discover_presets()
        if not presets:
            print_info("Ei presettejä kansiossa presets/.", style="yellow")
            return

        if HAS_RICH:
            table = Table(title="Saatavilla olevat presetit", box=box.ROUNDED)
            table.add_column("Nimi", style="bold cyan")
            table.add_column("Kategoria", style="magenta")
            table.add_column("Kuvaus")
            for name in sorted(presets.keys(), key=lambda k: (presets[k]["category"], k)):
                p = presets[name]
                table.add_row(p["name"], p["category"], p["description"])
            console.print(table)
        else:
            for name in sorted(presets.keys()):
                p = presets[name]
                print(f"  {p['name']:<18} [{p['category']}]  {p['description']}")
        return

    if action == "show":
        p = resolve_preset(args.name)
        render_preset_guide(p)
        return

    if action == "load":
        p = resolve_preset(args.name)
        render_preset_guide(p)
        scope, should_close = _open_scope(args, existing_scope)
        try:
            scope.apply_preset(p["data"])
            errors = scope.check_errors()
            if errors:
                print_info(f"Huomio (SCPI-virhejono): {'; '.join(errors)}", style="yellow")
            print_ok(f"Preset '{p['name']}' ladattu oskilloskoopille.")
            if args.shot is not None:
                shot_name = args.shot if args.shot != "__AUTO__" else p["name"]
                save_named_screenshot(scope, name=shot_name, out_dir=args.dir)
        finally:
            if should_close:
                scope.close()
        return

    if action == "save":
        scope, should_close = _open_scope(args, existing_scope)
        try:
            st = scope.get_status()
            custom_dir = os.path.join(PRESETS_DIR, "custom")
            os.makedirs(custom_dir, exist_ok=True)
            slug = sanitize_slug(args.name)
            out_path = os.path.join(custom_dir, f"{slug}.json")

            preset_data = {
                "name": slug,
                "description": args.desc or f"Tallennettu {datetime.now().strftime('%Y-%m-%d %H:%M')}",
                "timebase": st["timebase"],
                "trigger": st["trigger"],
                "channels": {
                    str(ch): {
                        "enabled": st["channels"][str(ch)]["enabled"],
                        "scale": st["channels"][str(ch)]["scale"],
                        "offset": st["channels"][str(ch)]["offset"],
                        "position": st["channels"][str(ch)]["position"],
                        "coupling": st["channels"][str(ch)]["coupling"],
                        "bandwidth": st["channels"][str(ch)]["bandwidth"],
                        "probe": st["channels"][str(ch)]["probe"],
                        "label": st["channels"][str(ch)]["label"],
                    }
                    for ch in range(1, 5)
                },
            }
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(preset_data, f, indent=2, ensure_ascii=False)
            print_ok(f"Nykyiset asetukset tallennettu presetiksi: {out_path}")
        finally:
            if should_close:
                scope.close()


def cmd_shell(args):
    """Interaktiivinen komentorivitila: pitää yhteyden skooppiin auki."""
    parser = build_parser()
    scope, _ = _open_scope(args, None)
    try:
        print_ok(f"Yhdistetty: {scope.get_id()}")
        print_info("Interaktiivinen tila. Kirjoita esim. 'status', 'preset list', 'shot testi', 'exit'.")
        while True:
            try:
                line = input("rtb> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            if line.lower() in ("exit", "quit", "q"):
                break
            if line.lower() in ("help", "?"):
                parser.print_help()
                continue
            try:
                sub_args = parser.parse_args(shlex.split(line))
                dispatch(sub_args, existing_scope=scope)
            except SystemExit:
                pass
            except Exception as e:
                print_err(str(e))
    finally:
        scope.close()


# ======================================================================
# Argumenttiparseri
# ======================================================================

def build_parser():
    parser = argparse.ArgumentParser(
        prog="rtb",
        description="Rohde & Schwarz RTB2004 — 4-kanavainen komentoriviohjain ja mittausautomaatio",
    )
    parser.add_argument("--resource", help="Eksplisiittinen laiteresurssi (esim. /dev/usbtmc0, /dev/ttyACM0)")
    parser.add_argument("--host", help="Oskilloskoopin IP-osoite LAN-yhteydelle (TCPIP::<IP>::INSTR)")
    parser.add_argument("--timeout", type=float, default=5.0, help="Yhteyden aikakatkaisu sekunteina (oletus: 5.0)")

    sub = parser.add_subparsers(dest="command", required=True)

    # status
    sub.add_parser("status", help="Näytä kaikkien 4 kanavan, aika-akselin ja triggerin tila")

    # auto / run / stop / single
    sub.add_parser("auto", help="Aja Autoset (etsii signaalin automaattisesti)")
    sub.add_parser("run", help="Käynnistä jatkuva kaappaus (RUN)")
    sub.add_parser("stop", help="Pysäytä kaappaus (STOP)")
    p_single = sub.add_parser("single", help="Kaappaa yksi liipaisu (SINGLE) ja odota valmistumista")
    p_single.add_argument("--shot", nargs="?", const="__AUTO__", default=None, help="Ota kuvakaappaus heti liipaisun jälkeen (valinnainen nimi)")
    p_single.add_argument("--dir", help="Kuvakaappauksen tallennuskansio")

    # ch
    p_ch = sub.add_parser("ch", help="Säädä yhtä tai useampaa kanavaa (1-4)")
    p_ch.add_argument("channels", nargs="+", help="Kanavanumerot (esim. 1 tai 1 2)")
    p_ch.add_argument("--state", choices=["on", "off"], help="Kytke kanava päälle tai pois")
    p_ch.add_argument("--on", dest="state", action="store_const", const="on", help="Kytke päälle")
    p_ch.add_argument("--off", dest="state", action="store_const", const="off", help="Kytke pois")
    p_ch.add_argument("--scale", "-s", help="Pystyasteikko, esim. 500mV, 2V")
    p_ch.add_argument("--offset", "-o", help="DC-offset, esim. 5.6V, -1V")
    p_ch.add_argument("--pos", type=float, help="Pystysijainti ruuduissa (div)")
    p_ch.add_argument("--coupling", "-c", choices=["dc", "ac", "gnd", "DC", "AC", "GND"], help="Kytkentä (dc, ac, gnd)")
    p_ch.add_argument("--bw", choices=["full", "20m", "20M", "B20", "FULL"], help="Kaistanleveysrajoitin (full, 20m)")
    p_ch.add_argument("--probe", "-p", help="Mittapään vaimennus, esim. 1x, 10x")
    p_ch.add_argument("--label", "-l", help="Kanavan nimi skoopin näytöllä")

    # time
    p_time = sub.add_parser("time", help="Aseta aika-akseli (esim. 500us, 2ms, 20ms)")
    p_time.add_argument("scale", help="Aika/jako, esim. 500us, 1ms")
    p_time.add_argument("--pos", help="Vaakaviive, esim. 0s, 2ms")

    # trig
    p_trig = sub.add_parser("trig", help="Aseta reunalaukaisu (triggeri)")
    p_trig.add_argument("source", help="Lähdekanava, esim. ch1, 2, CHAN3")
    p_trig.add_argument("level", nargs="?", default=None, help="Liipaisutaso, esim. 1.65V, 500mV")
    p_trig.add_argument("slope", nargs="?", default="rising", help="Reuna: rising, falling, both (oletus: rising)")
    p_trig.add_argument("--mode", "-m", default="auto", choices=["auto", "normal", "norm"], help="Tila: auto tai normal")

    # measure
    p_meas = sub.add_parser("measure", help="Lue automaattimittaukset aktiivisilta (tai valituilta) kanavilta")
    p_meas.add_argument("--ch", nargs="+", help="Mitattavat kanavat (oletus: kaikki päällä olevat)")
    p_meas.add_argument("--gain", nargs=2, metavar=("IN", "OUT"), help="Laske vahvistus CH_OUT / CH_IN (x ja dB)")
    p_meas.add_argument("--watch", "-w", action="store_true", help="Päivitä mittaustuloksia jatkuvasti")
    p_meas.add_argument("--interval", "-i", default="1s", help="Päivitysväli --watch-tilassa (oletus: 1s)")
    p_meas.add_argument("--shot", nargs="?", const="__AUTO__", default=None, help="Tallenna myös kuvakaappaus (valinnainen nimi)")
    p_meas.add_argument("--dir", help="Kuvakaappauksen tallennuskansio")

    # shot
    p_shot = sub.add_parser("shot", help="Tallenna kuvakaappaus skoopin ruudusta automaattisesti")
    p_shot.add_argument("name", nargs="?", default=None, help="Kuvaava nimi tiedostolle (esim. tilt_eq_1khz)")
    p_shot.add_argument("--dir", "-d", help="Kohdekansio (oletus: screenshots/)")
    p_shot.add_argument("--after-single", action="store_true", help="Odota SINGLE-liipaisua ja ota kuva heti sen jälkeen")
    p_shot.add_argument("--interval", "-i", help="Ota kuvia automaattisesti annetuin välein (esim. 5s)")
    p_shot.add_argument("--count", "-n", type=int, default=0, help="Kuvien määrä --interval-tilassa (0 = rajaton)")

    # capture
    p_cap = sub.add_parser("capture", help="Kaappaa aktiivisten kanavien aaltomuodot (CSV + PNG)")
    p_cap.add_argument("name", nargs="?", default=None, help="Nimi tiedostoille")
    p_cap.add_argument("--ch", nargs="+", help="Kaapattavat kanavat (oletus: kaikki päällä olevat)")
    p_cap.add_argument("--single", action="store_true", help="Tee SINGLE-liipaisu ennen lukua")
    p_cap.add_argument("--fft", action="store_true", help="Lisää kuvaajaan FFT-taajuusspektri")
    p_cap.add_argument("--shot", action="store_true", help="Tallenna samalla myös skoopin ruudunkaappaus")
    p_cap.add_argument("--dir", "-d", help="Kohdekansio (oletus: data/)")

    # report
    p_rep = sub.add_parser("report", help="Luo täydellinen labraraportti (ruutu + käyrät + mittaukset + Markdown)")
    p_rep.add_argument("name", help="Raportin nimi (esim. tilt_eq_bass_boost)")
    p_rep.add_argument("--ch", nargs="+", help="Kanavat (oletus: kaikki päällä olevat)")
    p_rep.add_argument("--single", action="store_true", help="Tee SINGLE-liipaisu ennen raporttia")
    p_rep.add_argument("--fft", action="store_true", help="Lisää FFT-spektri aaltomuotokuvaajaan")
    p_rep.add_argument("--dir", "-d", help="Raporttien juurikansio (oletus: reports/)")

    # preset
    p_pre = sub.add_parser("preset", help="Hallitse ja lataa valmiita tai omia mittauspresettejä")
    pre_sub = p_pre.add_subparsers(dest="preset_action", required=True)
    pre_sub.add_parser("list", help="Listaa kaikki saatavilla olevat presetit")
    p_pre_show = pre_sub.add_parser("show", help="Näytä presetin asetukset ja koepisteiden kytkentäohje")
    p_pre_show.add_argument("name", help="Presetin nimi tai polku JSON-tiedostoon")
    p_pre_load = pre_sub.add_parser("load", help="Lataa preset skoopille")
    p_pre_load.add_argument("name", help="Presetin nimi tai polku JSON-tiedostoon")
    p_pre_load.add_argument("--shot", nargs="?", const="__AUTO__", default=None, help="Ota kuvakaappaus latauksen jälkeen")
    p_pre_load.add_argument("--dir", help="Kuvakaappauksen tallennuskansio")
    p_pre_save = pre_sub.add_parser("save", help="Tallenna skoopin nykyiset 4 kanavan asetukset presetiksi")
    p_pre_save.add_argument("name", help="Uuden presetin nimi")
    p_pre_save.add_argument("--desc", default="", help="Kuvaus presetille")

    # shell
    sub.add_parser("shell", help="Interaktiivinen rtb>-tila (pitää USB-yhteyden auki)")

    return parser


def dispatch(args, existing_scope=None):
    cmd = args.command
    if cmd == "status":
        cmd_status(args, existing_scope)
    elif cmd in ("auto", "run", "stop", "single"):
        cmd_simple_acq(args, existing_scope)
    elif cmd == "ch":
        cmd_channel(args, existing_scope)
    elif cmd == "time":
        cmd_timebase(args, existing_scope)
    elif cmd == "trig":
        cmd_trigger(args, existing_scope)
    elif cmd == "measure":
        cmd_measure(args, existing_scope)
    elif cmd == "shot":
        cmd_shot(args, existing_scope)
    elif cmd == "capture":
        cmd_capture(args, existing_scope)
    elif cmd == "report":
        cmd_report(args, existing_scope)
    elif cmd == "preset":
        cmd_preset(args, existing_scope)
    elif cmd == "shell":
        if existing_scope is not None:
            print_info("Olet jo interaktiivisessa tilassa.")
        else:
            cmd_shell(args)


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        dispatch(args)
    except Exception as e:
        print_err(str(e))
        sys.exit(1)


if __name__ == "__main__":
    main()
