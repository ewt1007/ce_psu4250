# Components

## Current clock hardware

| Component | Details |
| --- | --- |
| Development board | PINE64 Oz64 (Sophgo SG2000), running the NatTuck `sophgo-sg200x-debian` image |
| Display | XIITIA 3.5-inch ST7796 SPI TFT, 320×480, 16-bit RGB565 |
| Storage | microSD card with the Debian image |
| Power | Board power supply; display powered from the 3.3 V header pin |
| Network | Ethernet (`end0`) with DHCP, also used for SSH and NTP |

The Linux image provides the `fb_st7796s` framebuffer driver. A custom device
tree selects the ST7796 compatible string, SPI mode 0, and a 4 MHz clock; see
`hardware/wiring.md`. The panel appears as `/dev/fb0` at 320×480 with a stride
of 640 bytes.

## Purchased for the alarm stage

| Component | Purpose |
| --- | --- |
| PAM8403 amplifier modules | Drive the speaker from the board's audio output |
| 3 W 8 Ω mini speakers | Alarm sound |
| 16 mm colored push buttons | Snooze, dismiss, and alarm toggle |
| USB-to-TTL serial cable | Console access for setup and recovery |
| Wi-Fi antenna | Wireless connectivity option |

## Software

The clock requires Python 3.9 or newer and uses only the Python standard
library; there are no third-party runtime packages. `requirements.txt` is
intentionally empty. The display, clock, settings, and layout code live in
`src/`, and the tests in `tests/` run without the panel.
