import sys
import time
import csv
import os
from datetime import datetime
import comtypes.client as cc
import comtypes.gen.VisaComLib as VisaComLib
# import matplotlib.pyplot as plt
import statistics as st

# Connect LCR
def connect_lcr():
    rm = cc.CreateObject("VISA.GlobalRM", interface=VisaComLib.IResourceManager)
    lcr = cc.CreateObject("VISA.BasicFormattedIO", interface=VisaComLib.IFormattedIO488)
    visa_address = "USB0::0x2A8D::0x2F01::MY54412574::0::INSTR"
    print(f"Connecting to keysight meter: {visa_address}")
    lcr.IO = rm.Open(visa_address)
    lcr.IO.Timeout = 1500                            # ms; LONG-aperture reads must not silently time out ***

    time.sleep(0.5)
    lcr.WriteString("*CLS\n", True)
    time.sleep(0.2)
    lcr.WriteString(":FUNC:IMP CPD\n", True)
    lcr.WriteString(":CORR:LENG 1\n", True)          # 0,1,2, or 4 m (round to nearest)***
    lcr.WriteString(":CORR:OPEN:STAT 1\n", True)     # use the stored open correction***
    lcr.WriteString(":CORR:SHOR:STAT 1\n", True)     # use the stored short correction***
    lcr.WriteString(":BIAS:STAT OFF\n", True)        # ***
    lcr.WriteString(":AMPL:ALC OFF\n", True)         # ***
    # lcr.WriteString(":FUNC:IMP:RANG:AUTO OFF\n", True) # ***
    # lcr.WriteString(":FUNC:IMP:RANG 100000\n", True)   # ***
    lcr.WriteString(":VOLT 1.5\n", True)             
    lcr.WriteString(":APER LONG,1\n", True)          
    lcr.WriteString(":DISP:ENAB OFF\n", True)        # ***
    lcr.WriteString(":TRIG:SOUR BUS\n", True)        # computer-triggered ***
    lcr.WriteString(":INIT:CONT ON\n", True)         # keep trigger system armed ***
    time.sleep(0.2)
    
    return lcr

# LCR Settings per frequency
def lcr_settings(lcr, freq_hz):
    lcr.WriteString(f":FREQ {freq_hz}\n", True)
    lcr.WriteString(":INIT\n", True) # re-arm the trigger system ***

# Read LCR
def read_lcr_data(lcr):
    lcr.WriteString("*TRG\n", True)       # trigger a measurement, returns its result, ***
    result = lcr.ReadString().strip()
    values = result.split(",")
    if len(values) < 2:
        raise ValueError(f"Unexpected response: {result!r}")
    if len(values) >= 3 and int(float(values[2])) != 0:
        raise ValueError(f"Measurement status {values[2]} (overload / not ready)")
    capacitance_fF = float(values[0]) * 1e15
    dissipation_factor = float(values[1])
    return capacitance_fF, dissipation_factor

# --- acquisition timing ---
SETTLE_S = 0.2            # after a frequency change, before the first trigger ***
SAMPLE_BUDGET_S = 1.3     # max time collecting readings at one frequency, was 0.7 but LONG readings take ~0.23s each ***
LOG_INTERVAL_S = 10.0 
TOTAL_DURATION_S = 300.0  # in seconds, 5 minutes; adjustable

# Stats for X Samples (Mean, STD. Dev)
def sample_stats(lcr, freq_hz, num_samples=3, delay=0.02):   # was 0.05 delay ***
    '''Increase sample size and change to median from mean to reduce outlier influence if needed'''
    lcr_settings(lcr, freq_hz)
    time.sleep(SETTLE_S)      # ***
    deadline = time.monotonic() + SAMPLE_BUDGET_S        # after the settle, not before ***
    cp_readings, d_readings = [], []
    last_error = None
    attempts = 0
    while len(cp_readings) < num_samples and time.monotonic() < deadline:
        if attempts:
            time.sleep(delay)   # between attempts only, never after the final reading ***
        attempts += 1
        try:
            cp, d = read_lcr_data(lcr)
            cp_readings.append(cp)
            d_readings.append(d)
        except Exception as e:
            lcr.IO.Clear() # clear the I/O buffer after an error ***
            last_error = e      # surfaced below instead of vanishing ***
    if not cp_readings:
        print(f" ⚠️  No valid readings at {freq_hz/1000:.1f} kHz "
              f"({attempts} attempts): {last_error!r}")
        return None, None, None, None, 0
    if last_error is not None:
        print(f" ⚠️  {attempts - len(cp_readings)} failed read(s) at "
              f"{freq_hz/1000:.1f} kHz, last: {last_error!r}")
    avg_cp1 = st.mean(cp_readings)
    avg_d1 = st.mean(d_readings)
    stdev_cp1 = st.stdev(cp_readings) if len(cp_readings) > 1 else 0.0
    stdev_d1 = st.stdev(d_readings) if len(d_readings) > 1 else 0.0
    return avg_cp1, avg_d1, stdev_cp1, stdev_d1, len(cp_readings)

