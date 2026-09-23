import sys
import time
import csv
import os
from datetime import datetime
from collections import deque # ?
import comtypes.client as cc
import comtypes.gen.VisaComLib as VisaComLib
import matplotlib.pyplot as plt
import statistics as st

# Connect to LCR
def connect_lcr():
    """Connects to the LCR meter and initializes measurement modes."""
    rm = cc.CreateObject("VISA.GlobalRM", interface=VisaComLib.IResourceManager)
    lcr = cc.CreateObject("VISA.BasicFormattedIO", interface=VisaComLib.IFormattedIO488)
    visa_address = "USB0::0x2A8D::0x2F01::MY54412574::0::INSTR"
    print(f"Connecting to Keysight LCR meter at: {visa_address}")
    lcr.IO = rm.Open(visa_address)

    time.sleep(0.5)
    lcr.WriteString("*CLS\n", True)          # Clear errors out of the hardware queue
    time.sleep(0.2)
    lcr.WriteString(":FUNC:IMP CPD\n", True)  # Secure Parallel Capacitance & Dissipation Factor
    lcr.WriteString(":INIT:CONT ON\n", True)   # Continuous acquisition trigger
    time.sleep(0.2)
    return lcr

# Setup LCR meter
def configure_measurement_profile(lcr, freq_hz):
    """Dynamically scales drive parameters based on test frequency."""
    lcr.WriteString(f":FREQ {freq_hz}\n", True)
    lcr.WriteString(":APER MED\n", True)
    lcr.WriteString(":VOLT 1.5\n", True)

# Returns one sample: [cp, d]
def read_lcr_data(lcr):
    """Queries LCR meter for instantaneous impedance matrix data."""
    lcr.WriteString(":FETCh:IMPedance?\n", True)
    result = lcr.ReadString().strip()
    values = result.split(",")
    if len(values) < 2:
        raise ValueError(f"Unexpected data syntax from LCR: {result}")
    return float(values[0]) * 1e15, float(values[1]) # capacitance, dissipation factor

# Occurs once after every frequency within the sweep
def sample_and_average(lcr, freq_hz, num_samples=3, delay=0.05):
    """Samples and averages data packets per target frequency step."""
    configure_measurement_profile(lcr, freq_hz)
    time.sleep(0.08) # Hardware settling buffer
    cp_readings, d_readings = [], []
    for _ in range(num_samples):
        try:
            cp, d = read_lcr_data(lcr)
            cp_readings.append(cp)
            d_readings.append(d)
        except Exception:
            pass
        time.sleep(delay)
    if not cp_readings:
        return None, None, None, None
    avg_cp1 = sum(cp_readings)/len(cp_readings)
    avg_d1 = sum(d_readings)/len(d_readings)
    stdev_cp1 = st.stdev(cp_readings) if len(cp_readings) > 1 else 0.0
    stdev_d1 = st.stdev(d_readings) if len(d_readings) > 1 else 0.0
    return avg_cp1, avg_d1, stdev_cp1, stdev_d1

def overall_stats(results, sweep_frequencies, base_dir, run_timestamp):
    """Mean and stdev of the per-sweep averages across the entire run, per frequency.
    Prints a table and writes a summary CSV."""
    summary_path = os.path.join(base_dir, f"dry_air_summary_{run_timestamp}.csv")
    print("\n================ OVERALL RUN STATISTICS ================")
    print("  Frequency  |   mean Cp (fF)  |  stdev Cp (fF)  |   mean D   |  stdev D")
    print("  -----------+-----------------+-----------------+------------+-----------")
    with open(summary_path, "w", newline="") as f_file:
        writer = csv.writer(f_file)
        writer.writerow(["freq_Hz", "n_sweeps", "mean_Cp_fF", "stdev_Cp_fF", "mean_D", "stdev_D"])
        for freq in sweep_frequencies:
            cps = [r[freq][0] for r in results if r[freq][0] is not None]
            ds  = [r[freq][1] for r in results if r[freq][1] is not None]
            if len(cps) < 2:
                print(f"   {freq/1000:5.1f} kHz  |  not enough data")
                writer.writerow([freq, len(cps), None, None, None, None])
                continue
            mean_cp, std_cp = st.mean(cps), st.stdev(cps)
            mean_d,  std_d  = st.mean(ds),  st.stdev(ds)
            print(f"   {freq/1000:5.1f} kHz  |  {mean_cp:13.2f}  |  {std_cp:13.3f}  |  {mean_d:8.5f}  |  {std_d:8.5f}")
            writer.writerow([freq, len(cps), round(mean_cp, 3), round(std_cp, 3), round(mean_d, 5), round(std_d, 5)])
    print("=========================================================")
    print(f"📄 Summary saved: {summary_path}")

