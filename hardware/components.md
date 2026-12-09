# Components

## Current clock hardware

| Component | Details |
| --- | --- |
| Development board | PINE64 Oz64 (Sophgo SG2000), running the NatTuck `sophgo-sg200x-debian` image |
| Display | XIITIA 3.5-inch ST7796 SPI TFT, 320×480, 16-bit RGB565 |
| Backlight | PWM on header pin 12 (XGPIOB[19], PWM[2]) for day/night dimming |
| Storage | microSD card with the Debian image |
| Power | Board power supply; display powered from the 3.3 V header pin |
| Network | Ethernet (`end0`) with DHCP, also used for SSH and NTP |

The Linux image provides the `fb_st7796s` framebuffer driver. A custom device
tree selects the ST7796 compatible string, SPI mode 0, and a 4 MHz clock; see
`hardware/wiring.md`. The panel appears as `/dev/fb0` at 320×480 with a stride
of 640 bytes.

## Alarm-stage hardware

| Component | Purpose |
| --- | --- |
| PAM8403 stereo amplifier module | Drives two speakers from the board's left/right audio output |
| Two 40 mm 3 W 8 Ω mini speakers | Stereo alarm sound |
| Three 16 mm coloured momentary buttons | Red snooze/Default Alarm editor, green alarm-mode switch/dismiss, blue manual selection |
| Three 10 kΩ resistors | External pull-ups from the button GPIO lines to +3V3 |
| Three 100 nF capacitors (optional) | Button noise suppression |
| USB-to-TTL serial cable | Console access for setup and recovery |
| Wi-Fi antenna | Wireless connectivity option |

The buttons connect to header pins 11, 13, and 15 (XGPIOB[11], [12], and [22])
and are read through `/dev/gpiochip1`. See `hardware/wiring.md` for the exact
pinout, pull-up wiring, and test procedure.

## Software

The clock requires Python 3.9 or newer and uses only the Python standard
library; there are no third-party runtime packages. `requirements.txt` is
intentionally empty. The display, clock, settings, and layout code live in
`src/`, and the tests in `tests/` run without the panel.

Alarm audio uses `aplay` from the `alsa-utils` package, which is a system
package rather than a Python dependency. If it is not installed, the alarm
still rings visually.
