# Google Calendar Synchronized Alarm Clock

This project will be an alarm clock which when synchronized to your google calendar app and will wake you up according to your schedule and preferences.

## Display clock

The Oz64 drives a 320×480 XIITIA ST7796 SPI panel as a landscape clock. The
screen shows the local time as large seven-segment `HH:MM` digits, with the
seconds as a small superscript beside the minutes. The date runs above the
time in the display's uppercase font, for example
`FRIDAY, NOVEMBER 13, 2026`.
The lower area shows a large `Next Alarm` panel with the alarm time, the event
name, and the event time, for example `09:25 CLASS` over `SAT 10:10-11:00`.
Event names that do not fit are cut at the last whole character that fits and
end with a period, such as `ROBOTICS FOR EVE.`; the alarm time stays fixed on
the left. The same cut-and-period rule is used in the schedule list, ringing
screen, and post-dismiss summary. The font includes `&` for calendar titles
that use it.
There is no separate repeating alarm; every alarm comes from the calendar.
Pressing the green button hides the alarm panel and centers the date and time.
Text uses a built-in 5x7 bitmap font, which stays legible when scaled up for
larger displays; only the clock digits use seven-segment shapes. Inactive
seven-segment segments are drawn black so only the lit segments glow.

The drawing code uses only the Python standard library. It renders a 480×320
landscape canvas and rotates it in software when copying to the native
`/dev/fb0` framebuffer, so the panel does not need a kernel rotation setting.
Color constants are pre-packed for the ST7796 panel's BGR channel order, so
framebuffer copies stay direct and fast; PPM previews swap the channels back to
normal RGB. Each update copies only the rectangles that changed, which keeps
the once-per-second refresh fast on the board.

### Alarm controls and screens

Three panel-mount buttons connect directly to the Oz64 header:

| Button | Header pin | GPIO | What it does |
| --- | ---: | --- | --- |
| Red — Snooze | 11 | `gpiochip1` line 11 | While ringing, silences the alarm for `snooze_minutes`; otherwise opens the Default Alarm editor |
| Green — Alarm Mode | 13 | `gpiochip1` line 12 | Turns alarm mode off or on; dismisses a ringing alarm |
| Blue — Schedule | 15 | `gpiochip1` line 22 | Dismisses a ringing alarm; otherwise opens the manual alarm-selection screen |

The buttons are active-low with external 10 kΩ pull-ups to +3V3. The complete
pin table, wiring diagram, optional 100 nF noise capacitors, and a standalone
button test are in `hardware/wiring.md`.

When an alarm fires, the whole screen changes to a flashing deep-red alarm
display with the time, the alarm label, and the button prompts. The generated
built-in `beep` MP3 loops through `mpg123` until a button is pressed. Snoozing shows a
short confirmation and puts `SNOOZED HH:MM` in the next-alarm panel. Dismissing
(green or blue while ringing) replaces the clock for `summary_seconds` with a
greeting, the date, and today's event list, then returns to the normal clock.

On the main clock screen, the green button is a master alarm-mode switch.
Turning alarm mode off stops any ringing or snoozed alarm, removes the bottom
alarm panel, and centers the date and time on the screen. Turning it back on
restores the same event alarms that were active before; the button never
changes which events are selected.

The blue button opens the manual alarm-selection screen. The `DEFAULT ALARM`
is always the first row, followed by up to five event alarms. Red moves the
selection, green turns the selected alarm on or off, and blue leaves the mode.
A small left-pointing arrow immediately after the alarm name marks the selected
row, and the red, green, and blue footer hints use their button colours.
Selection does not change the text colour; only an alarm that is on is drawn in
green. The mode also exits after 15 seconds without a button press. Summary and
confirmation screens always have a timeout too, and the blue button opens the
manual schedule from them instead of being ignored.

When no alarm is sounding, the red button opens the Default Alarm editor. It
shows a `DEFAULT ALARM` title, an auto-exit countdown, colored button hints,
and `HH:MM`; the selected digit stays visible except for a brief blank each
second. Blue cycles that digit
through its valid values, and green advances to the next digit; green on the
last minute digit wraps back to the hour tens digit. The editor enforces valid
times (`00:00`–`23:59`), enabling the Default Alarm when a digit changes. Red
or 15 seconds without a button press returns to the clock. The time is saved to
`settings.json`. The event list on the summary screen and in schedule
mode shows the events synchronized from the configured calendars; with no
calendars configured, only the Default Alarm is available.

### Event wake-up alarms

Each calendar owns its alarm rule. The calendar's `name` is the event type;
its `minutes_before`, `auto_alarm`, and `sound` fields control every event
synchronized from that calendar. All calendars live in the gitignored
`config/calendars.local.json`; their secret URLs live only in the clock's
`/etc/oz64-clock.env` and are referenced by `url_env`:

