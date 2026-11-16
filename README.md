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
There is no separate repeating alarm; every alarm comes from the calendar.
Pressing the green button hides the alarm panel and centers the date and time.
Text uses a built-in 5x7 bitmap font, which stays legible when scaled up for
larger displays; only the clock digits use seven-segment shapes. Inactive
seven-segment segments are drawn black so only the lit segments glow.

The drawing code uses only the Python standard library. It renders a 480×320
landscape canvas and rotates it in software when copying to the native
`/dev/fb0` framebuffer, so the panel does not need a kernel rotation setting.
The framebuffer copy also swaps red and blue because the ST7796 panel uses BGR
channel order; canvas values and PPM previews stay in normal RGB order. Each
update copies only the rectangles that changed, which keeps the once-per-second
refresh fast on the board.

### Alarm controls and screens

Three panel-mount buttons connect directly to the Oz64 header:

| Button | Header pin | GPIO | What it does |
| --- | ---: | --- | --- |
| Red — Snooze | 11 | `gpiochip1` line 11 | While ringing, silences the alarm for `snooze_minutes`; otherwise does nothing |
| Green — Alarm Mode | 13 | `gpiochip1` line 12 | Turns alarm mode off or on; dismisses a ringing alarm |
| Blue — Schedule | 15 | `gpiochip1` line 22 | Opens the manual alarm-selection screen |

The buttons are active-low with external 10 kΩ pull-ups to +3V3. The complete
pin table, wiring diagram, optional 100 nF noise capacitors, and a standalone
button test are in `hardware/wiring.md`.

When an alarm fires, the whole screen changes to a flashing deep-red alarm
display with the time, the alarm label, and the button prompts. The generated
two-beep tone loops through `aplay` until a button is pressed. Snoozing shows a
short confirmation and puts `SNOOZED HH:MM` in the next-alarm panel. Dismissing
(green while ringing) replaces the clock for `summary_seconds` with a greeting,
the date, and today's event list, then returns to the normal clock.

On the main clock screen, the green button is a master alarm-mode switch.
Turning alarm mode off stops any ringing or snoozed alarm, removes the bottom
alarm panel, and centers the date and time on the screen. Turning it back on
restores the same event alarms that were active before; the button never
changes which events are selected.

The blue button opens the manual alarm-selection screen. It lists every event
that overlaps the next 24 hours in large text and highlights the next event.
Red moves the highlight to the next event, green turns that event's alarm on or
off, and blue leaves the mode. The selected row uses a subtle dark-gray highlight that ends with the event
text rather than spanning the screen, and the red, green, and blue footer hints
use their button colours. An event whose alarm is on is drawn in green; there
is no separate alarm-status column. The mode also exits after 15 seconds
without a button press. The event list on the summary screen and in schedule
mode still uses the clearly labelled example calendar data until Google
Calendar synchronization is added.

### Event wake-up alarms

Each event type can have its own wake-up buffer. The `event_alarms` list in the
configuration names the valid types, how many minutes before the event the
alarm should ring, and whether that type may create an automatic alarm:

```json
"event_alarms": [
  {"name": "CLASS", "minutes_before": 45, "auto_alarm": true},
  {"name": "LUNCH", "minutes_before": 10, "auto_alarm": false},
  {"name": "STUDY", "minutes_before": 15, "auto_alarm": false},
  {"name": "PRACTICE", "minutes_before": 30, "auto_alarm": true},
  {"name": "DINNER", "minutes_before": 10, "auto_alarm": false}
]
```

Names match the calendar event name without regard to case, so `Class` and
`CLASS` use the same rule. Only the first matching event of each calendar day
becomes the automatic alarm; later matching events never create a second one.
A type with `auto_alarm: false` never creates an automatic alarm; it only
supplies its buffer when an event is enabled explicitly.

The green button in the manual alarm-selection screen overrides the automatic
choice for that one event. An event that is automatic can be turned off, and an
event that is off can be turned on; an event with no configured rule uses a
zero-minute buffer when switched on manually. Per-event overrides stay in
memory and are preserved across alarm-mode changes and until the clock
restarts.

Event alarms use the speaker, flashing screen, snooze, and dismiss controls.
If more than one alarm is due, the earliest one rings first, and the ringing
screen shows the event name and start time.