# Plotting:
def plot_results(times, results, sweep_frequencies, base_dir, run_timestamp):
    """Plots Cp and D vs time, one line per sweep frequency, and saves a PNG."""
    fig, (ax_cp, ax_d) = plt.subplots(2, 1, figsize=(10, 8), sharex=True)
    for freq in sweep_frequencies:
        lbl = f"{freq/1000:.0f} kHz"
        ax_cp.plot(times, [r[freq][0] for r in results], marker="o", ms=3, label=lbl)
        ax_d.plot(times, [r[freq][1] for r in results], marker="o", ms=3, label=lbl)
    ax_cp.set_ylabel("Cp (fF)")
    ax_cp.set_title("Dry Air Baseline - Parallel Capacitance")
    ax_cp.grid(True, alpha=0.3)
    ax_cp.legend(fontsize=8, ncol=3)
    ax_d.set_ylabel("Dissipation Factor D")
    ax_d.set_xlabel("Time (s)")
    ax_d.set_title("Dry Air Baseline - Dissipation Factor")
    ax_d.grid(True, alpha=0.3)
    fig.tight_layout()
    plot_path = os.path.join(base_dir, f"dry_air_plot_{run_timestamp}.png")
    fig.savefig(plot_path, dpi=150)
    print(f"📈 Plot saved: {plot_path}")
    plt.show()

