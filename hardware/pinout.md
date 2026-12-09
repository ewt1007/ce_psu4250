# Pin Assignments

The display is a 320×480 XIITIA ST7796 SPI module wired to the Oz64's SPI3
header. Pin numbers below are **physical header positions** on the Oz64, not
Raspberry Pi GPIO numbers. On the pictured board, pin 1 is next to the power
and reset buttons, on the side of the header closest to the center of the
board. Follow the board's pin markings and the
[PINE64 Oz64 schematic](https://pine64.sfo3.cdn.digitaloceanspaces.com/doc/oz64/PINE64_Oz64_Schematic-20240517.pdf)
if the orientation is unclear.

| Display pin | Oz64 physical pin | Header label | Function |
| --- | ---: | --- | --- |
| GND | 20 | GND | Ground |
| VCC | 1 | +3V3 | Display power |
| SCL | 23 | SCK | SPI3 clock |
| SDA | 19 | MOSI | SPI3 data to display |
| CS | 24 | CE0 | SPI3 chip select |
| DC | 22 | GPIO25 | Data/command, SoC XGPIOA18 |
| RST | 26 | CE1 | Reset, SoC XGPIOA28 used as GPIO |
| BL | 12 | GPIO_18 | PWM2 backlight dimming, SoC XGPIOB[19] |

## Buttons

| Button | Oz64 physical pin | Header label | SoC port | GPIO line |
| --- | ---: | --- | --- | ---: |
| Snooze / Default Alarm | 11 | GPIO_17 | XGPIOB[11] | `gpiochip1` line 11 |
| Alarm mode / dismiss | 13 | GPIO_27 | XGPIOB[12] | `gpiochip1` line 12 |
| Manual alarm selection | 15 | GPIO_22 | XGPIOB[22] | `gpiochip1` line 22 |

The buttons are active-low: GPIO line to one switch terminal, ground to the
other, and an external 10 kΩ pull-up from each line to +3V3 (pin 17). Use pin 9
or 14 for ground. See `hardware/wiring.md` for the diagram and the optional
100 nF noise capacitors.

## Notes

- VCC goes to 3.3 V on pin 1. BL goes to pin 12, which is XGPIOB[19] muxed to
  PWM[2], so the clock can dim the backlight. Connect BL to pin 1 instead only
  if you want it always on.
- `scripts/backlight_setup.sh` selects the PWM pinmux and exports
  `pwmchip0` channel 2. See `hardware/wiring.md` for the test and recovery
  commands.
- The display's SDA and SCL pins are **SPI data and clock**, not I²C.
- The eight-pin display interface does not use the Oz64's MISO pin.
- Physical pin 26 is labeled CE1 on the header but is used as the reset GPIO in
  this configuration. Do not use pin 18 for RST with this device tree.
- Turn the Oz64 off before connecting or changing wires.

## Framebuffer

Once the custom device tree is installed and the board has rebooted, Linux
exposes the panel as:

```text
/dev/fb0              320×480, 16 bpp RGB565
/sys/class/graphics/fb0/virtual_size   320,480
/sys/class/graphics/fb0/stride         640
/sys/class/graphics/fb0/rotate         0
```

The kernel rotation control is left at `0`; the clock rotates the image in
software. `config/settings.json` currently uses `270` for the mounted
orientation; changing it to `90` rotates the picture 180°.
