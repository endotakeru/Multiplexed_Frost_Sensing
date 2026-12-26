// Switches the CD4053 mux so the LCR meter reads one sensor at a time.
// The sensors that aren't being read are grounded.
//
// Serial commands (115200 baud):
//   1 or 2 = connect that sensor
//   0      = ground both
//   ?      = report which one is connected
// It replies "CH n".
//
// To add the 2 pF reference back (channel 3, pin D4):
//   1. Set N_CHANNELS to 3 and SEL_PINS to {2, 3, 4}.
//   2. Delete N_PARKED, PARKED_PINS and their loop in setup().
//   3. In mux_logger.py, add 3 to CHANNELS and set APPLY_REFERENCE_CORRECTION = True.
//
// To go to 4 sensors plus the reference: add a second CD4053, set N_CHANNELS to 5
// and SEL_PINS to {2, 3, 4, 5, 6}, and do step 2 above. Sensors are channels 1 to 4
// and the reference is channel 5. Update CHANNELS, CHANNEL_NAMES and
// REFERENCE_CHANNEL in mux_logger.py to match.

#include <Arduino.h>

const uint8_t N_CHANNELS = 2;                 // number of sensors
const uint8_t SEL_PINS[N_CHANNELS] = {2, 3};  // Arduino pins: sensor 1 = D2, sensor 2 = D3

// Unused switch on the chip. Held LOW so its control pin does not float.
const uint8_t N_PARKED = 1;
const uint8_t PARKED_PINS[N_PARKED] = {4};

int current = 0;  // connected channel, 0 = all grounded

void allGrounded() {
  for (uint8_t i = 0; i < N_CHANNELS; i++) digitalWrite(SEL_PINS[i], LOW);
}

void selectChannel(int ch) {
  allGrounded();  // disconnect everything before connecting the new one
  delayMicroseconds(50);
  if (ch >= 1 && ch <= N_CHANNELS) digitalWrite(SEL_PINS[ch - 1], HIGH);
  current = (ch >= 1 && ch <= N_CHANNELS) ? ch : 0;
}

void setup() {
  for (uint8_t i = 0; i < N_CHANNELS; i++) {
    digitalWrite(SEL_PINS[i], LOW);  // LOW first, so nothing connects at startup
    pinMode(SEL_PINS[i], OUTPUT);
  }
  for (uint8_t i = 0; i < N_PARKED; i++) {
    digitalWrite(PARKED_PINS[i], LOW);
    pinMode(PARKED_PINS[i], OUTPUT);
  }
  Serial.begin(115200);
  Serial.println("READY");
}

void loop() {
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  if (cmd.length() == 0) return;

  if (cmd == "?") {
    // only report the channel
  } else if (cmd.length() == 1 && cmd[0] >= '0' && cmd[0] <= '0' + N_CHANNELS) {
    selectChannel(cmd[0] - '0');
  } else {
    Serial.println("ERR");
    return;
  }
  Serial.print("CH ");
  Serial.println(current);
}