```json
{
  "calendars": [
    {
      "name": "Class",
      "url_env": "CLASS_ICS_URL",
      "minutes_before": 45,
      "auto_alarm": true,
      "sound": "chime"
    },
    {
      "name": "Appointment",
      "url_env": "APPOINTMENT_ICS_URL",
      "minutes_before": 30,
      "auto_alarm": true,
      "sound": "bell"
    }
  ]
}
```

Calendar-name matching is case-insensitive. Only the earliest event of each
calendar day whose calendar has `auto_alarm: true` becomes the automatic
alarm, and the event must start before noon. Later events, and any event
starting at 12:00 or later, never create an automatic alarm. A calendar with
`auto_alarm: false` never creates an automatic alarm; it only supplies its
buffer when an event is enabled explicitly. An afternoon event can still ring
if it is turned on manually with the green button on the schedule screen.

The green button in the manual alarm-selection screen overrides the automatic
choice for that one event. An event that is automatic can be turned off, and an
event that is off can be turned on. Every event comes from a configured
calendar, so no event exists without one. Per-event overrides stay in memory
and are preserved across alarm-mode changes and until the clock restarts.

### Google Calendar sync

The clock reads a calendar through Google Calendar's read-only **Secret address
in iCal format**. This works on the headless board without OAuth:

1. Open Google Calendar on a computer.
2. Open **Settings → Settings for my calendars → [your calendar] → Integrate
   calendar**.
3. Copy **Secret address in iCal format**.
4. Add the secret URL to `/etc/oz64-clock.env` on the clock and a matching
   `url_env` entry to `config/calendars.local.json`.
5. Test once with:

```bash
python3 -m src.main --sync-calendar
```

Multiple calendars can be synchronized at once. Each entry has a `name`, a
`url_env` naming a variable in the clock's env file, and the alarm fields
described above. The calendar name is used as the event type for alarm-rule
matching, while the event title from the feed is kept for display:

```json
{
  "calendars": [
    {
      "name": "Class",
      "url_env": "CLASS_ICS_URL",
      "minutes_before": 45,
      "auto_alarm": true,
      "sound": "chime"
    },
    {
      "name": "Work",
      "url_env": "WORK_ICS_URL",
      "minutes_before": 30,
      "auto_alarm": true,
      "sound": "bell"
    }
  ]
}
```

With this example, an event titled `Algorithms` in the Class calendar is
displayed as `Algorithms`, but it uses that calendar's alarm rule: 45 minutes,
automatic, and the `chime` sound. If the same event appears in more than one
calendar, it is listed once and the first configured calendar's event type
wins.

A sync starts immediately when the clock service boots, before the normal
`calendar_refresh_minutes` (default 15) refresh interval. The service starts
after `network-online.target`, and the first sync retries with a short backoff
until it succeeds, so a slow DHCP lease or Wi-Fi reconnect does not leave the
clock on stale data for a full refresh interval. Parsed events are cached in
`data/calendar_events.json`, so the clock keeps using the last successful
download while offline.

The secret URL is a credential. Do not commit it, copy it to a development
machine, or put it in a backup. On the board, keep it only in
`/etc/oz64-clock.env` (mode `600`, owned by the clock user) and load it through
a systemd drop-in:

```bash
sudo install -d -m 755 /etc/systemd/system/oz64-clock.service.d
sudo install -o debian -g debian -m 600 /dev/null /etc/oz64-clock.env
sudoedit /etc/oz64-clock.env
# Add one line per calendar env name used in calendars.local.json:
# CLASS_ICS_URL=https://calendar.google.com/...
# WORK_ICS_URL=https://calendar.google.com/...
sudo tee /etc/systemd/system/oz64-clock.service.d/calendar.conf >/dev/null <<'EOF'
[Service]
EnvironmentFile=/etc/oz64-clock.env
EOF
sudo systemctl daemon-reload
sudo systemctl restart oz64-clock.service
```

The project directory, Git history, and its backups contain no calendar URL.
`config/calendars.local.json` stores only metadata and the env variable names.
If a URL is ever exposed, use Google Calendar's **Reset** button to invalidate
it.

The parser supports timed events and common recurring rules (daily, weekly,
monthly, yearly; `COUNT`, `UNTIL`, `INTERVAL`, `BYDAY`, `BYMONTHDAY`,
`BYMONTH`, `RDATE`, `EXDATE`, and moved `RECURRENCE-ID` instances). All-day
events are ignored because they do not have a useful alarm time.

Event alarms use the flashing screen, snooze, and dismiss controls. If more
than one alarm is due, the earliest one rings first, and the ringing screen
shows the event name and start time.

### Manage calendars from the web app

The clock exposes a small LAN API that lets the setup website add Google
Calendars without editing files over SSH. It listens on port `8080` by default:

```json
"web": {
  "enabled": true,
  "host": "0.0.0.0",
  "port": 8080
}
```

