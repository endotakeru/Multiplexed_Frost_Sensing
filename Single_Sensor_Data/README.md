# Single-sensor data

These are the 19 runs from September and October 2026, before we had the mux. It's one sensor wired straight to
the LCR meter, in dry air or with the humidifier on. There's no frost in any of them.

Start with `Single_Sensor_Results.xlsx`. It has the Cp, noise, drift and D for every run, the noise at each
frequency, and the humidity run.

The raw data is in these folders:

- `2026-09-23_original_wiring`: 6 runs with the fan and coolant on and off
- `2026-09-27_wiring_swap_and_humidity`: 11 runs. Repeats first, then the HIGH/LOW swap, then humidity
- `2026-10-07_humidity`: 2 humidity runs, 10 minutes each

## List of runs

Original wiring means the sensor was on HIGH and the fin array was on LOW. Swapped is the other way around.

| Run | Wiring | Condition |
|---|---|---|
| 20260923_141845 | Original | Chamber open, fan off, coolant off, no OPEN/SHORT correction |
| 20260923_142513 | Original | Chamber open, fan off, coolant off |
| 20260923_144151 | Original | Fan on, coolant off (coolant not used yet) |
| 20260923_150828 | Original | Fan on, coolant at 20 °C |
| 20260923_151832 | Original | Fan on, coolant off (coolant left in the lines) |
| 20260923_152622 | Original | Fan on, coolant at 16 °C |
| 20260927_101730 | Original | Fan on, coolant off, repeat 1 |
| 20260927_102714 | Original | Fan on, coolant off, repeat 2 |
| 20260927_103523 | Original | Fan on, coolant off, repeat 3 |
| 20260927_104216 | Original | Fan on, coolant off, chiller unplugged |
| 20260927_104858 | Original | Fan off, coolant off |
| 20260927_110033 | Swapped | Fan on, coolant off |
| 20260927_111454 | Swapped | Fan on, coolant off, repeat 2 |
| 20260927_112624 | Swapped | Fan on, coolant at 20 °C |
| 20260927_113319 | Swapped | No readme. Probably a repeat of the run above |
| 20260927_114327 | Swapped | Humidity rising, between 50% and 60% RH |
| 20260927_115745 | Swapped | Humidity falling, between 50% and 60% RH |
| 20261007_151122 | Swapped | Humidity falling, 63% to 58% RH |
| 20261007_152508 | Swapped | Humidity rising, 56% to 78% RH. Only run with a humidity log |

## What's in a run folder

- `sweep_data_*.csv` has one row every 10 seconds, with Cp (in fF), D, their standard deviations and the number
  of samples at 10, 25, 50, 100, 200 and 300 kHz.
- `whole_run_data_*.csv` has the mean, SD, range, drift and slope for each frequency.
- `Humidity data 10072026.csv` is the log from two RH probes. Only run 20261007_152508 has it.
