# Google Calendar Synchronized Alarm Clock

This project will be an alarm clock which when synchronized to your google calendar app and will wake you up according to your schedule and preferences.

## Display clock

The Oz64 drives a 320×480 XIITIA ST7796 SPI panel as a landscape clock. The
screen shows the local time as large seven-segment `HH:MM` digits, with the
seconds as a small superscript beside the minutes. The date runs across the top in the display's uppercase
font, for example `FRIDAY, NOVEMBER 13, 2026`. 
The lower
area is split into
a `Today's Events` panel on the left and a `Next Alarm` panel on the right.
Event rows read as `Event: HH:MM - HH:MM`, with every time range starting in
the same column. The rows currently use clearly labelled example data; they
will be replaced by calendar events. Inactive seven-segment segments are drawn black so
only the lit segments glow.

The drawing code uses only the Python standard library. It renders a 480×320
landscape canvas and rotates it in software when copying to the native
`/dev/fb0` framebuffer, so the panel does not need a kernel rotation setting.
Each update copies only the rectangles that changed, which keeps the once-per-
second refresh to roughly 15 ms on the board.

### Configuration

Settings live in `config/settings.json`:

```json
{
  "timezone": "America/New_York",
  "rotation": 270,
  "alarm": null
}
```

| Key | Meaning |
| --- | --- |
| `timezone` | IANA timezone name. Use `"local"` to follow the board's system timezone. |
| `rotation` | `90` or `270` for landscape. The current mounting uses `270`; switch to `90` to flip the picture 180°. `0` and `180` are portrait. |
| `alarm` | Optional `{"time": "07:30", "label": "Class", "enabled": true}`. Set to `null` when no alarm is scheduled. |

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
```

`--snapshot` writes a PPM preview and `--no-fb` renders without touching the
panel, which is useful for checking layout changes from a development machine.

### Run it as a service

`scripts/install_service.sh` installs and enables `oz64-clock.service`, which
keeps the clock running after the SSH session closes and restarts it after a
reboot or crash.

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

The script writes `/etc/systemd/system/oz64-clock.service`, reloads systemd,
enables the unit for boot, restarts it, and prints its status.

### Deploy from a development machine

`scripts/deploy.sh` copies the project to the board, runs the tests there, and
restarts the service:

```bash
scripts/deploy.sh debian@172.20.10.13
```

### Tests

The clock and display layers are covered by unit tests that do not need the
panel:

```bash
python3 -m unittest discover -s tests -v
```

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
    - Backup alarm/default alarm settings based on Day of Week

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