After opening the website and completing the setup pages, the **Google
Calendars** page lists the calendars already on the clock and accepts a new
calendar name, secret iCal URL, wake-up buffer, automatic-alarm switch, and
sound. Adding a calendar saves it and wakes the calendar-sync thread so the new
feed is fetched immediately.

All calendars are stored in `config/calendars.local.json`, which is ignored by
Git and written with mode `600`. Each entry references its secret URL through
`url_env`; the URL itself is written to `/etc/oz64-clock.env` on the clock and
is never stored in `calendars.local.json`, written to
`config/settings.json`, or returned by the API. The website only ever sees
`has_url: true`. Adding or removing a calendar updates both files on the clock.
A calendar cannot reuse an existing calendar name or feed URL.

The API is intentionally small:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/calendars` | List calendars (secrets omitted), last sync time, and last error |
| `POST` | `/api/calendars` | Add `{name, url, minutes_before, auto_alarm, sound}` |
| `DELETE` | `/api/calendars/<name>` | Remove a calendar and its env URL |
| `POST` | `/api/calendars/sync` | Wake the sync thread for an immediate refresh |
| `GET` | `/health` | Liveness check for the clock service |

The board address saved on the website must include this port, for example
`http://192.168.1.140:8080`. The website's Node server forwards requests to the
clock server-side, so the browser never receives the secret iCal URL. The API
has no separate login; keep the board on a trusted Wi-Fi network, or set
`web.enabled` to `false` and manage `config/calendars.local.json` directly.
Disable the API entirely with the `--no-web` command-line option.

### Alarm sounds

The two 40 mm 3 W 8 Ω speakers are driven by the left and right channels of a
PAM8403 stereo amplifier. See `hardware/speaker_wiring.svg` for the full wiring
diagram.

Every alarm sound is stored as an MP3 file. Built-in profiles are `beep`,
`chime`, `pulse`, `rise`, `bell`, and `siren` in `media/sounds/*.mp3`. Sounds
imported from the website's Alarms page are saved to `media/sounds/custom/`
(gitignored) as MP3 files (max 10 MB). Playback uses `mpg123` resampled to
16 kHz through the SG2000 DAC, so imported 44.1 kHz MP3s also play on the
board. The Default Alarm and every calendar's alarm rule can choose any
sound by its identifier with a `sound` key. Rules without a `sound` use `beep`.
The top-level `sound` boolean remains the master audio switch.

The DAC is muted and powered down whenever no alarm is playing, so the PAM8403
input is silent and the speakers do not hiss while the clock is idle. The alarm
player (`ToneAlarm`) powers the DAC up just before playback and returns it to
the muted/powered-down state when the alarm stops. The ALSA controls used are
`DAC Playback MUTE` and `DAC Playback Power Up/Down` on the `cv182xadac` card.

### Backlight dimming

The XIITIA 3.5-inch TFT specifies `BL` as a 3.3 V PWM input, so the Oz64 can
dim the backlight. The display's `BL` wire moves from +3V3 to header pin 12
(XGPIOB[19], PWM[2]); `scripts/backlight_setup.sh` selects the pinmux, loads the
PWM module, exports `pwmchip0` channel 2, and sets full brightness. The
installer also installs an `oz64-backlight.service` that repeats this at boot,
and ignores the dimmer when the PWM hardware is unavailable.

The clock uses full brightness during the day, dims to `night_brightness`
inside the `night_start`–`night_end` window, and goes back to full brightness
for `wake_seconds` after any button press. A ringing alarm always uses the day
brightness, even at night. Setting `night_brightness` to 0 blanks the backlight
at night.

Test the channel without changing the panel wiring:

```bash
sudo bash scripts/backlight_setup.sh
python3 -m src.backlight --chip pwmchip0 --channel 2 --brightness 50
```

See `hardware/wiring.md` for the pinmux details and troubleshooting.

### Wi-Fi hotspot

The board keeps its normal Wi-Fi client connection (`wlan0`) and also
broadcasts a setup hotspot (`wlan0ap`). The AIC8800 radio supports concurrent
managed + AP mode, so the clock stays on the home network while the hotspot is
available for first-time setup. The defaults are:

| Setting | Default |
| --- | --- |
| SSID | `CE-PSU4250-Board` |
| Password | `oz64clock` |
| Board/API address | `http://192.168.42.1:8080` |
| DHCP range | `192.168.42.10`–`192.168.42.100` |

Join the hotspot from a phone or laptop, open the setup website, and use
`http://192.168.42.1:8080` as the clock address. `dnsmasq` serves DHCP and DNS
on `wlan0ap`, and NAT forwards client traffic through `wlan0`, so devices on the
hotspot can still reach the internet.

The hotspot settings live in `/etc/oz64-hotspot.conf` (mode `600`) and are
created by `scripts/install_service.sh`. Edit them and restart the service:

