# Wiring

## Display to Oz64

| Display pin | Oz64 physical pin | Header label |
| --- | ---: | --- |
| GND | 20 | GND |
| VCC | 1 | +3V3 |
| SCL | 23 | SCK |
| SDA | 19 | MOSI |
| CS | 24 | CE0 |
| DC | 22 | GPIO25 |
| RST | 26 | CE1 |
| BL | 12 | GPIO_18 / PWM2 |

Wire the display with the Oz64 powered off. VCC needs 3.3 V from pin 1. The
`BL` pin goes to header pin 12 for PWM dimming; if you are not installing the
dimmer, connect `BL` to pin 1 instead and leave it always on. The display uses
SPI3; SDA and SCL are its data and clock inputs, not I²C.

## Device tree

The stock device-tree node for the panel uses SPI mode 3 at 48 MHz, which
produced noise on this display. The working configuration copies the stock
SD-card device tree, changes the display node to `sitronix,st7796s`, selects
SPI mode 0, and limits the clock to 4 MHz:

```bash
kernel_version=$(uname -r)
dt_dir="/boot/fdt/linux-image-${kernel_version}/cvitek"
stock_dt="${dt_dir}/cv181x_milkv_duos_sd.dtb"
display_dt="${dt_dir}/oz64-st7796.dtb"
display_node='/spi3@041B0000/st7789v@0'

sudo cp -n "$stock_dt" "$display_dt"
sudo fdtput -t s "$display_dt" "$display_node" compatible sitronix,st7796s
sudo fdtput -t u "$display_dt" "$display_node" spi-max-frequency 4000000
sudo fdtput -d "$display_dt" "$display_node" spi-cpol
sudo fdtput -d "$display_dt" "$display_node" spi-cpha
sudo fdtput -t u "$display_dt" "$display_node" fps 20
```

The `dc` and `reset` properties should resolve to XGPIOA18 and XGPIOA28, which
correspond to physical pins 22 and 26. The first cell of each property is a
device-tree phandle and can differ between image builds, so verify rather than
copying it.

Enable the new tree and the image's framebuffer startup script:

```bash
sudo cp -n /etc/default/u-boot /etc/default/u-boot.pre-oz64-tft
sudo cp -n /boot/extlinux/extlinux.conf /boot/extlinux/extlinux.before-tft
printf '\n# Oz64 ST7796 display\nU_BOOT_FDT="cvitek/oz64-st7796.dtb"\n' \
  | sudo tee -a /etc/default/u-boot >/dev/null
echo st7796s | sudo tee /boot/fb >/dev/null
sudo u-boot-update
sudo reboot
```

After reconnecting:

```bash
ls -l /dev/fb0
dmesg | grep -E 'fb_st7796s|graphics fb0' | tail -10
cat /sys/class/graphics/fb0/virtual_size
```

A framebuffer device by itself does not prove that the panel is displaying
pixels, so draw a test pattern or run the clock.

## Backlight dimming

The XIITIA module is specified for a 3.3 V PWM signal on `BL`, and the usual
3.5-inch board has a transistor between that pad and the LED backlight. Header
pin 12 is XGPIOB[19], which is also PWM[2]; the tracked configuration uses
`pwmchip0` channel 2 at 1 kHz. Move the `BL` wire from pin 1 to pin 12, and
leave `VCC` on pin 1. If your particular board wires `BL` straight to the LED
anodes instead of a transistor gate, add a small N-MOSFET buffer rather than
drawing the backlight current from the header pin.

The PWM pin is not muxed by the stock device tree. `scripts/backlight_setup.sh`
loads the PWM module, writes the VIVO_D2 pinmux register (`0x03001154`) to
function 6, exports channel 2, and sets the initial brightness. The installer
runs it once and also installs an `oz64-backlight.service` that repeats it at
boot.

Test the channel before moving the display wire if you want to be cautious:

```bash
sudo bash scripts/backlight_setup.sh
python3 -m src.backlight --chip pwmchip0 --channel 2 --brightness 50
```

The second command changes the PWM duty cycle but does not prove the panel is
lit until `BL` is on pin 12. If the screen is dark after moving the wire, check:

```bash
ls -l /sys/class/pwm/pwmchip0
cat /sys/class/pwm/pwmchip0/pwm2/{period,duty_cycle,enable}
dmesg | grep -i pwm
```

