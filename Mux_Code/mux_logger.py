#!/usr/bin/env python3.12
"""Frost sensor logger for two sensors on the mux.

Switches between the sensors, reads Cp and D from the LCR meter, and saves two
CSV files in a new run_YYYYMMDD_HHMMSS folder wherever the terminal is open.

Run it with: py -3.12 mux_logger.py
"""
import os
import sys


def _relaunch_if_wrong_python():
    """Restart under Python 3.12 if this Python is missing the libraries."""
    try:
        import comtypes   # noqa: F401
        import serial     # noqa: F401
        return
    except ImportError as e:
        problem = str(e)

    if os.environ.get("_MUX_RELAUNCHED"):
        sys.exit(f"\n{problem}\n"
                 f"py -3.12 is missing it too. Install it with:\n"
                 f"    py -3.12 -m pip install pyserial comtypes\n")

    import shutil
    import subprocess
    launcher = shutil.which("py")
    if launcher is None:
        sys.exit(f"\n{problem}\n"
                 f"This Python ({sys.executable}) cannot run the logger and the py\n"
                 f"launcher was not found. Start it with the Python that has comtypes.\n")

    print(f"[{os.path.basename(sys.executable)} is missing a library "
          f"- relaunching under py -3.12]", flush=True)
    return sys.exit(subprocess.run(
        [launcher, "-3.12", os.path.abspath(__file__)] + sys.argv[1:],
        env=dict(os.environ, _MUX_RELAUNCHED="1"),
    ).returncode)


if __name__ == "__main__":
    _relaunch_if_wrong_python()

import csv
import time
from datetime import datetime
import statistics as st

import serial
from serial.tools import list_ports
import comtypes.client as cc
import comtypes.gen.VisaComLib as VisaComLib

# Lets the emojis print when the output is sent to a file.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ============================== SETTINGS ==============================
# --- Connections ---
VISA_ADDRESS = "USB0::0x2A8D::0x2F01::MY54412574::0::INSTR"   # LCR meter
MUX_PORT = "COM3"              # Arduino port, or None to find it automatically

# --- Change these for each run ---
CHANNELS = [1, 2]              # sensors to read; must exist in mux_select.cpp
CHANNEL_NAMES = {1: "sensor1", 2: "sensor2"}   # names used in the CSV
SWEEP_FREQUENCIES = [10000, 300000]   # Hz
LOG_INTERVAL_S = 15.0          # time between sweeps; one sweep takes about 6 s now
TOTAL_DURATION_S = 60.0 * 5.0  # run length (60 * minutes)

# --- Timing of each reading ---
FREQ_SETTLE_S = 0.8            # wait after changing frequency
MUX_SETTLE_S = 0.5             # wait after switching sensors; lower could read the previous sensor
NUM_SAMPLES = 3                # readings averaged at each frequency
SAMPLE_BUDGET_S = 0.7          # max time to collect those readings
SAMPLE_DELAY_S = 0.05          # wait between readings

# --- Meter settings ---
APERTURE = "MED"               # measurement speed: SHOR, MED or LONG (slower = less noise)
AVERAGING = 1                  # readings the meter averages into one
CABLE_LENGTH_M = 1             # 0, 1, 2 or 4; must match the real cable. Redo OPEN/SHORT if changed
USE_BUS_TRIGGER = False        # keep False; True was noisier
TRIGGER_TIMEOUT_MS = 10000     # how long to wait for the meter to answer

# --- Reference capacitor (not installed, keep False) ---
# Subtracts the drift of a fixed capacitor on channel 3 from both sensors.
APPLY_REFERENCE_CORRECTION = False
REFERENCE_CHANNEL = 3
REF_BASELINE_SWEEPS = 3        # first sweeps, used as the zero-drift baseline
REF_SMOOTH_SWEEPS = 5          # sweeps averaged to smooth the reference
# ======================================================================