```bash
sudoedit /etc/oz64-hotspot.conf
sudo systemctl restart oz64-hotspot
systemctl status oz64-hotspot
journalctl -u oz64-hotspot -f
```

Change `HOTSPOT_SSID`, `HOTSPOT_PASSPHRASE`, or `HOTSPOT_CHANNEL` there. Set
`HOTSPOT_PASSPHRASE=""` for an open network (not recommended). The hotspot
service starts at boot independently of `oz64-clock.service`, and the clock API
is reachable at `192.168.42.1:8080` because the `web` settings bind to
`0.0.0.0`.

### Wi-Fi networks

The **Wi-Fi** page in the setup website lists the networks saved in the
board's `/etc/wpa_supplicant.conf`, lets you add a new network (SSID and
password), and lets you move saved networks up or down. The clock tries the top
network first. The numeric priority is kept on the backend only and is not
shown in the website.

The clock API talks to a small root-owned helper installed as
`/usr/local/sbin/oz64-wifi`, with a narrow sudo rule in
`/etc/sudoers.d/oz64-wifi`. The helper uses `wpa_cli` to read saved networks,
add a WPA2/open network, and set priorities, then runs `save_config` to persist
the changes. Before writing, it copies the current configuration to
`/etc/wpa_supplicant.conf.oz64-backup`. The helper returns only the SSID,
network id, priority, and current/disabled flags — it never reads or prints
PSKs, and the website never stores the password.

