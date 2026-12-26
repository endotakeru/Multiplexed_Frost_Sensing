# Mux data

Everything here is from November 2026, at 10 and 300 kHz, with no frost.

Start with `Mux_Results.xlsx`. It has the Cp, noise, drift and D for the November 13 and November 24 test runs,
plus the offset from the mux and the error from leaving a sensor open.

## The runs

The best two-sensor data is the four tests from November 24:

- `2026-11-24_Test1_sensor2_open`: sensor 1 connected, sensor 2 left open
- `2026-11-24_Test2_both_connected`: both connected
- `2026-11-24_Test3_sensor1_open`: sensor 2 connected, sensor 1 left open
- `2026-11-24_Test4_both_connected_repeat`: same as Test 2 again

`2026-11-13_one_sensor_direct_vs_mux` has 10 runs with one sensor, with and without the mux, fan and chiller.
The folder names say what each one is. The two with `refCap` in the name read about 3.7 pF too high.

These ones don't have notes on the conditions, so be careful using them. They're not in the Excel file:

- `2026-11-07_first_mux_runs` (4 runs)
- `2026-11-18_short_runs` (10 runs)
- `2026-11-23_runs` (8 runs, several are unstable)
- `2026-11-24_run_112013` and `2026-11-24_run_112940` (the second one is unstable)

## What's in a run folder

- `sweep_data_*.csv` has one row per sensor per sweep. Each row has its own time, since the sensors are read
  one after the other.
- `whole_run_data_*.csv` has the mean, SD, range, drift and slope for each sensor and frequency.

Some older folders also have a `whole_run_data_CORR_*.csv`. That's the same run with the reference capacitor's
drift subtracted. We don't use that correction now.
