# Multiplexed frost sensor DAQ
Right now the two-sensor version works on a breadboard. It logs both sensors at 10 kHz and 300 kHz every
15 seconds. We haven't grown any frost yet, so all the data so far is dry air or humidity only.

## What's in here

- [Mux_Code](Mux_Code/README.md): the current setup. Arduino code and the Python logger.
- [Mux_Data](Mux_Data/README.md): all the mux data from November, plus `Mux_Results.xlsx`.
- [Single_Sensor_Data](Single_Sensor_Data/README.md): data from September and October, before the mux, plus `Single_Sensor_Results.xlsx`.
- [Single_Sensor_Code](Single_Sensor_Code): the logger for one sensor with no mux.
- [MUX_Circuit_Notes](MUX_Circuit_Notes): breadboard drawing, the parts list, and a note on the resistors and capacitor.

## Getting it running

1. Wire the breadboard by following `MUX_Circuit_Notes/breadboard_current.png`.
2. Upload the Arduino code in `Mux_Code`.
3. Redo OPEN/SHORT on the LCR meter.
4. Run the logger with Python 3.12. The steps are in `Mux_Code/README.md`.

## Things to watch out for

- The fin array goes to HIGH (red) and the sensors go to LOW (black). 
- Always ground the sensor you're not reading. 
- Keep HIGH wires off the breadboard.
- Redo OPEN/SHORT any time you change the wiring or the meter settings.

## Results so far

| | Value | Run |
|---|---|---|
| Noise at 10 kHz, sensor straight to the meter | 0.24 fF | `20261113_113508` |
| Noise at 10 kHz, same sensor through the mux | 1.08 fF | `20261113_114712` |
| Offset from the mux | 775 fF at 10 kHz, 301 fF at 300 kHz | same two runs |
| Repeating the two-sensor test about 10 min later | within about 1 fF at 10 kHz | `2026-11-24_Test2` and `Test4` |
| Error from leaving the other sensor open, 10 kHz | 522 fF on sensor 1, 202 fF on sensor 2 | `2026-11-24_Test1` to `Test3` |
| Humidity from 56% to 79% RH, no frost | +64 fF at 10 kHz, +30 fF at 300 kHz | `run_20261007_152508` |

The November runs are in `Mux_Data` and the October one is in `Single_Sensor_Data`.