Applying a new order changes the live wpa_supplicant priorities immediately. If
a higher-priority network is in range, the clock may switch to it and the
website connection can briefly drop. Keep the network you want the clock to use
at the top of the list. Newly added networks are appended at the bottom until
you reorder them.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/wifi` | List saved networks, highest priority first |
| `POST` | `/api/wifi/add` | Add `{"ssid": "...", "password": "..."}` |
| `POST` | `/api/wifi/order` | Apply `{"order": [networkId, ...]}` |

### Configuration

Settings live in `config/settings.json`:

```json
{
  "timezone": "America/New_York",
  "rotation": 270,
  "calendar_refresh_minutes": 15,
  "default_alarm": {
    "time": "07:30",
    "enabled": false,
    "sound": "beep"
  },
  "buttons": {
    "chip": "/dev/gpiochip1",
    "snooze": 11,
    "toggle": 12,
    "schedule": 22,
    "debounce_ms": 60,
    "poll_ms": 20
  },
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
  },
  "web": {
    "enabled": true,
    "host": "0.0.0.0",
    "port": 8080
  },
  "snooze_minutes": 9,
  "summary_seconds": 10,
  "sound": true
}
```

| Key | Meaning |
| --- | --- |
| `timezone` | IANA timezone name. Use `"local"` to follow the board's system timezone. |
| `rotation` | `90` or `270` for landscape. The current mounting uses `270`; switch to `90` to flip the picture 180°. `0` and `180` are portrait. |
| `calendars` | Legacy key still read for compatibility. All calendars are now stored in the gitignored `config/calendars.local.json`; each entry has `name`, `url_env`, and optional `minutes_before` (0–720, default 15), `auto_alarm` (default `true`), and `sound` (default `beep`). The calendar name is used as the event type for alarm rules; events keep their real titles. |
| `calendar_refresh_minutes` | Background refresh interval, 1–1440 minutes. Default 15. |
| `default_alarm` | `{"time": "07:30", "enabled": false, "sound": "beep"}`. The manually edited daily alarm shown at the top of the selection screen. It is enabled automatically when its time is changed. |
| `buttons.chip` | GPIO character device. The Oz64 header buttons are on `/dev/gpiochip1`. |
| `buttons.snooze`, `toggle`, `schedule` | GPIO line numbers; each must be different. Defaults are 11, 12, and 22. `schedule` is the blue manual-selection button. The old `cancel` key is still accepted for compatibility. |
| `buttons.debounce_ms` | Software debounce time; the default 60 ms is reliable for panel buttons. |
| `buttons.poll_ms` | How often the main loop samples the GPIO lines. |
| `backlight.enabled` | Enables PWM brightness control. Leave `false` when `BL` is wired directly to +3V3. |
| `backlight.pwm_chip` | PWM chip name. Header pin 12 is PWM[2] on `pwmchip0`. |
| `backlight.pwm_channel` | PWM channel inside the chip. Pin 12 uses channel 2. |
| `backlight.frequency_hz` | PWM frequency, 100–50000 Hz; 1000 Hz is a good default. |
| `backlight.brightness` | Daytime and ringing brightness, 1–100%. |
| `backlight.night_brightness` | Night brightness, 0–100%. `0` turns the backlight off. |
| `backlight.night_start`, `night_end` | Local `HH:MM` night window; it may cross midnight. Equal times keep the day level all day. |
| `backlight.wake_seconds` | How long a button press restores full brightness at night; 0 disables the boost. |
| `web.enabled` | Enables the LAN calendar-management API used by the setup website. Default `true`. |
| `web.host` | Bind address for the API. `0.0.0.0` makes it reachable on the Wi-Fi network; `127.0.0.1` makes it local-only. |
| `web.port` | API port, 1–65535. Default `8080`; include it in the website's board address. |
| `snooze_minutes` | Snooze length, 1–60 minutes. |
| `summary_seconds` | How long the post-dismiss greeting and event summary stays on screen, 0–300 seconds. `0` returns straight to the clock. |
| `sound` | Master audio switch. `true` plays the selected alarm profile, `false` for a silent visual alarm. |

The board's system clock is synchronized over NTP, so the displayed time is
correct after boot without any manual setting. The system timezone was also set
to `America/New_York` with `sudo timedatectl set-timezone America/New_York`.

### Run it manually

From the project directory on the board:

```bash
python3 -m src.main                 # run until interrupted
python3 -m src.main --once          # draw one frame
python3 -m src.main --frames 5      # draw five frames
python3 -m src.main --snapshot preview.ppm --no-fb --at 2026-11-13T14:05:09
python3 -m src.main --snapshot alarm.ppm --screen alarm --no-fb
python3 -m src.main --snapshot summary.ppm --screen summary --no-fb
python3 -m src.main --snapshot schedule.ppm --screen schedule --no-fb
python3 -m src.main --snapshot manual.ppm --screen manual --no-fb
```

`--snapshot` writes a PPM preview and `--no-fb` renders without touching the
panel, which is useful for checking layout changes from a development machine.
`--screen alarm`, `--screen summary`, `--screen schedule`, and `--screen manual`
preview the ringing, post-dismiss, manual selection, and Default Alarm editor
screens.

Useful runtime options:

```bash
python3 -m src.main --test-alarm      # ring the next event alarm immediately
python3 -m src.main --sync-calendar   # fetch and cache the calendars once
python3 -m src.main --no-buttons      # run the display without GPIO access
python3 -m src.main --no-sound        # visual alarm only
python3 -m src.main --no-backlight    # leave the PWM backlight untouched
python3 -m src.main --no-web          # disable the LAN calendar API
python3 -m src.main --debug           # verbose logs
```

Audio needs the `alsa-utils`, `mpg123`, and `ffmpeg` packages (`ffprobe` is
used to measure MP3 duration):

```bash
sudo apt-get update && sudo apt-get install -y alsa-utils mpg123 ffmpeg
aplay -l
```

If `mpg123` or the sound card is unavailable, the alarm still flashes normally
and the service log records a warning.

### Run it as a service

`scripts/install_service.sh` installs and enables `oz64-clock.service`, which
keeps the clock running after the SSH session closes and restarts it after a
reboot or crash. It also creates the `gpio` group, adds udev rules so the
buttons and backlight PWM are writable without root, adds `debian` to that
group, and grants the service access to the framebuffer, audio, and GPIO
devices. The `oz64-backlight.service` oneshot runs the PWM pinmux and export
setup before the clock starts at every boot, and the clock waits for
`network-online.target` before its first calendar sync.

The clock does **not** depend on an SSH session. It runs under systemd as the
`debian` user, so closing the terminal, logging out, or disconnecting Wi-Fi has
no effect on the display. The service is enabled at boot with `Restart=always`,
so it also recovers on its own after a reboot or a crash.

The same service starts the calendar-management API on port `8080` (controlled
by the `web` settings block). The website reaches the board at
`http://<board-ip>:8080`; no extra service or root port binding is required.

#### Everyday service commands

Run these on the board as `debian`:

```bash
sudo systemctl start oz64-clock      # start it now
sudo systemctl stop oz64-clock       # stop it
sudo systemctl restart oz64-clock    # restart it
sudo systemctl reload oz64-clock     # reopen the GPIO buttons only
systemctl status oz64-clock          # is it running?
journalctl -u oz64-clock -f          # follow live logs (Ctrl+C to exit)
```

`systemctl reload` sends `SIGHUP` to the clock. The app closes and re-opens the
button GPIO lines and starts a fresh debounce state, without restarting the
process or clearing in-memory per-event alarm overrides. There is also a
convenience script:

```bash
sudo bash scripts/refresh_buttons.sh
```

`systemctl status` should report `active (running)`. The service runs
`python3 -m src.main --config /home/debian/ce_psu4250/config/settings.json`
from the project directory. Button presses appear in the log with their
physical colour and function, for example
`Button pressed: [BLUE] SCHEDULE (manual selection)`.

#### Run it in the foreground for debugging

A foreground run prints its output to your terminal and is useful when
investigating a problem. Stop the service first so the two processes do not
compete for the framebuffer:

```bash
sudo systemctl stop oz64-clock
cd /home/debian/ce_psu4250
python3 -m src.main --config config/settings.json
```

