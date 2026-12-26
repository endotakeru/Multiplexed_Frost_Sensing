# Mux system (two sensors)

This is the setup we're using now.

## What each script does

- `src/mux_select.cpp` (C++) runs on the Arduino. It waits for a channel number over USB, connects that sensor to
  the LCR meter and grounds the other one. It doesn't measure anything.
- `mux_logger.py` (Python) runs on the computer. It tells the Arduino which sensor to connect, reads Cp and D
  from the LCR meter, and saves the CSV files.

For each sweep, the logger picks sensor 1, reads it at both frequencies, does the same for sensor 2, then grounds
both until the next sweep.

## Python version:

Use Python 3.12

## Uploading the Arduino code

This uses PlatformIO, which is a VS Code extension. `platformio.ini` is its settings file. It says the board is an
Arduino UNO, so you don't have to set that up or change anything in it.

1. Install [VS Code](https://code.visualstudio.com/).
2. In VS Code, open the Extensions tab, search for "PlatformIO IDE" and install it. Restart VS Code if it asks.
3. Go to File > Open Folder and pick `Mux_Code`. It has to be the folder with `platformio.ini` in it, or
   PlatformIO won't see the project.
4. Plug in the Arduino with USB.
5. Click the arrow (Upload) in the bar at the bottom. The first time takes longer because it downloads the
   Arduino tools, so you need internet.
6. When it says SUCCESS, the code is on the Arduino. It stays there after you unplug it, so you only do this
   again if you change `mux_select.cpp`.

## Running the logger

1. Upload the Arduino code if it isn't on there yet.
2. Check which COM port the Arduino is on. `MUX_PORT` in `mux_logger.py` is set to `"COM3"`, which is probably
   different on your computer. If you set it to `None`, the script looks for the Arduino by itself.
3. Redo OPEN/SHORT on the meter with the wiring you're going to use.
4. Open a terminal in the `Mux_Data` folder and run:

```
py -3.12 ..\Mux_Code\mux_logger.py
```

The run gets saved in whatever folder the terminal is in, so starting from `Mux_Data` puts it with the rest.
Press Ctrl+C to stop early. It still grounds both sensors and saves the summary.

## Settings

These are at the top of `mux_logger.py`. There are a few more there, with a short note next to each one.

| Setting | Now | |
|---|---|---|
| `MUX_PORT` | `"COM3"` | Arduino port, or `None` to search for it |
| `CHANNELS` | `[1, 2]` | Channel 3 was the 2 pF reference, which isn't installed |
| `SWEEP_FREQUENCIES` | `[10000, 300000]` | In Hz |
| `LOG_INTERVAL_S` | `15.0` | Seconds between sweeps |
| `TOTAL_DURATION_S` | 5 min | Make this longer for a frost run |
| `CABLE_LENGTH_M` | `1` | Has to match the real cable. Redo OPEN/SHORT if you change it |
| `MUX_SETTLE_S` | `0.5` | Wait time after switching sensors |
| `USE_BUS_TRIGGER` | `False` | Bus trigger turned out noisier, so it's off |

If the sweep won't fit in the interval, the script warns you when it starts.

## Switching channels by hand

The logger does this for you, but it's handy for checking the board. Open a serial monitor at 115200 baud
and send:

- `1` or `2` to pick that sensor
- `0` to ground both
- `?` to ask which one is selected

It answers with something like `CH 1`.

If you want to go to four sensors or add the reference capacitor back, the steps are in the comments at the
top of `mux_select.cpp`.