# Estimated time for one sweep.
_EST_PER_CHANNEL_S = len(SWEEP_FREQUENCIES) * (FREQ_SETTLE_S + SAMPLE_BUDGET_S) + MUX_SETTLE_S
_EST_PER_SWEEP_S = _EST_PER_CHANNEL_S * len(CHANNELS)

# USB ids of common UNO boards.
_ARDUINO_VIDS = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}


# --------------------------------------------------------------- mux
def find_arduino_port():
    """Return the Arduino's COM port."""
    ports = list(list_ports.comports())
    if not ports:
        raise RuntimeError("No serial ports at all - is the Arduino plugged in?")
    hits = [p for p in ports if p.vid in _ARDUINO_VIDS]
    if len(hits) == 1:
        print(f"Found Arduino on {hits[0].device} ({hits[0].description})")
        return hits[0].device
    listing = "\n".join(f"    {p.device} - {p.description}" for p in ports)
    if not hits:
        raise RuntimeError(
            "No Arduino found. Ports available:\n" + listing +
            "\nSet MUX_PORT at the top of mux_logger.py to the right one."
        )
    raise RuntimeError(
        "More than one Arduino found:\n" + listing +
        "\nSet MUX_PORT at the top of mux_logger.py to pick one."
    )


class Mux:
    """The Arduino running mux_select.cpp."""

    def __init__(self, port=None, baud=115200):
        port = port or find_arduino_port()
        self.ser = serial.Serial(port, baud, timeout=2)
        time.sleep(2.0)                 # the UNO resets when the port opens
        self.ser.reset_input_buffer()
        self.port = port

    def select(self, ch, settle=MUX_SETTLE_S):
        """Connect channel ch to the meter (0 = all grounded)."""
        self.ser.write(f"{ch}\n".encode())
        reply = self.ser.readline().decode().strip()
        if reply != f"CH {ch}":
            raise RuntimeError(f"Mux did not confirm channel {ch}: {reply!r}")
        time.sleep(settle)

    def close(self):
        try:
            self.select(0, settle=0)
        finally:
            self.ser.close()


# --------------------------------------------------------------- LCR
def connect_lcr():
    rm = cc.CreateObject("VISA.GlobalRM", interface=VisaComLib.IResourceManager)
    lcr = cc.CreateObject("VISA.BasicFormattedIO", interface=VisaComLib.IFormattedIO488)
    print(f"Connecting to keysight meter: {VISA_ADDRESS}")
    lcr.IO = rm.Open(VISA_ADDRESS)
    lcr.IO.Timeout = TRIGGER_TIMEOUT_MS

    time.sleep(0.5)
    lcr.WriteString("*CLS\n", True)
    time.sleep(0.2)

    # OPEN/SHORT is done on the meter itself. verify_lcr_state checks that it is on.
    lcr.WriteString(":FUNC:IMP CPD\n", True)   # measure Cp and D
    lcr.WriteString(":VOLT 1.5\n", True)       # drive voltage; change it in _STATE_CHECKS too
    lcr.WriteString(f":CORR:LENG {CABLE_LENGTH_M}\n", True)
    lcr.WriteString(f":APER {APERTURE},{AVERAGING}\n", True)
    lcr.WriteString(":TRIG:DEL 0\n", True)     # no trigger delay
    lcr.WriteString(":AMPL:ALC OFF\n", True)   # automatic level control off
    lcr.WriteString(":BIAS:STAT OFF\n", True)  # no DC bias

    if USE_BUS_TRIGGER:
        lcr.WriteString(":TRIG:SOUR BUS\n", True)
        lcr.WriteString(":INIT:CONT ON\n", True)
        print(" Trigger source: BUS (switch -> settle -> trigger -> read)")
    else:
        lcr.WriteString(":TRIG:SOUR INT\n", True)
        lcr.WriteString(":INIT:CONT ON\n", True)
        print(" Trigger source: INTERNAL (free running) - readings may predate a mux switch")
    time.sleep(0.2)

    verify_lcr_state(lcr)
    measure_read_time(lcr)

    return lcr