Press `Ctrl+C` to stop, then hand control back to systemd:

```bash
sudo systemctl start oz64-clock
```

#### Reinstall or recover the service

If the service is missing (for example after reflashing the SD card), recreate
and enable it from the project directory:

```bash
cd /home/debian/ce_psu4250
sudo bash scripts/install_service.sh
```

The script writes `/etc/systemd/system/oz64-clock.service`,
`/etc/udev/rules.d/99-oz64-gpio.rules`, `/usr/local/sbin/oz64-wifi`, and
`/etc/sudoers.d/oz64-wifi`, reloads systemd and udev, enables the units for
boot, restarts them, and prints their status. Re-run it after changing GPIO
permissions, adding users, or updating the Wi-Fi helper:

```bash
sudo bash scripts/install_service.sh
```

### Deploy from a development machine

`scripts/deploy.sh` copies the project to the board, runs the tests there, and
restarts the service:

```bash
scripts/deploy.sh debian@192.168.1.140
```

The default host is already `debian@192.168.1.140`, so `scripts/deploy.sh` with
no arguments works on the current bench setup.

`config/calendars.local.json` and `.env` are excluded from the copy, so
deploying from a development machine never overwrites the calendars on the board
or uploads a local secrets file.

### Tests

The clock, display, alarm, event filter, scheduler, button decoder, audio
generator, and settings layers are covered by unit tests that do not need the
panel or GPIO hardware:

```bash
python3 -m unittest discover -s tests -v
```

The button tests use a fake line reader, so they run on a development machine.
On the board, `python3 -m src.buttons` is the hardware-level check.

To exercise the alarm without waiting for its scheduled time:

```bash
sudo systemctl stop oz64-clock
cd ~/ce_psu4250
python3 -m src.main --test-alarm
```

Press the red button to snooze, or green to dismiss and see the event summary.
On the main screen, green toggles alarm mode and blue opens manual alarm
selection. `Ctrl+C` stops the foreground run; then restart the service.

This project will have several components:

1. Clock
    - Keep track of time
    - display current time
    - handle data/time calculations
2. Calendar Synchronization
    - Connects to a calendar service over Wi-Fi
    - Downloads upcoming events
    - Determines relevant events
3. Alarm Scheduler
    - Takes the calendar information and user settings
    - calculates appropriate wake-up time
    - programs the alarm
4. User Settings
    - Which events should trigger wake up
    - How much of a buffer should specific events give
5. Physical Interface
    - Buttons for snooze/dismiss
    - diplay time/alarm/next event
    - speaker for alarm sound
6. Additonal/Potential Features
    - Gradually increase alarm volume
    - Customize alarm sound
    - Different alarm sound for different types of events
    - Back up per-event alarm overrides based on day of week

## Project Timeline

The software feature set should be complete by the end of Week 6, leaving Weeks 7 and 8 for building and testing the enclosure.

| Week of | Focus | Milestones |
| --- | --- | --- |
| Oct 19 | Define and scaffold the software | Confirm the minimum viable features and component interfaces; set up the project, development workflow, and configuration; verify the board can run a small test program. |
| Oct 26 | Clock and physical interface | Display the current time; connect and test the display and buttons; establish the basic screen and snooze/dismiss behavior. |
| Nov 2 | Calendar synchronization | Choose and configure the Google Calendar access method; retrieve upcoming events over Wi-Fi; handle missing connectivity and calendar errors. |
| Nov 9 | Event selection and alarm scheduling | Add event filters and wake-up buffers; calculate and schedule alarm times; add the user settings needed for the minimum viable version. |
| Nov 16 | Alarm and device integration | Connect and test the speaker or buzzer; integrate the clock, calendar, scheduler, settings, display, and controls on the board. |
| Nov 23 | End-to-end testing and software completion | Test normal operation, restart behavior, time/calendar failures, and alarm controls; fix critical issues and document setup. Freeze the software feature set by the end of the week. |
| Nov 30 | Enclosure design and first build | Measure the assembled components; plan access to the display, buttons, speaker, power, and ventilation; build the first enclosure version. |
| Dec 7 | Enclosure completion and final testing | Finish and assemble the body; fit and secure the components; test the complete clock in its enclosure and make final physical adjustments. |

Keep optional features such as custom sounds, gradual volume, and event-specific
alarms out of the Week 1–6 commitment. Add them only if the minimum viable
software is complete and stable before the end of Week 6.

---

# Web Application

A modern, responsive web app for configuring the alarm clock's development
board. After signing in and connecting to the board, the app opens a dashboard
with direct navigation to every feature:

```
Login ──► Board connection ──► Dashboard ──┬── Settings (/settings)
                                           ├── Clock address (/url)
                                           ├── Google Calendars (/calendars)
                                           ├── Wi-Fi (/wifi)
                                           └── Board connection (/board)
```

