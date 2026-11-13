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
| BL | 1 | +3V3 |

Wire the display with the Oz64 powered off. VCC and BL both need 3.3 V, so run
a short jumper from pin 1 to each of them, or use a breadboard rail. The
display uses SPI3; SDA and SCL are its data and clock inputs, not I²C.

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

## Recovery

The original boot menu is saved as `/boot/extlinux/extlinux.before-tft`, and
`/etc/default/u-boot` is saved as `/etc/default/u-boot.pre-oz64-tft`. If the
board no longer boots, power it off, mount the SD card on another computer, and
restore `extlinux.before-tft` to `extlinux.conf` on the FAT boot partition.
Restore the saved `/etc/default/u-boot` on the root partition as well if the
boot menu will be regenerated. The stock device tree is left untouched; the
custom tree lives in a kernel-version-specific directory, so recheck it after a
kernel update.

## Later: buttons, speaker, and amplifier

The button, speaker, and PAM8403 amplifier wiring will be added with the alarm
integration milestone. The current clock uses only the display.

- Buttons: snooze, dismiss, and alarm toggle to GPIO inputs with pull-ups.
- Speaker: 3 W 8 Ω mini speaker driven by a PAM8403 amplifier.
- Amplifier: 3.3 V/5 V supply, audio input from the Oz64, speaker on the
  amplifier outputs.