def ask_lcr(lcr, query):
    """Send a query and return the answer, or "?" if there is none."""
    try:
        lcr.WriteString(query + "\n", True)
        return lcr.ReadString().strip()
    except Exception:
        try:
            lcr.WriteString("*CLS\n", True)
        except Exception:
            pass
        return "?"


# query, label, expected value (None = just print it)
_STATE_CHECKS = [
    (":APER?",               "aperture,averaging",  None),   # set in verify_lcr_state
    (":TRIG:DEL?",           "trigger delay, s",    "0"),
    (":AMPL:ALC?",           "ALC",                 "0"),
    (":BIAS:STAT?",          "DC bias",             "0"),
    (":VOLT?",               "drive level, V",      "1.5"),
    (":FUNC:IMP:RANG:AUTO?", "autorange",           None),
    (":CORR:LENG?",          "cable length, m",     None),   # set in verify_lcr_state
    (":CORR:OPEN:STAT?",     "OPEN correction on",  "1"),
    (":CORR:SHOR:STAT?",     "SHORT correction on", "1"),
]


def verify_lcr_state(lcr):
    """Print the meter settings and warn if any are wrong."""
    print(" Meter state:")
    wrong = []
    for query, label, expected in _STATE_CHECKS:
        if query == ":APER?":
            expected = f"{APERTURE},{AVERAGING}"
        elif query == ":CORR:LENG?":
            expected = str(CABLE_LENGTH_M)
        answer = ask_lcr(lcr, query)
        flag = ""
        if expected is not None and answer != "?":
            try:
                ok = abs(float(answer) - float(expected)) < 1e-9
            except ValueError:
                ok = answer.upper().replace(" ", "").startswith(expected.upper())
            if not ok:
                flag = f"   <-- expected {expected}"
                wrong.append(f"{label} is {answer}, wanted {expected}")
        print(f"   {label:<21} {answer}{flag}")
    if wrong:
        print(" \u26a0\ufe0f  The meter did not take: " + "; ".join(wrong))
    return wrong


def measure_read_time(lcr, n=5):
    """Time a few readings and warn if NUM_SAMPLES will not fit."""
    lcr.WriteString(f":FREQ {SWEEP_FREQUENCIES[0]}\n", True)
    time.sleep(FREQ_SETTLE_S)
    ask_lcr(lcr, ":FETC?")        # discard the first reading
    t0 = time.monotonic()
    for _ in range(n):
        ask_lcr(lcr, ":FETC?")
    per_read = (time.monotonic() - t0) / n
    needed = NUM_SAMPLES * per_read + (NUM_SAMPLES - 1) * SAMPLE_DELAY_S
    print(f" One reading takes {per_read:.3f} s, so NUM_SAMPLES = {NUM_SAMPLES} "
          f"needs {needed:.2f} s of the {SAMPLE_BUDGET_S:.2f} s SAMPLE_BUDGET_S.")
    if needed > SAMPLE_BUDGET_S:
        fits = max(1, int((SAMPLE_BUDGET_S + SAMPLE_DELAY_S) / (per_read + SAMPLE_DELAY_S)))
        print(f" \u26a0\ufe0f  Only {fits} reading(s) per frequency will fit, so stdev will be "
              f"meaningless. Check the meter state above, or raise SAMPLE_BUDGET_S "
              f"to {needed + 0.1:.1f} s and LOG_INTERVAL_S with it.")
    return per_read


def lcr_settings(lcr, freq_hz):
    lcr.WriteString(f":FREQ {freq_hz}\n", True)


def read_lcr_data(lcr):
    if USE_BUS_TRIGGER:
        lcr.WriteString(":TRIG:IMM\n", True)   # take one measurement
        lcr.WriteString("*OPC?\n", True)       # wait until it is done
        lcr.ReadString()
    lcr.WriteString(":FETC?\n", True)
    result = lcr.ReadString().strip()
    values = result.split(",")
    if len(values) < 2:
        raise ValueError(f"Unexpected response: {result!r}")
    if len(values) >= 3 and int(float(values[2])) != 0:
        raise ValueError(f"Measurement status {values[2]} (overload / not ready)")
    capacitance_fF = float(values[0]) * 1e15
    dissipation_factor = float(values[1])
    return capacitance_fF, dissipation_factor