## Quick start

Requirements: **Node.js 18+** (developed against Node 24).

```bash
# 1. Install dependencies
npm install

# 2. (Optional) configure via environment
cp .env.example .env      # then edit values as needed

# 3. Run
npm start                 # or: npm run dev  (auto-restarts on change)
```

Then open <http://127.0.0.1:4250>.

On macOS, if the website says it cannot reach the clock but
`curl http://<board-ip>:8080/health` works, allow your terminal (and Node) in
**System Settings → Privacy & Security → Local Network**.

**Demo account** (configurable via `.env`):

| Username | Email               | Password   |
| -------- | ------------------- | ---------- |
| `demo`   | `demo@example.com`  | `demo1234` |

You can sign in with either the username or the email.

## Pages

### Page 1 — Login (`/`)

- Username/email + password fields, with a password-visibility toggle.
- Client-side and server-side validation with inline error messages.
- Credentials verified against a scrypt-hashed password; the session id is
  regenerated on login to prevent session fixation.
- Successful login redirects to the board connection page. Visiting `/` while
  already signed in redirects to the dashboard.

### Page 2 — Development board connection (`/board`)

- Shows the board's default Wi-Fi hotspot **SSID** and board address.
- **Connect over** dropdown defaults to the hotspot and also lists the saved
  Wi-Fi network names read from the clock's Wi-Fi page (`/api/wifi`).
  If the board has no saved networks (or cannot be reached yet), the hotspot is
  the only option. The website stores only the selected network name in the
  session — never passwords, network ids, or full saved-network records.
- When a saved network is selected, the reachability probe uses the saved clock
  address for that network when available.
- Wi-Fi password field (client-side only — see note below). The default board
  hotspot password is `oz64clock` unless changed in `/etc/oz64-hotspot.conf`.
- Connection states: **Disconnected → Connecting → Connected / Connection failed**.
- **Connect** performs a real reachability probe against the board address.
  The board is only considered reachable if the request actually succeeds;
  a successful connection is never faked.
- Once the board is verified, the app redirects to the dashboard. Connection
  state is stored in the session.

> **Why can't the page connect to Wi-Fi directly?** Browsers are not allowed to
> change the device's Wi-Fi connection. The realistic workflow is: open your
> operating system's Wi-Fi settings, join the board's hotspot, then return to
> this page and press **Connect** to verify. The password is entered by the user
> in their OS settings and is **never transmitted** to this server.

### Page 3 — Clock address (`/url`)

- Clearly labelled URL field with the placeholder `http://192.168.42.1:8080`.
- Client-side and server-side validation (must be a valid `http`/`https` URL).
- Displays the submitted URL, supports editing/replacing it, and preserves it
  across navigation (stored in the session).
- **Go to dashboard** opens the dashboard once an address is saved.
- **Clear** removes it, **Back** returns to the dashboard, and **Log out** ends the session.

> **URL behavior:** the address points at the clock's LAN API (port `8080` by
> default). The Node server uses it, server-side, when managing calendars,
> sounds, or Wi-Fi priorities. The browser never opens or embeds it, and the
> clock's secret iCal URLs are never returned to the browser.

### Dashboard (`/dashboard`)

- Opens automatically after a successful board connection.
- Shows board and clock-address status and links directly to Board connection,
  Clock address, Google Calendars, Alarms, and Wi-Fi.
- A shared top navigation bar is available on every feature page so the app is
  not a linear wizard.

### Settings (`/settings`)

The Settings hub at `/settings` links to dedicated pages for every clock
setting:

- **General** (`/settings/general`): timezone, snooze time, audio volume, and
  location (latitude/longitude). Location can also be filled from the browser.
- **Display** (`/settings/display`): day brightness, night brightness with a
  dimming toggle (turning it off matches night brightness to day brightness),
  night start/end with optional **sunrise/sunset syncing based on location**,
  wake-boost seconds, and font type using real installed fonts (`DejaVu Sans`, `DejaVu Serif`, `DejaVu Sans Mono`, `DejaVu Sans Bold`).
  Sunrise and sunset are calculated locally from the saved coordinates and
  timezone.
- **Alarms** (`/settings/alarms`): default alarm time/enabled/sound, MP3 sound
  import, list, test playback, and remove. Sounds shorter than 5 seconds loop
  to reach at least 5 seconds, and longer sounds play once in full.
- **Calendars** (`/settings/calendars`): lists only the calendars on the clock.
  The **+** button beside Refresh/Sync opens the add-calendar page
  (`/settings/calendars/add`); **Edit** beside each calendar opens
  `/settings/calendars/edit?name=...` for name, minutes-before, automatic
  alarm, and sound (the secret URL is hidden and cannot be changed).
- **Wi-Fi** (`/settings/wifi`): lists/reorders saved networks; the **+** button
  opens `/settings/wifi/add` for adding a network.