# Main:
def main():
    lcr = None
    times, total_sweep_results = [], [] # for plotting
    # define these earlier so plotting works even if LCR connection fails
    sweep_frequencies = [10000, 25000, 50000, 100000, 200000, 300000]
    run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_dir = f"run_{run_timestamp}"

    try:
        # 1. Establish Directories for Media Isolation
        os.makedirs(base_dir, exist_ok=True)

        # 2. Connect LCR Hardware
        lcr = connect_lcr()

        # 3. Create CSV file name/path
        filename = os.path.join(base_dir, f"frost_master_log_{run_timestamp}.csv")

        # Build comprehensive CSV Spreadsheet column mapping indices
        header = ["timestamp_s", "Chamber_Condition"]
        for f in sweep_frequencies:
            f_lbl = f"{f/1000:.1f}kHz"
            header.extend([f"avg_Cp_{f_lbl}_fF", f"avg_D_{f_lbl}", f"stdev_CP_{f_lbl}", f"stdev_D_{f_lbl}"])

        with open(filename, "w", newline="") as f_file:
            writer = csv.writer(f_file)
            writer.writerow(header)

        # 4. Print Master Log Header
        print(f"\nMaster unified log generated successfully: {filename}")
        print("----------------------------------------------------------------------")
        print("⏳ HARDWARE SECURED. RUNNING 30-SECOND LABVIEW SYNC COUPLING TIME...")
        print("👉 Trigger your LabVIEW program now!")
        print("----------------------------------------------------------------------")

        # 5. Countdown Interlock for LabVIEW Sync
        for remaining in range(30, 0, -1):
            sys.stdout.write(f"\r>>>> TIME SYNC INTERLOCK: {remaining:2d} SECONDS REMAINING UNTIL LIVE DATA LOOP <<<<")
            sys.stdout.flush()
            time.sleep(1.0)

        print("\n\n----------------------------------------------------------------------")
        print("🚀 LIVE TRACKING LOOP ENGAGED.")
        print("📊 GATHERING 300-SECOND ROOM TEMPERATURE DRY BASELINE...")
        print("----------------------------------------------------------------------\n")

        window_buffer = deque(maxlen=6) # ?
        current_experiment_state = "DRY_BASELINE"

        LOG_INTERVAL_S = 10.0
        # TOTAL_DURATION_S = ____s
        t0 = time.time()
        next_log_time = t0
        row_count = 0

        while True:
            loop_start = time.time()
            current_time = loop_start - t0
            # if current_time > TOTAL_DURATION_S:
            #     print(f"\n✅ Reached {TOTAL_DURATION_S:.0f} s. Ending the run.")
            #     break
            row_count += 1

            if current_time <= 300.0:
                chamber_condition = "ROOM_TEMP_DRY_BASELINE"
            else:
                chamber_condition = "ACTIVE_EXPERIMENT_RUN"

            # --- EXECUTE SWEEP AND GATHER PER SWEEP DATA ---
            per_sweep_results = {}
            for freq in sweep_frequencies:
                avg_cp, avg_d, stdev_cp, stdev_d = sample_and_average(lcr, freq_hz=freq, num_samples=3)
                per_sweep_results[freq] = (avg_cp, avg_d, stdev_cp, stdev_d)

            cp_5k, d_5k, stdev_cp_5k, stdev_d_5k = per_sweep_results.get(10000, (None, None, None, None))  # Note: tracking 10kHz slope as new low base
            cp_300k, d_300k, stdev_cp_300k, stdev_d_300k = per_sweep_results.get(300000, (None, None, None, None))

            # --- UPDATE GRAPHIC DASHBOARD MONITOR ---
            print(f"\n======================================================================")
            print(f"TIME MARKER: {current_time:.1f} s | Row: {row_count} | PHASE: [ {chamber_condition} ]")
            print(f"----------------------------------------------------------------------")
            print(f"  Frequency  |  Capacitance (Cp)  |  Dissipation Factor (D)")
            print(f"  -----------+--------------------+------------------------")
            for freq in sweep_frequencies:
                f_lbl = f"{freq/1000:5.1f} kHz"
                cp_val, d_val, stdev_cp_val, stdev_d_val = per_sweep_results[freq]
                if cp_val is not None and d_val is not None:
                    print(f"   {f_lbl}   |     {cp_val:10.2f} fF   |         {d_val:8.5f}")
                else:
                    print(f"   {f_lbl}   |          ERROR   |            ERROR")
            print(f"======================================================================")

            # Append values to trending memory frame
            window_buffer.append({"cp_300k": cp_300k, "d_300k": d_300k, "stdev_cp_300k": stdev_cp_300k, "stdev_d_300k": stdev_d_300k})

            # --- 6. WRITE SYNCHRONIZED MATRIX ROW OUT TO CSV ---
            row_data = [round(current_time, 3), chamber_condition]
            for freq in sweep_frequencies:
                cp_val, d_val, stdev_cp_val, stdev_d_val = per_sweep_results[freq]
                row_data.extend([round(cp_val, 3) if cp_val is not None else None,
                                 round(d_val, 5) if d_val is not None else None,
                                 round(stdev_cp_val, 3) if stdev_cp_val is not None else None,
                                 round(stdev_d_val, 5) if stdev_d_val is not None else None])

            with open(filename, "a", newline="") as f_file:
                writer = csv.writer(f_file)
                writer.writerow(row_data)

            times.append(current_time)  # plot
            total_sweep_results.append(per_sweep_results)  # plot

            # --- 7. OVERHEAD TIMING CORRECTOR ---
            next_log_time += LOG_INTERVAL_S
            sleep_time = next_log_time - time.time()
            if sleep_time < 0:
                print("⚠️ Warning: Combined camera captures and LCR sweep time exceeded 10 seconds.")
                next_log_time = time.time()
            else:
                time.sleep(sleep_time)

    except KeyboardInterrupt:
            print("\n🛑 Run safely terminated by user via Ctrl+C.")
    finally:
        # GRACEFUL TEARDOWN SYSTEM FOR HARDWARE BUS PROTECTION
        print("\n🧹 Disengaging hardware loops and closing master handles safely...")
        if lcr is not None and hasattr(lcr, "IO") and lcr.IO is not None:
            try:
                lcr.WriteString("*CLS\n", True)
                lcr.IO.Close()
                print(" 🔒 Keysight Precision LCR session safely closed.")
            except Exception:
                pass
        if times:  # plot
            overall_stats(total_sweep_results, sweep_frequencies, base_dir, run_timestamp)  # overall avg/stdev -> summary CSV
            plot_results(times, total_sweep_results, sweep_frequencies, base_dir, run_timestamp)  # plot

if __name__ == "__main__":
    main()