_short_sample_warned = False


def sample_stats(lcr, freq_hz, num_samples=NUM_SAMPLES, delay=SAMPLE_DELAY_S):
    """Take a few readings at one frequency. Returns mean Cp, mean D, their SDs and the count."""
    lcr_settings(lcr, freq_hz)
    time.sleep(FREQ_SETTLE_S)
    deadline = time.monotonic() + SAMPLE_BUDGET_S
    cp_readings, d_readings = [], []
    last_error = None
    attempts = 0
    while len(cp_readings) < num_samples and time.monotonic() < deadline:
        if attempts:
            time.sleep(delay)
        attempts += 1
        try:
            cp, d = read_lcr_data(lcr)
            cp_readings.append(cp)
            d_readings.append(d)
        except Exception as e:
            last_error = e
    if not cp_readings:
        print(f" ⚠️  No valid readings at {freq_hz/1000:.1f} kHz "
              f"({attempts} attempts): {last_error!r}")
        return None, None, None, None, 0
    if last_error is not None:
        print(f" ⚠️  {attempts - len(cp_readings)} failed read(s) at "
              f"{freq_hz/1000:.1f} kHz, last: {last_error!r}")
    global _short_sample_warned
    if len(cp_readings) < num_samples and not _short_sample_warned:
        _short_sample_warned = True
        elapsed = time.monotonic() - (deadline - SAMPLE_BUDGET_S)
        print(f" \u26a0\ufe0f  Only {len(cp_readings)} of {num_samples} readings fit at "
              f"{freq_hz/1000:.1f} kHz ({attempts} attempt(s) in {elapsed:.2f} s). "
              f"Said once per run; watch the n column for the rest.")
    avg_cp1 = st.mean(cp_readings)
    avg_d1 = st.mean(d_readings)
    stdev_cp1 = st.stdev(cp_readings) if len(cp_readings) > 1 else 0.0
    stdev_d1 = st.stdev(d_readings) if len(d_readings) > 1 else 0.0
    return avg_cp1, avg_d1, stdev_cp1, stdev_d1, len(cp_readings)


# --------------------------------------------------------------- statistics
def drift_slope(points):
    """Straight-line slope, per sweep."""
    n = len(points)
    if n < 2:
        return 0.0
    xs = [i for i, _ in points]
    ys = [v for _, v in points]
    mx, my = st.mean(xs), st.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx


def total_drift(points):
    """Slope times the number of sweeps."""
    if len(points) < 2:
        return 0.0
    return drift_slope(points) * (points[-1][0] - points[0][0])


def fmt_cell(value, spec, width):
    """Format a table value, or n/a if there is none."""
    return format(value, spec) if value is not None else f"{'n/a':>{width}}"


def _channel_stats(sweeps, freq):
    """Whole-run stats for one channel at one frequency."""
    cp_points = [(i, s[freq][0]) for i, s in enumerate(sweeps) if s[freq][0] is not None]
    d_points = [(i, s[freq][1]) for i, s in enumerate(sweeps) if s[freq][1] is not None]
    cp_values = [v for _, v in cp_points]
    d_values = [v for _, v in d_points]
    return {
        "mean_cp_fF": st.mean(cp_values) if cp_values else None,
        "mean_d": st.mean(d_values) if d_values else None,
        "stdev_cp_fF": st.stdev(cp_values) if len(cp_values) > 1 else (0.0 if cp_values else None),
        "stdev_d": st.stdev(d_values) if len(d_values) > 1 else (0.0 if d_values else None),
        "range_cp_fF": max(cp_values) - min(cp_values) if cp_values else None,
        "range_d": max(d_values) - min(d_values) if d_values else None,
        "drift_cp_fF": total_drift(cp_points) if len(cp_points) > 1 else None,
        "slope_cp_fF_drift": drift_slope(cp_points) if len(cp_points) > 1 else None,
        "drift_d": total_drift(d_points) if len(d_points) > 1 else None,
        "slope_d_drift": drift_slope(d_points) if len(d_points) > 1 else None,
        "n_sweeps": len(cp_values),
    }