- Settings changes validate, save to `config/settings.json`, and apply live.
- Old `/alarms`, `/audio`, `/calendars`, and `/wifi` URLs redirect into Settings.

### Page 4 — Google Calendars (`/calendars`)

- Lists the calendars currently configured on the clock, marking each as
  **Added here** or **Clock config**.
- Adds a calendar with a name, secret iCal URL, minutes-before buffer, automatic
  alarm switch, and any built-in or imported alarm sound.
- **Remove** deletes a calendar from `config/calendars.local.json` and removes
  its URL entry from `/etc/oz64-clock.env`.
- **Sync now** asks the clock to refresh immediately; **Refresh** reloads the
  list and shows the last sync time or error.
- The secret iCal URL is written only to the clock's owner-only
  `/etc/oz64-clock.env` and is never displayed again.

### Wi-Fi (`/wifi`)

- Lists every Wi-Fi network saved on the clock in connection order.
- Adds a new network by SSID and password (leave the password blank for an
  open network). The password is forwarded only to the board and is not stored
  by the website.
- Marks the currently connected network and any disabled networks.
- Up/down arrow buttons move a network in the list; **Apply order** writes the
  new order to the clock. The numeric priority is backend-only.
- The page warns that applying a new order can make the clock roam to a
  higher network in the list, which may briefly interrupt the website connection.
- **Refresh** reloads the saved list; **Back to dashboard** returns to the dashboard.

## Architecture

```
server/                     # backend (Express)
  index.js                  # app bootstrap, middleware wiring, page routes
  config.js                 # env-driven configuration
  middleware/
    auth.js                 # session guards (API + page routes)
    security.js             # security headers + Content-Security-Policy
    rateLimit.js            # login rate limiting
    validate.js             # input validation/sanitisation helpers
  clock.js                  # shared server-side clock API proxy
  routes/
    auth.js                 # /api/auth      (login, logout, me)
    board.js                # /api/board     (details + connection state)
    url.js                  # /api/url       (get/save/clear)
    calendars.js            # /api/calendars (proxy to the clock's LAN API)
    sounds.js               # /api/sounds    (MP3 upload/list/delete/test proxy)
    settings.js             # /api/settings  (read/update clock settings)
    wifi.js                 # /api/wifi      (list/reorder saved networks)
  store/
    password.js             # scrypt hashing (node:crypto)
    users.js                # in-memory user store (seeded demo account)

public/                     # frontend (no build step)
  login.html board.html dashboard.html settings.html url.html calendars.html audio.html wifi.html
  css/styles.css            # shared dark theme
  js/
    api.js                  # JSON API client
    guard.js                # client-side route guard + logout
    ui.js                   # DOM/UI helpers
    login.js board.js dashboard.js settings.js url.js calendars.js audio.js wifi.js
```

- **Frontend/backend separation:** all state lives behind `/api/*`; the frontend
  is plain ES modules served statically.
- **Protected routes:** the server redirects unauthenticated page requests to
  `/` and returns `401` for protected APIs. The client guard is a second layer.
- **Session management:** signed, `httpOnly`, `SameSite=Lax` session cookie with
  an 8-hour rolling lifetime (configurable).
- **Input handling:** all inputs are validated and normalised server-side;
  JSON bodies are size-limited.
- **Clock proxy:** `/api/calendars`, `/api/sounds`, and `/api/wifi` require a
  session, forward only the expected fields to the saved board address, and keep
  secrets out of browser responses. MP3 uploads are size-limited to 10 MB.
- **Security:** strict CSP, `nosniff`, `X-Frame-Options: DENY`, no `X-Powered-By`,
  login rate limiting, and timing-safe credential checks.

## Configuration

All settings are optional and read from the environment (or a `.env` file).
See `.env.example` for the full list, including `PORT`, `SESSION_SECRET`,
`AUTH_USERNAME`/`AUTH_EMAIL`/`AUTH_PASSWORD`, `BOARD_SSID`, `BOARD_URL`, and
`BOARD_PASSWORD_REQUIRED`. `BOARD_URL` should include the clock API port, for
example `http://192.168.42.1:8080`.

> For production, set a strong `SESSION_SECRET` and serve over HTTPS with
> `SESSION_SECURE=true`.

## Testing

The app was verified end-to-end with a headless browser: login (including
validation and the password toggle), the real board reachability workflow, URL
validation/display/persistence/clear, logout, and protected-route redirects.
The calendar-management flow was also exercised end-to-end against the Python
clock API: add, list, sync, remove, secret-URL redaction, and the owner-only
local calendar file. The Python side has automated tests for the API, validation,
storage, and sync wake-up.

## Extending

- Swap `server/store/users.js` for a database — routes only use its exported helpers.
- Add API endpoints under `server/routes/` and mount them in `server/index.js`.
- Extend the clock API in `src/webapi.py` as new settings become editable online.