# Drift and its Slope Calculations
def drift_slope(points):  # generic: works for Cp or D
    """Least-squares slope vs sweep index, in units per sweep."""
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

# Total drift = slope * span
def total_drift(points):  # slope x span = total movement across the run
    if len(points) < 2:
        return 0.0
    return drift_slope(points) * (points[-1][0] - points[0][0])

# Dashboard cell formatter: tolerates the None that drift/slope return for a single sweep
def fmt_cell(value, spec, width):
    return format(value, spec) if value is not None else f"{'n/a':>{width}}"

# Overall Stats (Mean, STD. Dev, Drift, Range)
def write_overall_stats(results, sweep_frequencies, csv_name): # results = list of dicts, each dict contains freq: (avg_cp, avg_d, stdev_cp, stdev_d, sample_size)
    """Calculate and write run-wide statistics for each frequency."""
    overall_results = {}

    for freq in sweep_frequencies:
        cp_points = [  # (index, value) pairs: index needed for the total drift calculation
            (i, sweep[freq][0])
            for i, sweep in enumerate(results)
            if sweep[freq][0] is not None
        ]
        d_points = [
            (i, sweep[freq][1])
            for i, sweep in enumerate(results)
            if sweep[freq][1] is not None
        ]
        cp_values = [v for _, v in cp_points]
        d_values = [v for _, v in d_points]

        overall_results[freq] = {
            "mean_cp_fF": st.mean(cp_values) if cp_values else None,
            "mean_d": st.mean(d_values) if d_values else None,
            "stdev_cp_fF": st.stdev(cp_values) if len(cp_values) > 1 else (0.0 if cp_values else None),
            "stdev_d": st.stdev(d_values) if len(d_values) > 1 else (0.0 if d_values else None),
            "range_cp_fF": max(cp_values) - min(cp_values) if cp_values else None,
            "range_d": max(d_values) - min(d_values) if d_values else None,
            # drift needs >= 2 sweeps to mean anything; 1 sweep is "unknown", not "zero" ***
            "drift_cp_fF": total_drift(cp_points) if len(cp_points) > 1 else None,
            "slope_cp_fF_drift": drift_slope(cp_points) if len(cp_points) > 1 else None,
            "drift_d": total_drift(d_points) if len(d_points) > 1 else None,
            "slope_d_drift": drift_slope(d_points) if len(d_points) > 1 else None,
            "n_sweeps": len(cp_values)
        }

    with open(csv_name, "w", newline="") as overall_file:
        writer = csv.writer(overall_file)
        writer.writerow([
            "freq_Hz",
            "n_sweeps",
            "mean_Cp_fF",
            "stdev_Cp_fF",
            "range_Cp_fF",
            "drift_Cp_fF",              
            "slope_Cp_fF_drift",    
            "mean_D",
            "stdev_D",
            "range_D",
            "drift_D",                  
            "slope_D_drift"        
        ])
        for freq in sweep_frequencies:
            stats = overall_results[freq]
            writer.writerow([
                freq,
                stats["n_sweeps"],
                stats["mean_cp_fF"],
                stats["stdev_cp_fF"],
                stats["range_cp_fF"],
                stats["drift_cp_fF"],              
                stats["slope_cp_fF_drift"],    
                stats["mean_d"],
                stats["stdev_d"],
                stats["range_d"],
                stats["drift_d"],                  
                stats["slope_d_drift"]        
            ])

    print(f"\nOverall CSV log generated successfully: {csv_name}")
    # --- UPDATE GRAPHIC DASHBOARD MONITOR --- (for debugging)
    W = 92  # widened for the slope column
    HDR = (f"{'Frequency':>10} | {'Mean':>12} | {'Stdev':>11} | {'Range':>11} | "
           f"{'Drift':>12} | {'Slope':>12} | {'Swps':>6}")
    RULE = (f"{'-'*10}-+-{'-'*12}-+-{'-'*11}-+-{'-'*11}-+-"
            f"{'-'*12}-+-{'-'*12}-+-{'-'*6}")
    ERR = (f"{'ERROR':>12} | {'ERROR':>11} | {'ERROR':>11} | "
           f"{'ERROR':>12} | {'ERROR':>12}")

    # Capacitance (Cp) Table
    print()
    print("=" * W)
    print("CAPACITANCE (Cp) - fF, slope in fF/sweep".center(W))
    print(HDR)
    print(RULE)
    for freq in sweep_frequencies:
        s = overall_results[freq]
        f_label = f"{freq/1000:.1f} kHz"
        if s["mean_cp_fF"] is not None:
            print(
                f"{f_label:>10} | {s['mean_cp_fF']:12.2f} | {s['stdev_cp_fF']:11.2f} | "
                f"{s['range_cp_fF']:11.2f} | {fmt_cell(s['drift_cp_fF'], '+12.2f', 12)} | "
                f"{fmt_cell(s['slope_cp_fF_drift'], '+12.3f', 12)} | {s['n_sweeps']:>6}"
            )
        else:
            print(f"{f_label:>10} | {ERR} | {s['n_sweeps']:>6}")

    # Dissipation Factor (D) Table
    print("-" * W)
    print("DISSIPATION FACTOR (D) - slope in D/sweep".center(W))
    print(HDR)
    print(RULE)
    for freq in sweep_frequencies:
        s = overall_results[freq]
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
    return overall_results

