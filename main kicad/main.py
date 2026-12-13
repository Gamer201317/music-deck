# Music Deck - main.py
# Target: Raspberry Pi Pico / RP2040-Zero running MicroPython
#
# Hardware assumptions (edit the pin section if your PCB differs):
# - Two SSD1306 128x32 I2C OLEDs, one on each I2C bus, address 0x3C
# - Two rotary encoders with push buttons
# - Six switches wired as a 2-row x 3-column button matrix
# - 50 SK6812MINI-E LEDs on GP20
#
# USB protocol:
# This program prints one command per line over USB serial.
# A small Windows companion app must read these commands and send
# the corresponding media keys to Windows. The RP2040 does not send
# consumer-media HID keys with a standard MicroPython build.
#
# Required file: ssd1306.py (MicroPython SSD1306 driver)
# No external library is required for the LEDs; machine/neopixel are built in.

from machine import Pin, I2C
import time
import sys
import select
import neopixel

try:
    import ssd1306
except ImportError:
    raise ImportError("Place ssd1306.py next to main.py on the Pico.")

# ------------------------- PIN CONFIGURATION -------------------------

# OLED 1: I2C0
OLED1_SDA = 4
OLED1_SCL = 5

# OLED 2: I2C1
OLED2_SDA = 6
OLED2_SCL = 7

# Encoder 1: volume
ENC1_A = 8
ENC1_B = 9
ENC1_SW = 12

# Encoder 2: seek / track control
ENC2_A = 10
ENC2_B = 11
ENC2_SW = 13

# 2 x 3 button matrix
# Rows are outputs, columns are inputs with pull-ups.
MATRIX_ROWS = (14, 15)
MATRIX_COLS = (16, 17, 18)

# Addressable LEDs
LED_PIN = 20
LED_COUNT = 50
LED_BRIGHTNESS = 0.12

# --------------------------- CONFIGURATION ---------------------------

OLED_WIDTH = 128
OLED_HEIGHT = 32
OLED_ADDRESS = 0x3C

# Set to True if your encoder direction is reversed.
REVERSE_ENCODER_1 = False
REVERSE_ENCODER_2 = False

# Encoder 2 behaviour:
# False = previous/next track
# True  = seek backward/forward
ENCODER_2_SEEK_MODE = True

# Matrix button order:
# row 1: Play/Pause, Previous, Next
# row 2: Shuffle, Repeat, Favorite
BUTTON_COMMANDS = (
    ("PLAY_PAUSE", "PREVIOUS", "NEXT"),
    ("SHUFFLE", "REPEAT", "FAVORITE"),
)

# ------------------------------ DISPLAY ------------------------------

i2c1 = I2C(0, sda=Pin(OLED1_SDA), scl=Pin(OLED1_SCL), freq=400000)
i2c2 = I2C(1, sda=Pin(OLED2_SDA), scl=Pin(OLED2_SCL), freq=400000)

display1 = ssd1306.SSD1306_I2C(
    OLED_WIDTH, OLED_HEIGHT, i2c1, addr=OLED_ADDRESS
)
display2 = ssd1306.SSD1306_I2C(
    OLED_WIDTH, OLED_HEIGHT, i2c2, addr=OLED_ADDRESS
)

def draw_display(display, lines):
    display.fill(0)
    for index, line in enumerate(lines[:4]):
        display.text(str(line)[:21], 0, index * 8)
    display.show()

def update_displays():
    draw_display(display1, [
        "MUSIC DECK",
        "Volume: {}".format(volume),
        "Encoder 1: Volume",
        "Press = Mute",
    ])
    draw_display(display2, [
        "MUSIC CONTROL",
        "Encoder 2: Seek",
        "Status: {}".format(last_action[:18]),
        "USB: Serial",
    ])

# ------------------------------ LEDS ---------------------------------

pixels = neopixel.NeoPixel(Pin(LED_PIN), LED_COUNT)

def set_leds(r, g, b):
    # Apply software brightness.
    r = int(r * LED_BRIGHTNESS)
    g = int(g * LED_BRIGHTNESS)
    b = int(b * LED_BRIGHTNESS)
    for i in range(LED_COUNT):
        pixels[i] = (r, g, b)
    pixels.write()

def led_feedback():
    set_leds(20, 90, 150)

# ------------------------------ INPUTS -------------------------------

enc1_a = Pin(ENC1_A, Pin.IN, Pin.PULL_UP)
enc1_b = Pin(ENC1_B, Pin.IN, Pin.PULL_UP)
enc1_sw = Pin(ENC1_SW, Pin.IN, Pin.PULL_UP)

enc2_a = Pin(ENC2_A, Pin.IN, Pin.PULL_UP)
enc2_b = Pin(ENC2_B, Pin.IN, Pin.PULL_UP)
enc2_sw = Pin(ENC2_SW, Pin.IN, Pin.PULL_UP)