def write_overall_stats(results_by_channel, sweep_frequencies, csv_name, tag="RAW DATA"):
    """Save and print the whole-run stats."""
    overall = {}
    for ch, sweeps in results_by_channel.items():
        if not sweeps:
            continue
        overall[ch] = {freq: _channel_stats(sweeps, freq) for freq in sweep_frequencies}

    with open(csv_name, "w", newline="") as overall_file:
        writer = csv.writer(overall_file)
        writer.writerow([
            "channel", "channel_name", "freq_Hz", "n_sweeps",
            "mean_Cp_fF", "stdev_Cp_fF", "range_Cp_fF", "drift_Cp_fF", "slope_Cp_fF_drift",
            "mean_D", "stdev_D", "range_D", "drift_D", "slope_D_drift",
        ])
        for ch in sorted(overall):
            for freq in sweep_frequencies:
                s = overall[ch][freq]
                writer.writerow([
                    ch, CHANNEL_NAMES.get(ch, ""), freq, s["n_sweeps"],
                    s["mean_cp_fF"], s["stdev_cp_fF"], s["range_cp_fF"],
                    s["drift_cp_fF"], s["slope_cp_fF_drift"],
                    s["mean_d"], s["stdev_d"], s["range_d"],
                    s["drift_d"], s["slope_d_drift"],
                ])

    print(f"\nOverall CSV log generated successfully: {csv_name}")

    # Print the summary tables
    W = 92
    HDR = (f"{'Frequency':>10} | {'Mean':>12} | {'Stdev':>11} | {'Range':>11} | "
           f"{'Drift':>12} | {'Slope':>12} | {'Swps':>6}")
    RULE = (f"{'-'*10}-+-{'-'*12}-+-{'-'*11}-+-{'-'*11}-+-"
            f"{'-'*12}-+-{'-'*12}-+-{'-'*6}")
    ERR = (f"{'ERROR':>12} | {'ERROR':>11} | {'ERROR':>11} | "
           f"{'ERROR':>12} | {'ERROR':>12}")

    for ch in sorted(overall):
        label = f"CH {ch} - {CHANNEL_NAMES.get(ch, '')}"
        print()
        print("=" * W)
        print(f"{label}  |  CAPACITANCE (Cp) - fF, slope in fF/sweep | {tag}".center(W))
        print(HDR)
        print(RULE)
        for freq in sweep_frequencies:
            s = overall[ch][freq]
            f_label = f"{freq/1000:.1f} kHz"
            if s["mean_cp_fF"] is not None:
                print(
                    f"{f_label:>10} | {s['mean_cp_fF']:12.2f} | {s['stdev_cp_fF']:11.2f} | "
                    f"{s['range_cp_fF']:11.2f} | {fmt_cell(s['drift_cp_fF'], '+12.2f', 12)} | "
                    f"{fmt_cell(s['slope_cp_fF_drift'], '+12.3f', 12)} | {s['n_sweeps']:>6}"
                )
            else:
                print(f"{f_label:>10} | {ERR} | {s['n_sweeps']:>6}")

        print("-" * W)
        print(f"{label}  |  DISSIPATION FACTOR (D) - slope in D/sweep | {tag}".center(W))
        print(HDR)
        print(RULE)
        for freq in sweep_frequencies:
            s = overall[ch][freq]
            f_label = f"{freq/1000:.1f} kHz"
            if s["mean_d"] is not None:
                print(
                    f"{f_label:>10} | {s['mean_d']:12.6f} | {s['stdev_d']:11.2e} | "
                    f"{s['range_d']:11.2e} | {fmt_cell(s['drift_d'], '+12.2e', 12)} | "
                    f"{fmt_cell(s['slope_d_drift'], '+12.2e', 12)} | {s['n_sweeps']:>6}"
                )
            else:
                print(f"{f_label:>10} | {ERR} | {s['n_sweeps']:>6}")
        print("=" * W)

    return overall


