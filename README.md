# Movement Score Monitor

A small cross-platform PySide6/Qt desktop application that reads NovaSense
movement output from a serial port, graphs each `Score=` value by source VID
with a separate color, and drives a virtual light bulb. PySide6's pip wheels
include the Qt runtime, so the app does not depend on Tkinter or on a
system-installed GUI toolkit.

The bulb turns on immediately when any source has `Score > threshold`. Once all
reported source scores are at or below the threshold, it remains on for the
configured turn-off delay (5 seconds by default). An above-threshold score
from any source restarts the process.

## Requirements

- Python 3.10 or newer
- PySide6 Essentials and PySerial (installed by `requirements.txt`)

`PySide6-Essentials` supplies the `PySide6` Qt Core, GUI, and Widgets modules
used by this application without downloading the much larger optional Addons
bundle.

## Install and run

From this directory:

```sh
python -m pip install -r requirements.txt
python motion_monitor.py
```

Using a virtual environment is recommended. Create one with
`python -m venv .venv`, then activate it with `source .venv/bin/activate` on
macOS/Linux or `.venv\Scripts\activate` on Windows before installing.

In the application:

1. Select the board's serial port and baud rate (default: 115200).
2. Click **Connect**.
3. Enter a threshold and turn-off delay, then click **Apply**.

The serial parser accepts lines such as:

```text
Movement Source VID=0xFE409A17 Burst=403 Score=0.636 Event=DETECTED
Movement Source VID=0xFEEF2033 Burst=16 Score=0.011 Event=IDLE
```

The board's `Event=` field is displayed as part of the latest raw line but is
not used to control the bulb. The virtual bulb is calculated independently
from the GUI threshold.

## Run tests

The parser and delayed-off state machine can be tested without a board or
PySide6 installation:

```sh
python -m unittest -v test_motion_monitor.py
```

## Platform notes

- Windows ports normally look like `COM3`.
- macOS ports normally look like `/dev/cu.usbmodem...`.
- Linux ports normally look like `/dev/ttyACM0` or `/dev/ttyUSB0`; the user may
  need permission to access the device (commonly membership in `dialout`).