# Plotting
# def plot_results(times, results, sweep_frequencies):
#     return

# Main
def main():
    lcr = None
    overall_csv_name = None
    times, results = [], []
    sweep_frequencies = [10000, 25000, 50000, 100000, 200000, 300000] # Dictionary
    run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_dir = f"run_{run_timestamp}"

    try:
        os.makedirs(base_dir, exist_ok=True)
        lcr = connect_lcr()

        sweep_csv_name = os.path.join(base_dir, f"sweep_data_{run_timestamp}.csv")
        overall_csv_name = os.path.join(base_dir, f"whole_run_data_{run_timestamp}.csv")

        # Create CSV header
        header = ["timestamp_s"]
        for f in sweep_frequencies:
            f_kHz = f"{f/1000:.0f}kHz"
            header.extend([f"cp_{f_kHz}_fF", f"d_{f_kHz}", f"stdev_cp_{f_kHz}_fF", f"stdev_d_{f_kHz}", f"sample_size_{f_kHz}"])
        header.extend(["sweep_duration_s", "interval_overrun_s"])
        with open(sweep_csv_name, "w", newline="") as sweep_file:
            writer = csv.writer(sweep_file)
            writer.writerow(header)

        print(f"\nSweep CSV log generated successfully: {sweep_csv_name}")
        
        t0 = time.monotonic()
        next_sweep_deadline = t0
        row_count = 0

        with open(sweep_csv_name, "a", newline="") as sweep_file:
            writer = csv.writer(sweep_file)

            W = 64
            print()
            print("=" * W)
            print(f"DURATION TIME: {TOTAL_DURATION_S:.0f} s")

            while True:
                sweep_start = time.monotonic()
                current_time = sweep_start - t0
                if current_time >= TOTAL_DURATION_S:
                    print(f"\n✅ Reached {TOTAL_DURATION_S:.0f} s. Ending the run.")
                    break
                row_count += 1

                # --- EXECUTE SWEEP AND GATHER PER SWEEP DATA ---
                per_sweep_results = {}
                for freq in sweep_frequencies:
                    avg_cp, avg_d, stdev_cp, stdev_d, sample_size = sample_stats(lcr, freq_hz=freq, num_samples=3)
                    per_sweep_results[freq] = (avg_cp, avg_d, stdev_cp, stdev_d, sample_size)

                # --- UPDATE GRAPHIC DASHBOARD MONITOR --- (for debugging)
                W = 64
                print()
                print("=" * W)
                print(f"TIME MARKER: {current_time:.1f} s | Row: {row_count}")
                print("-" * W)
                print(f"{'Frequency':>12} | {'Capacitance (Cp)':>18} | {'Dissipation (D)':>17} | {'Samples':>8}")
                print(f"{'-'*12}-+-{'-'*18}-+-{'-'*17}-+-{'-'*8}")
                for freq in sweep_frequencies:
                    cp_val, d_val, stdev_cp_val, stdev_d_val, sample_size_val = per_sweep_results[freq]
                    f_label = f"{freq/1000:.1f} kHz"
                    if cp_val is not None and d_val is not None:
                        print(f"{f_label:>12} | {cp_val:15.2f} fF | {d_val:17.6f} | {sample_size_val:>8}")
                    else:
                        print(f"{f_label:>12} | {'ERROR':>18} | {'ERROR':>17} | {sample_size_val:>8}")
                print("=" * W)

                # --- WRITE SYNCHRONIZED MATRIX ROW OUT TO CSV ---
                row_data = [round(current_time, 3)]
                for freq in sweep_frequencies:
                    cp_val, d_val, stdev_cp_val, stdev_d_val, sample_size_val = per_sweep_results[freq]
                    row_data.extend([round(cp_val, 3) if cp_val is not None else None,
                                        round(d_val, 8) if d_val is not None else None,        # was 5
                                        round(stdev_cp_val, 4) if stdev_cp_val is not None else None,
                                        round(stdev_d_val, 9) if stdev_d_val is not None else None,  # was 5
                                        sample_size_val])

                times.append(current_time)  # plot
                results.append(per_sweep_results)  # plot

                # --- OVERHEAD TIMING CORRECTOR ---
                next_sweep_deadline += LOG_INTERVAL_S
                sleep_time = next_sweep_deadline - time.monotonic()
                interval_overrun_s = max(0.0, -sleep_time) # when sleep_time < 0, we have an overrun
                sweep_duration_s = time.monotonic() - sweep_start  # acquisition + dashboard; excludes the CSV write below

                # --- LOG OVERHEAD TIMING CORRECTOR AND REST OF row_data---
                row_data.extend([round(sweep_duration_s, 3),
                                round(interval_overrun_s, 5)])
                writer.writerow(row_data)
                sweep_file.flush()  # Ensure data is written to disk immediately

                # --- BACK TO TIMING CORRECTOR ---
                if sleep_time < 0:
                    print(f"⚠️ Warning: LCR sweep time exceeded {LOG_INTERVAL_S:.0f} seconds.")
                    next_sweep_deadline = time.monotonic()
                else:
                    time.sleep(sleep_time)
    
    except KeyboardInterrupt:
        print("\n🛑 Run safely terminated by user via Ctrl+C.")
    finally:
        # GRACEFUL TEARDOWN SYSTEM FOR HARDWARE BUS PROTECTION
        print("\n🧹 Disengaging hardware loops and closing master handles safely...")
        if lcr is not None and hasattr(lcr, "IO") and lcr.IO is not None:
            try:
                lcr.WriteString(":TRIG:SOUR INT\n", True) # ***
                lcr.WriteString(":DISP:ENAB ON\n", True) # *** 
                lcr.WriteString("*CLS\n", True)
                lcr.IO.Close()
                print(" 🔒 Keysight Precision LCR session safely closed.")
            except Exception as e:
                print(f" ⚠️ Error during LCR teardown: {e}")
        if times and overall_csv_name:  # plot
            try:
                write_overall_stats(results, sweep_frequencies, overall_csv_name)  # overall avg/stdev -> summary CSV
                # plot_results(times, results, sweep_frequencies)  # plot
            except Exception as e:
                # a failure here must not replace whatever exception ended the run ***
                print(f" ⚠️ Error writing overall stats: {e!r}")

if __name__ == "__main__":
    main()
