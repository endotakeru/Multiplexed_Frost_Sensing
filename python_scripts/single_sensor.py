import sys
import time
import csv
import os
import re
import serial 
import cv2 #cameras
from datetime import datetime
from collections import deque
import comtypes.client as cc
import comtypes.gen.VisaComLib as VisaComLib

# ---------------------------------------------------------
# OMEGA RH-USB SERIAL CHANNELS PARSING
# ---------------------------------------------------------
def query_omega_sensor(port_name):
    """Sequentially queries and parses Humidity (H) and Temperature (C)."""
    rh_val, temp_val = None, None
    try:
        ser = serial.Serial(port_name, baudrate=9600, timeout=0.8)
        
        # 1. Fetch Humidity
        ser.reset_input_buffer()
        ser.write(b"H\r\n")
        time.sleep(0.12)
        raw_rh = ser.readline().decode('utf-8', errors='ignore').strip()
        rh_match = re.findall(r"[-+]?\d*\.\d+|\d+", raw_rh)
        if rh_match:
            rh_val = float(rh_match[0])
        
        # 2. Fetch Temperature
        ser.reset_input_buffer()
        ser.write(b"C\r\n")
        time.sleep(0.12)
        raw_temp = ser.readline().decode('utf-8', errors='ignore').strip()
        temp_match = re.findall(r"[-+]?\d*\.\d+|\d+", raw_temp)
        if temp_match:
            temp_val = float(temp_match[0])
        
        ser.close()
        return rh_val, temp_val
    except Exception:
        return None, None

# ---------------------------------------------------------
# OHAUS MASS SCALE SERIAL FUNCTIONS
# ---------------------------------------------------------
def read_mass(mscale):
    """Sends Print 'P' command to OHAUS balance and sanitizes float output."""
    try:
        mscale.reset_input_buffer()
        mscale.write(b"P\n")
        mscale.readline()  # Flush echoed/blank buffer line
        massbyte = mscale.readline().strip().strip(b' g N')
        raw_value = massbyte.decode(errors="ignore")
        clean_value = re.sub(r'[^\d\.]', '', raw_value)
        try:
            mass = float(clean_value)
        except ValueError:
            mass = None
        return mass
    except Exception:
        return None

def average_mass(mscale, num_samples=2, delay_between_samples=0.3):
    """Gathers sample packets from the scale and averages them."""
    readings = []
    for _ in range(num_samples):
        m = read_mass(mscale)
        if m is not None:
            readings.append(m)
        time.sleep(delay_between_samples)
    if len(readings) == 0:
        return None
    return sum(readings) / len(readings)

# ---------------------------------------------------------
# USB WEBCAM DIRECTSHOW IMAGE CAPTURE FUNCTIONS
# ---------------------------------------------------------
def init_camera(camera_index):
    """Initializes and forces specified camera index stream under Windows DirectShow."""
    cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
    if not cap.isOpened():
        print(f"❌ Camera {camera_index} failed to open")
        return None
    for (w, h) in [(1280, 720), (1024, 576), (800, 600), (640, 480)]:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
        ok = False
        for _ in range(10):
            ret, frame = cap.read()
            if ret:
                ok = True
                break
            time.sleep(0.05)
        if ok:
            print(f"✅ Camera {camera_index} streaming at {w}x{h}")
            return cap
    print(f"⚠️ Camera {camera_index} opened but failed format profiling.")
    cap.release()
    return None

def save_camera_photo(cap, save_folder, cam_id, current_time_s):
    """Snaps frame and titles it with a clean experimental timestamp tracker string."""
    ret, frame = cap.read()
    if not ret:
        return "FRAME_ERROR"
    filename = f"t_{current_time_s:06.1f}s_cam{cam_id}.jpg"
    full_path = os.path.join(save_folder, filename)
    cv2.imwrite(full_path, frame)
    return filename

# ---------------------------------------------------------
# LCR FUNCTIONS FOR KEYSIGHT E4980 (300 kHz Max Limit)
# ---------------------------------------------------------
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

def configure_measurement_profile(lcr, freq_hz):
    """Dynamically scales drive parameters based on test frequency."""
    lcr.WriteString(f":FREQ {freq_hz}\n", True)
    lcr.WriteString(":APER MED\n", True)
    lcr.WriteString(":VOLT 1.5\n", True)