def reference_drift(ref_history, freq):
    """How far the reference has drifted from its first few sweeps, as (Cp, D)."""
    cps = [c for c, _ in ref_history[freq] if c is not None]
    ds = [d for _, d in ref_history[freq] if d is not None]
    if len(cps) < REF_BASELINE_SWEEPS or len(ds) < REF_BASELINE_SWEEPS:
        return None, None
    d_cp = st.mean(cps[-REF_SMOOTH_SWEEPS:]) - st.mean(cps[:REF_BASELINE_SWEEPS])
    d_d = st.mean(ds[-REF_SMOOTH_SWEEPS:]) - st.mean(ds[:REF_BASELINE_SWEEPS])
    return d_cp, d_d


def corrected(value, drift):
    """Value minus the reference drift."""
    if value is None or drift is None:
        return None
    return value - drift


# --------------------------------------------------------------- main
def main():
    lcr = None
    mux = None
    overall_csv_name = None
    sweep_csv_name = None
    results_by_channel = {ch: [] for ch in CHANNELS}
    results_corr_by_channel = {ch: [] for ch in CHANNELS}
    ref_history = {f: [] for f in SWEEP_FREQUENCIES}
    any_rows = False

    sweep_frequencies = SWEEP_FREQUENCIES
    run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_dir = "run_" + run_timestamp

    print(f"Running on Python {sys.version.split()[0]}  ({sys.executable})")
    print(f"Estimated time per full sweep: {_EST_PER_SWEEP_S:.1f} s "
          f"({len(CHANNELS)} channels x {len(sweep_frequencies)} frequencies)")
    if _EST_PER_SWEEP_S > LOG_INTERVAL_S:
        print(f" ⚠️  That is longer than LOG_INTERVAL_S = {LOG_INTERVAL_S:.0f} s. "
              f"Every sweep will overrun. Raise the interval or drop a frequency.")

    if APPLY_REFERENCE_CORRECTION and REFERENCE_CHANNEL not in CHANNELS:
        sys.exit(f"\nAPPLY_REFERENCE_CORRECTION is True but channel "
                 f"{REFERENCE_CHANNEL} is not in CHANNELS = {CHANNELS}.\n"
                 f"Either add {REFERENCE_CHANNEL} to CHANNELS (and fit the 2 pF "
                 f"C0G, and raise N_CHANNELS in mux_select.cpp), or set\n"
                 f"APPLY_REFERENCE_CORRECTION = False.\n")

    try:
        # Connect first, so a failed start does not leave an empty folder.
        mux = Mux(MUX_PORT)
        print(f"Mux ready on {mux.port}")
        lcr = connect_lcr()

        os.makedirs(base_dir, exist_ok=True)
        sweep_csv_name = os.path.join(base_dir, f"sweep_data_{run_timestamp}.csv")
        overall_csv_name = os.path.join(base_dir, f"whole_run_data_{run_timestamp}.csv")

        # CSV header (one row per sensor per sweep)
        header = ["sweep", "channel", "channel_name", "timestamp_s"]
        for f in sweep_frequencies:
            f_kHz = f"{f/1000:.0f}kHz"
            header.extend([f"cp_{f_kHz}_fF", f"d_{f_kHz}",
                           f"stdev_cp_{f_kHz}_fF", f"stdev_d_{f_kHz}",
                           f"sample_size_{f_kHz}"])
            if APPLY_REFERENCE_CORRECTION:
                header.extend([f"cp_{f_kHz}_corr_fF", f"d_{f_kHz}_corr",
                               f"ref_drift_cp_{f_kHz}_fF"])
        header.extend(["channel_duration_s", "sweep_duration_s", "interval_overrun_s"])
        with open(sweep_csv_name, "w", newline="") as sweep_file:
            csv.writer(sweep_file).writerow(header)

        print(f"\nSweep CSV log generated successfully: {sweep_csv_name}")

        t0 = time.monotonic()
        next_sweep_deadline = t0
        sweep_index = 0

        with open(sweep_csv_name, "a", newline="") as sweep_file:
            writer = csv.writer(sweep_file)

            W = 88
            print()
            print("=" * W)
            print(f"DURATION TIME: {TOTAL_DURATION_S:.0f} s")

            while True:
                sweep_start = time.monotonic()
                if sweep_start - t0 >= TOTAL_DURATION_S:
                    print(f"\n✅ Reached {TOTAL_DURATION_S:.0f} s. Ending the run.")
                    break
                sweep_index += 1

                # Read every sensor
                sweep_rows = []     # (channel, time, results, duration)
                for ch in CHANNELS:
                    mux.select(ch)
                    channel_start = time.monotonic()
                    channel_time = channel_start - t0

                    per_freq = {}
                    for freq in sweep_frequencies:
                        per_freq[freq] = sample_stats(lcr, freq_hz=freq)

                    sweep_rows.append((ch, channel_time, per_freq,
                                       time.monotonic() - channel_start))
                    results_by_channel[ch].append(per_freq)

                mux.select(0)   # ground both sensors between sweeps

                # Reference correction (only if turned on)
                drift = {f: (None, None) for f in sweep_frequencies}
                if APPLY_REFERENCE_CORRECTION:
                    ref_row = next((r for r in sweep_rows if r[0] == REFERENCE_CHANNEL), None)
                    if ref_row is not None:
                        for freq in sweep_frequencies:
                            ref_history[freq].append(ref_row[2][freq][:2])
                        for freq in sweep_frequencies:
                            drift[freq] = reference_drift(ref_history, freq)

                for ch, _, per_freq, _ in sweep_rows:
                    results_corr_by_channel[ch].append({
                        f: (corrected(per_freq[f][0], drift[f][0]),
                            corrected(per_freq[f][1], drift[f][1]),
                            None, None, per_freq[f][4])
                        for f in sweep_frequencies})

                # Print this sweep
                print()
                print("=" * W)
                print(f"SWEEP {sweep_index} | t = {sweep_start - t0:.1f} s")
                print("-" * W)
                print(f"{'Channel':>16} | {'Frequency':>10} | {'Cp raw (fF)':>13} | "
                      f"{'Cp corr (fF)':>13} | {'D corr':>11} | {'n':>3}")
                print(f"{'-'*16}-+-{'-'*10}-+-{'-'*13}-+-{'-'*13}-+-{'-'*11}-+-{'-'*3}")
                for ch, _, per_freq, _ in sweep_rows:
                    name = f"{ch} {CHANNEL_NAMES.get(ch, '')}"
                    for freq in sweep_frequencies:
                        cp_val, d_val, _, _, n_val = per_freq[freq]
                        d_cp, d_d = drift[freq]
                        cp_c, d_c = corrected(cp_val, d_cp), corrected(d_val, d_d)
                        f_label = f"{freq/1000:.1f} kHz"
                        raw_s = f"{cp_val:13.2f}" if cp_val is not None else f"{'ERROR':>13}"
                        cor_s = f"{cp_c:13.2f}" if cp_c is not None else f"{'--':>13}"
                        dc_s = f"{d_c:11.6f}" if d_c is not None else f"{'--':>11}"
                        print(f"{name:>16} | {f_label:>10} | {raw_s} | {cor_s} | "
                              f"{dc_s} | {n_val:>3}")
                        name = ""
                if APPLY_REFERENCE_CORRECTION:
                    shown = [f"{f/1000:.0f}k {drift[f][0]:+.2f}" for f in sweep_frequencies
                             if drift[f][0] is not None]
                    print(f"{'ref drift (fF)':>16} | " +
                          ("  ".join(shown) if shown else
                           f"warming up - needs {REF_BASELINE_SWEEPS} sweeps"))
                print("=" * W)

                # Time left until the next sweep
                next_sweep_deadline += LOG_INTERVAL_S
                sleep_time = next_sweep_deadline - time.monotonic()
                interval_overrun_s = max(0.0, -sleep_time)
                sweep_duration_s = time.monotonic() - sweep_start

                # Save one row per sensor
                for ch, channel_time, per_freq, channel_duration_s in sweep_rows:
                    row = [sweep_index, ch, CHANNEL_NAMES.get(ch, ""), round(channel_time, 3)]
                    for freq in sweep_frequencies:
                        cp_val, d_val, sd_cp, sd_d, n_val = per_freq[freq]
                        row.extend([
                            round(cp_val, 3) if cp_val is not None else None,
                            round(d_val, 8) if d_val is not None else None,
                            round(sd_cp, 4) if sd_cp is not None else None,
                            round(sd_d, 9) if sd_d is not None else None,
                            n_val,
                        ])
                        if APPLY_REFERENCE_CORRECTION:
                            d_cp, d_d = drift[freq]
                            cp_c, d_c = corrected(cp_val, d_cp), corrected(d_val, d_d)
                            row.extend([
                                round(cp_c, 3) if cp_c is not None else None,
                                round(d_c, 8) if d_c is not None else None,
                                round(d_cp, 3) if d_cp is not None else None,
                            ])
                    row.extend([round(channel_duration_s, 3),
                                round(sweep_duration_s, 3),
                                round(interval_overrun_s, 5)])
                    writer.writerow(row)
                sweep_file.flush()
                any_rows = True

                # Wait for the next sweep
                if sleep_time < 0:
                    print(f"⚠️ Warning: full sweep exceeded {LOG_INTERVAL_S:.0f} seconds.")
                    next_sweep_deadline = time.monotonic()
                else:
                    time.sleep(sleep_time)

    except KeyboardInterrupt:
        print("\n🛑 Run safely terminated by user via Ctrl+C.")
    finally:
        # Always ground the sensors, close the meter and save the summary
        print("\n🧹 Disengaging hardware loops and closing master handles safely...")
        if mux is not None:
            try:
                mux.close()
                print(" 🔒 Mux parked with all channels grounded.")
            except Exception as e:
                print(f" ⚠️ Error during mux teardown: {e}")
        if lcr is not None and hasattr(lcr, "IO") and lcr.IO is not None:
            try:
                lcr.WriteString("*CLS\n", True)
                lcr.IO.Close()
                print(" 🔒 Keysight Precision LCR session safely closed.")
            except Exception as e:
                print(f" ⚠️ Error during LCR teardown: {e}")
        if any_rows and overall_csv_name:
            try:
                write_overall_stats(results_by_channel, sweep_frequencies, overall_csv_name)
            except Exception as e:
                print(f" ⚠️ Error writing overall stats: {e!r}")
        if APPLY_REFERENCE_CORRECTION and any_rows and overall_csv_name:
            has_corr = any(s[f][0] is not None for sweeps in results_corr_by_channel.values()
                           for s in sweeps for f in sweep_frequencies)
            if has_corr:
                try:
                    write_overall_stats(
                        results_corr_by_channel, sweep_frequencies,
                        overall_csv_name.replace("whole_run_data_", "whole_run_data_CORR_"),
                        tag="CORR DATA")
                except Exception as e:
                    print(f" ⚠️ Error writing corrected stats: {e!r}")
            else:
                print(f"\n(No CORR DATA summary: the correction needs channel "
                      f"{REFERENCE_CHANNEL} in CHANNELS and at least "
                      f"{REF_BASELINE_SWEEPS} sweeps.)")


if __name__ == "__main__":
    main()