If the display module does not already have a 10 kΩ pulldown from `BL` to
ground, fit one so the backlight stays off while the PWM pin is not driven.
Do not connect `BL` to 5 V.

Brightness and the night schedule live in `config/settings.json`:

```json
"backlight": {
  "enabled": true,
  "pwm_chip": "pwmchip0",
  "pwm_channel": 2,
  "frequency_hz": 1000,
  "brightness": 100,
  "night_brightness": 10,
  "night_start": "22:00",
  "night_end": "07:00",
  "wake_seconds": 15
}
```

`brightness` is used during the day and whenever an alarm is ringing. The
clock dims to `night_brightness` during the night window and returns to full
brightness for `wake_seconds` after a button press. Set `night_brightness` to
0 to blank the backlight at night; the ringing alarm still uses the day level.

## Recovery

The original boot menu is saved as `/boot/extlinux/extlinux.before-tft`, and
`/etc/default/u-boot` is saved as `/etc/default/u-boot.pre-oz64-tft`. If the
board no longer boots, power it off, mount the SD card on another computer, and
restore `extlinux.before-tft` to `extlinux.conf` on the FAT boot partition.
Restore the saved `/etc/default/u-boot` on the root partition as well if the
boot menu will be regenerated. The stock device tree is left untouched; the
custom tree lives in a kernel-version-specific directory, so recheck it after a
kernel update.

## Buttons

Three momentary push buttons connect to free GPIOs on the Oz64 header. They are
wired **active-low**: one side of each switch goes to a GPIO line, the other side
goes to common ground. Each line needs an external **10 kΩ pull-up to +3V3**;
the SG2000 pinctrl driver does not reliably apply an internal pull-up on this
kernel. As a safety net, `scripts/backlight_setup.sh` also enables the pad
pull-ups directly for all three button lines at boot. That keeps a disconnected
or loose button line from floating low and looking permanently pressed, but it
does not replace the external resistors.

| Button | Oz64 physical pin | Header label | SoC port | GPIO device | Line |
| --- | ---: | --- | --- | --- | ---: |
| Snooze / Default Alarm | 11 | GPIO_17 | XGPIOB[11] | `/dev/gpiochip1` | 11 |
| Alarm mode on/off + dismiss | 13 | GPIO_27 | XGPIOB[12] | `/dev/gpiochip1` | 12 |
| Manual alarm selection | 15 | GPIO_22 | XGPIOB[22] | `/dev/gpiochip1` | 22 |

Use pin **9 (GND)** or **14 (GND)** for the common ground and pin **17
(+3V3)** for the pull-ups. Pins 11, 13, and 15 are adjacent odd pins, with GND
on pin 9 and +3V3 on pin 17, so the three buttons can share one ground rail and
one pull-up rail.

```text
                    Oz64 header
  +3V3 (pin 17) ──┬── 10 kΩ ── GPIO_17 (pin 11) ──[ SNOOZE ]──┐
                  ├── 10 kΩ ── GPIO_27 (pin 13) ──[ ALARM ]──┤
                  └── 10 kΩ ── GPIO_22 (pin 15) ──[ SCHEDULE ]──┴── GND (pin 9 or 14)
```

The buttons are the common 16 mm panel-mount momentary type. Those have four
terminals in two internally connected pairs; use one terminal from each pair
(diagonally opposite) so the switch is normally open. A two-terminal button
works the same way: one terminal to the GPIO line, one to ground.

Optional but recommended: fit a **100 nF ceramic capacitor** from each GPIO
line to ground, close to the button, to suppress electrical noise. The clock
also debounces every input in software (60 ms by default), so the capacitors are
not required for a bench test.

If a button only responds when its wire is touched or removed, the GPIO line is
floating. Check the 10 kΩ pull-up and check that pressing the switch actually
connects the GPIO line to ground. The setup script enables the internal pad
pull-up as a backup, but the switch still has to short the line to ground when
pressed. After repairing a button wire or removing a short, reset the button
reader without rebooting:

```bash
sudo bash scripts/refresh_buttons.sh
# or: sudo systemctl reload oz64-clock
```

To test the board input independently of a suspect switch, briefly touch a
jumper wire from the button's header pin to GND. For the blue button that is
pin 15. If the schedule screen opens, the GPIO and software are working and the
switch or its wiring needs attention.

Button colour convention:

| Colour | Button | Action |
| --- | --- | --- |
| Red | Snooze / Default Alarm | While ringing, silences the alarm for `snooze_minutes` (default 9); otherwise opens the Default Alarm editor |
| Green | Alarm Mode | Turns alarm mode off or on; off hides the alarm panel and centers the clock; dismisses while ringing |
| Blue | Schedule | Opens the manual alarm-selection list; dismisses a ringing alarm |

Do **not** use pins 19, 21, 23, 24, or 26: they carry the display's SPI3 bus and
control lines. Do not use pin 21 (XGPIOB[15]) for a button even though the
display does not read MISO. Pin 12 is the backlight PWM output, so reserve it
for `BL` and do not assign it to a button.

### Test the buttons

The GPIO character devices are normally owned by `root`. The service installer
adds a `gpio` group and a udev rule; after installing it, log out and back in
(or run `newgrp gpio`) so the `debian` user picks up the new group. Then:

```bash
sudo systemctl stop oz64-clock
cd ~/ce_psu4250
python3 -m src.buttons
```

The watcher prints `SNOOZE`, `TOGGLE`, or `SCHEDULE` as each button is pressed.
Press `Ctrl+C` to stop, then restart the clock service:

```bash
sudo systemctl start oz64-clock
```

If the watcher reports `Permission denied`, check the rule and group:

```bash
ls -l /dev/gpiochip1        # should show crw-rw---- root gpio
groups debian               # should include gpio
```

## Speaker and amplifier

The alarm sound is generated by `src/audio.py` and played with `aplay` from the
`alsa-utils` package. On the Oz64 the SG2000 DAC appears as the `cv182xadac`
playback card. Install the player with:

```bash
sudo apt-get update
sudo apt-get install -y alsa-utils
aplay -l                     # confirm the playback card and device number
```

Connect the board's left and right audio outputs to the PAM8403 inputs, then
connect one 40 mm 3 W 8 Ω speaker to each amplifier output channel. Power the
PAM8403 from 5 V and connect its ground to the board ground. The amplifier gain
is fixed; start with the speakers disconnected while testing, then connect
them and adjust the ALSA playback level with `alsamixer`.

The generated WAV files are stereo, so both speakers play the selected alarm
sound together. Each Default Alarm or event-type rule can choose a different
tone profile; see the alarm-sounds section in `README.md`. The complete wiring
diagram is in `hardware/speaker_wiring.svg`.

The clock still rings visually if `aplay`, the sound card, or the amplifier is
missing. In that case the alarm screen flashes as usual and the log records a
warning instead of failing.

The alarm player mutes and powers down the SG2000 DAC while idle (`DAC Playback
MUTE` and `DAC Playback Power Up/Down`), then powers it back up only while a
tone is playing. If the speakers still hiss with the DAC powered down, the noise
is coming from the PAM8403 or its 5 V supply; switch the amplifier's `SHDN` pin
or its 5 V feed with a GPIO/MOSFET if you need to eliminate that residual
noise.

### Check the stereo channels

The generated alarm WAV is stereo with the same tone on both channels, and the
ALSA mixer exposes two DAC channels. If only one speaker plays, check the
hardware path:

```bash
amixer -c cv182xadac contents      # both DAC values should be non-zero and off mute
speaker-test -D plughw:CARD=cv182xadac,DEV=0 -c 2 -t sine -l 1
```

`speaker-test` names the channel before each tone. If the left channel is
silent in the test:

1. Confirm the 3.5 mm plug is fully seated and is a stereo TRS plug; Tip is
   left, Ring is right, and Sleeve is ground.
2. Swap the two plugs at the PAM8403 inputs. If the silence moves to the other
   speaker, the fault is in the source jack or cable. If it stays on the same
   amplifier output, inspect that amplifier channel and its speaker wiring.
3. Verify each speaker is connected only across its own output pair (`L+`/`L−`
   or `R+`/`R−`) and that both channels share the amplifier ground with the
   Oz64.

If a left-only test is heard from the right speaker, the L/R feed is crossed;
check the Tip/Ring wires at the PAM8403 inputs. If a right-only test is then
silent, the left amplifier channel or left speaker is also open. Swap the
speakers at the amplifier outputs to tell those two apart: a working left
speaker on the right output means the left amplifier channel is faulty, while
a still-silent left speaker means the speaker or its wiring is open.

| Wire | 3.5 mm TRS contact | Signal | PAM8403 connection |
| --- | --- | --- | --- |
| Red | Tip | Left channel | L input |
| White | Ring | Right channel | R input |
| Black	| Sleeve | Ground | GND input |