def read_lcr_data(lcr):
    """Queries LCR meter for instantaneous impedance matrix data."""
    lcr.WriteString(":FETCh:IMPedance?\n", True)
    result = lcr.ReadString().strip()
    values = result.split(",")
    if len(values) < 2:
        raise ValueError(f"Unexpected data syntax from LCR: {result}")
    return float(values[0]) * 1e15, float(values[1]) # capacitance, dissipation factor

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
        return None, None
    return sum(cp_readings)/len(cp_readings), sum(d_readings)/len(d_readings)

# ---------------------------------------------------------
# MAIN DATA ACQUISITION & MONITORING LOOP
# ---------------------------------------------------------
def main():
    lcr = None
    mscale = None
    cap0 = None
    cap1 = None
    
    try:
        # 1. Establish Directories for Media Isolation
        run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_dir = f"run_{run_timestamp}"
        cam0_dir = os.path.join(base_dir, "cam0_photos")
        cam1_dir = os.path.join(base_dir, "cam1_photos")
        os.makedirs(cam0_dir, exist_ok=True)
        os.makedirs(cam1_dir, exist_ok=True)
        
        # 2. Connect LCR Hardware
        lcr = connect_lcr()
        sweep_frequencies = [10000, 25000, 50000, 100000, 200000, 300000]
        
        # 3. Connect Mass Balance with Error Catching
        scale_port = "COM4" 
        print(f"Connecting to OHAUS balance at port: {scale_port}...")
        try:
            mscale = serial.Serial(
                port=scale_port, 
                baudrate=9600, 
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=1.0
            )
            # NEW: Clear stuck buffers immediately upon connection opening
            mscale.reset_input_buffer()
            mscale.reset_output_buffer()
            print(" ⚖️ OHAUS Balance connection verified and cleared.")
        except serial.SerialException as se:
            print(f"\n❌ Port Lock Detected on {scale_port}: {se}")
            print("👉 Fix: Unplug the scale's USB cable, wait 5 seconds, plug it back in, and retry.")
            sys.exit(1)

        
        # 4. Connect Dual Side-Viewing USB Cameras
        print("Initializing Dual USB Imaging Capture links...")
        cap0 = init_camera(1) # Left side camera index
        cap1 = init_camera(2) # Right side camera index
        
        filename = os.path.join(base_dir, f"frost_master_log_{run_timestamp}.csv")
        
        # Build comprehensive CSV Spreadsheet column mapping indices
        header = [
            "timestamp_s", "Chamber_Condition", "OHAUS_Mass_g",
            "Sensor1_COM3_RH_pct", "Sensor1_COM3_Temp_C",
            "Sensor2_COM7_RH_pct", "Sensor2_COM7_Temp_C",
            "Cam0_File_Left", "Cam1_File_Right"
        ]
        for f in sweep_frequencies:
            f_lbl = f"{f/1000:.1f}kHz"
            header.extend([f"avg_Cp_{f_lbl}_fF", f"avg_D_{f_lbl}"])
            
        with open(filename, "w", newline="") as f_file:
            writer = csv.writer(f_file)
            writer.writerow(header)
            
        print(f"\nMaster unified log generated successfully: {filename}")
        print("----------------------------------------------------------------------")
        print("⏳ HARDWARE SECURED. RUNNING 30-SECOND LABVIEW SYNC COUPLING TIME...")
        print("👉 Trigger your LabVIEW program now!")
        print("----------------------------------------------------------------------")
        
        for remaining in range(30, 0, -1):
            sys.stdout.write(f"\r>>>> TIME SYNC INTERLOCK: {remaining:2d} SECONDS REMAINING UNTIL LIVE DATA LOOP <<<<")
            sys.stdout.flush()
            time.sleep(1.0)
            
        print("\n\n----------------------------------------------------------------------")
        print("🚀 LIVE TRACKING LOOP ENGAGED.")
        print("📊 GATHERING 300-SECOND ROOM TEMPERATURE DRY BASELINE...")
        print("----------------------------------------------------------------------\n")
        
        window_buffer = deque(maxlen=6)
        current_experiment_state = "DRY_BASELINE"
        
        LOG_INTERVAL_S = 10.0
        t0 = time.time()
        next_log_time = t0
        row_count = 0
        
        while True:
            loop_start = time.time()
            current_time = loop_start - t0
            row_count += 1
            
            if current_time <= 300.0:
                chamber_condition = "ROOM_TEMP_DRY_BASELINE"
            else:
                chamber_condition = "ACTIVE_EXPERIMENT_RUN"
                
            # --- 1. FETCH ENVIRONMENT PACKETS ---
            rh1, temp1 = query_omega_sensor("COM3")
            rh2, temp2 = query_omega_sensor("COM7")
            
            # --- 2. FETCH BALANCE WEIGHT PACKETS ---
            live_mass = average_mass(mscale, num_samples=3)
            
            # --- 3. EXECUTE OPTICAL PHOTO SNAP ROUTINE ---
            img0_name = save_camera_photo(cap0, cam0_dir, 0, current_time) if cap0 else "NO_CAM0"
            img1_name = save_camera_photo(cap1, cam1_dir, 1, current_time) if cap1 else "NO_CAM1"
            
            # --- 4. EXECUTE COAXIAL FIELD SWEEP PACKETS ---
            sweep_results = {}
            for freq in sweep_frequencies:
                avg_cp, avg_d = sample_and_average(lcr, freq_hz=freq, num_samples=3)
                sweep_results[freq] = (avg_cp, avg_d)
                
            cp_5k, d_5k = sweep_results.get(10000, (None, None))  # Note: tracking 10kHz slope as new low base
            cp_300k, d_300k = sweep_results.get(300000, (None, None))
            
            # --- 5. UPDATE GRAPHIC DASHBOARD MONITOR ---
            print(f"\n======================================================================")
            print(f"TIME MARKER: {current_time:.1f} s | Row: {row_count} | PHASE: [ {chamber_condition} ]")
            print(f"----------------------------------------------------------------------")
            val1_str = f"{rh1:.1f}% RH, {temp1:.1f}°C" if rh1 is not None else "OFFLINE"
            val2_str = f"{rh2:.1f}% RH, {temp2:.1f}°C" if rh2 is not None else "OFFLINE"
            mass_str = f"{live_mass:.3f} g" if live_mass is not None else "READ_ERROR"
            print(f" [Omega S1]: {val1_str} | [Omega S2]: {val2_str}")
            print(f" [OHAUS Scale Weight]: {mass_str}")
            print(f" [USB Photo Anchors]: Left={img0_name} | Right={img1_name}")
            print(f"----------------------------------------------------------------------")
            print(f"  Frequency  |  Capacitance (Cp)  |  Dissipation Factor (D)")
            print(f"  -----------+--------------------+------------------------")
            for freq in sweep_frequencies:
                f_lbl = f"{freq/1000:5.1f} kHz"
                cp_val, d_val = sweep_results[freq]
                if cp_val is not None and d_val is not None:
                    print(f"   {f_lbl}   |     {cp_val:10.2f} fF   |         {d_val:8.5f}")
                else:
                    print(f"   {f_lbl}   |          ERROR   |            ERROR")
            print(f"======================================================================")
            
            # Append values to trending memory frame
            window_buffer.append({"cp_300k": cp_300k, "d_300k": d_300k})
            
            # --- 6. WRITE SYNCHRONIZED MATRIX ROW OUT TO CSV ---
            row_data = [
                round(current_time, 3), chamber_condition, live_mass,
                rh1, temp1, rh2, temp2, img0_name, img1_name
            ]
            for freq in sweep_frequencies:
                cp_val, d_val = sweep_results[freq]
                row_data.extend([round(cp_val, 3) if cp_val else None, round(d_val, 5) if d_val else None])
                
            with open(filename, "a", newline="") as f_file:
                writer = csv.writer(f_file)
                writer.writerow(row_data)
                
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
        if mscale and mscale.isOpen():
            mscale.close()
            print(" ⚖️ OHAUS Balance COM link terminated.")
        if cap0:
            cap0.release()
        if cap1:
            cap1.release()
        print(" 📷 USB Video framework objects released.")
        if lcr is not None and hasattr(lcr, "IO") and lcr.IO is not None:
            try:
                lcr.WriteString("*CLS\n", True)
                lcr.IO.Close()
                print(" 🔒 Keysight Precision LCR session safely closed.")
            except Exception:
                pass
        cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