### Configuration

Settings live in `config/settings.json`:

```json
{
  "timezone": "America/New_York",
  "rotation": 270,
  "event_alarms": [
    {
      "name": "CLASS",
      "minutes_before": 45,
      "auto_alarm": true
    },
    {
      "name": "LUNCH",
      "minutes_before": 10,
      "auto_alarm": false
    },
    {
      "name": "STUDY",
      "minutes_before": 15,
      "auto_alarm": false
    },
    {
      "name": "PRACTICE",
      "minutes_before": 30,
      "auto_alarm": true
    },
    {
      "name": "DINNER",
      "minutes_before": 10,
      "auto_alarm": false
    }
  ],
  "buttons": {
    "chip": "/dev/gpiochip1",
    "snooze": 11,
    "toggle": 12,
    "schedule": 22,
    "debounce_ms": 60,
    "poll_ms": 20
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
| `event_alarms` | List of `{"name": "CLASS", "minutes_before": 45, "auto_alarm": true}` rules. Names are case-insensitive; `minutes_before` is 0–720 (default 15); `auto_alarm` defaults to `true`. Only the first matching event of each day alarms automatically. |
| `buttons.chip` | GPIO character device. The Oz64 header buttons are on `/dev/gpiochip1`. |
| `buttons.snooze`, `toggle`, `schedule` | GPIO line numbers; each must be different. Defaults are 11, 12, and 22. `schedule` is the blue manual-selection button. The old `cancel` key is still accepted for compatibility. |
| `buttons.debounce_ms` | Software debounce time; the default 60 ms is reliable for panel buttons. |
| `buttons.poll_ms` | How often the main loop samples the GPIO lines. |
| `snooze_minutes` | Snooze length, 1–60 minutes. |
| `summary_seconds` | How long the post-dismiss greeting and event summary stays on screen, 0–300 seconds. `0` returns straight to the clock. |
| `sound` | `true` to play the generated alarm tone, `false` for a silent visual alarm. |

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
```

`--snapshot` writes a PPM preview and `--no-fb` renders without touching the
panel, which is useful for checking layout changes from a development machine.
`--screen alarm`, `--screen summary`, and `--screen schedule` preview the
ringing, post-dismiss, and manual selection screens.

Useful runtime options:

```bash
python3 -m src.main --test-alarm    # ring the next event alarm immediately
python3 -m src.main --no-buttons    # run the display without GPIO access
python3 -m src.main --no-sound      # visual alarm only
python3 -m src.main --debug         # verbose logs
```

Audio needs the `alsa-utils` package:

```bash
sudo apt-get update && sudo apt-get install -y alsa-utils
aplay -l
```

If `aplay` or the sound card is unavailable, the alarm still flashes normally
and the service log records a warning.

### Run it as a service

`scripts/install_service.sh` installs and enables `oz64-clock.service`, which
keeps the clock running after the SSH session closes and restarts it after a
reboot or crash. It also creates the `gpio` group, adds a udev rule so the
buttons are readable without root, adds `debian` to that group, and grants the
service access to the framebuffer, audio, and GPIO devices.

The clock does **not** depend on an SSH session. It runs under systemd as the
`debian` user, so closing the terminal, logging out, or disconnecting Wi-Fi has
no effect on the display. The service is enabled at boot with `Restart=always`,
so it also recovers on its own after a reboot or a crash.

#### Everyday service commands

Run these on the board as `debian`:

```bash
sudo systemctl start oz64-clock      # start it now
sudo systemctl stop oz64-clock       # stop it
sudo systemctl restart oz64-clock    # restart it
systemctl status oz64-clock          # is it running?
journalctl -u oz64-clock -f          # follow live logs (Ctrl+C to exit)
```

`systemctl status` should report `active (running)`. The service runs
`python3 -m src.main --config /home/debian/ce_psu4250/config/settings.json`
from the project directory.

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

The script writes `/etc/systemd/system/oz64-clock.service` and
`/etc/udev/rules.d/99-oz64-gpio.rules`, reloads systemd and udev, enables the
unit for boot, restarts it, and prints its status. Re-run it after changing GPIO
permissions or adding users:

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