rows = [Pin(pin, Pin.OUT, value=1) for pin in MATRIX_ROWS]
cols = [Pin(pin, Pin.IN, Pin.PULL_UP) for pin in MATRIX_COLS]

# --------------------------- USB COMMANDS ----------------------------

volume = 50
last_action = "Ready"
last_command_time = 0

def send_command(command, value=None):
    global last_action, last_command_time
    if value is None:
        print(command)
        last_action = command
    else:
        print("{}:{}".format(command, value))
        last_action = "{} {}".format(command, value)
    last_command_time = time.ticks_ms()
    update_displays()

# --------------------------- ENCODER LOGIC ---------------------------

last_enc1 = (enc1_a.value() << 1) | enc1_b.value()
last_enc2 = (enc2_a.value() << 1) | enc2_b.value()

# Quadrature transition table
TRANSITIONS = (
     0, -1,  1,  0,
     1,  0,  0, -1,
    -1,  0,  0,  1,
     0,  1, -1,  0,
)

enc1_accumulator = 0
enc2_accumulator = 0
ENCODER_STEPS_PER_CLICK = 4

def read_encoder(a_pin, b_pin, previous, reverse=False):
    current = (a_pin.value() << 1) | b_pin.value()
    movement = TRANSITIONS[(previous << 2) | current]
    if reverse:
        movement = -movement
    return current, movement

def handle_encoders():
    global last_enc1, last_enc2
    global enc1_accumulator, enc2_accumulator, volume

    last_enc1, movement = read_encoder(
        enc1_a, enc1_b, last_enc1, REVERSE_ENCODER_1
    )
    enc1_accumulator += movement

    while enc1_accumulator >= ENCODER_STEPS_PER_CLICK:
        enc1_accumulator -= ENCODER_STEPS_PER_CLICK
        volume = min(100, volume + 1)
        send_command("VOLUME", volume)

    while enc1_accumulator <= -ENCODER_STEPS_PER_CLICK:
        enc1_accumulator += ENCODER_STEPS_PER_CLICK
        volume = max(0, volume - 1)
        send_command("VOLUME", volume)

    last_enc2, movement = read_encoder(
        enc2_a, enc2_b, last_enc2, REVERSE_ENCODER_2
    )
    enc2_accumulator += movement

    while enc2_accumulator >= ENCODER_STEPS_PER_CLICK:
        enc2_accumulator -= ENCODER_STEPS_PER_CLICK
        if ENCODER_2_SEEK_MODE:
            send_command("SEEK_FORWARD")
        else:
            send_command("NEXT")

    while enc2_accumulator <= -ENCODER_STEPS_PER_CLICK:
        enc2_accumulator += ENCODER_STEPS_PER_CLICK
        if ENCODER_2_SEEK_MODE:
            send_command("SEEK_BACKWARD")
        else:
            send_command("PREVIOUS")

# ---------------------------- BUTTON LOGIC ---------------------------

def pressed(pin):
    # Simple active-low push-button debounce.
    if pin.value() == 0:
        time.sleep_ms(18)
        return pin.value() == 0
    return False

def handle_encoder_buttons():
    if pressed(enc1_sw):
        send_command("MUTE")
        while enc1_sw.value() == 0:
            time.sleep_ms(5)

    if pressed(enc2_sw):
        send_command("PLAY_PAUSE")
        while enc2_sw.value() == 0:
            time.sleep_ms(5)

# Matrix debounce: a key is reported once when it is pressed.
matrix_state = [
    [False for _ in MATRIX_COLS]
    for _ in MATRIX_ROWS
]
matrix_last_change = [
    [0 for _ in MATRIX_COLS]
    for _ in MATRIX_ROWS
]
DEBOUNCE_MS = 25

def scan_matrix():
    now = time.ticks_ms()

    for row_index, row_pin in enumerate(rows):
        # Activate one row at a time.
        for row in rows:
            row.value(1)
        row_pin.value(0)
        time.sleep_us(300)

        for col_index, col_pin in enumerate(cols):
            is_down = (col_pin.value() == 0)

            if is_down != matrix_state[row_index][col_index]:
                if time.ticks_diff(now, matrix_last_change[row_index][col_index]) >= DEBOUNCE_MS:
                    matrix_state[row_index][col_index] = is_down
                    matrix_last_change[row_index][col_index] = now

                    if is_down:
                        command = BUTTON_COMMANDS[row_index][col_index]
                        send_command(command)

    for row in rows:
        row.value(1)

# ------------------------------- START --------------------------------

def startup():
    set_leds(0, 0, 0)
    draw_display(display1, ["MUSIC DECK", "Starting...", "RP2040", ""])
    draw_display(display2, ["CONTROLS", "2x OLED", "2x Encoder", "6 Buttons"])
    time.sleep_ms(500)
    led_feedback()
    update_displays()
    print("MUSIC_DECK_READY")

startup()

# Main loop
while True:
    handle_encoders()
    handle_encoder_buttons()
    scan_matrix()
    time.sleep_ms(2)
