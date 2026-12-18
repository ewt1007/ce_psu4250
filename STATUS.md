# Project Work by Week

## Weeks of September 28th & October 5th

### Dev board image and wifi connectivity

- installed podman
- attempted to flash sd card with debian image using BOARD=oz64
  - Didn't work
- installed duos-e_sd.img.lz4 and flashed sd card with that image
- Connected ethernet cable from computer to dev board
- The ethernet cable has a physical link, as in the status:active
  - However, we can't get an IP connection to the board yet. Still a
    work in progress. 

### Hardware acquiring

- Purchased an adapter ethernet connection on my laptop
- Placed orders for:
  - power cable
  - usb to ttl serial cable
  - antenna (wireless connection to dev board).
  
## Week of October 12th

### Project Timeline

Created project timeline; breaks up project into two distinct segments:

- Software/Hardware -> Handling our logic and calendar synchronization
- Designing and Assembling an enclosure to house our project

### Code

Created a python file to demo some clock logic. Included a test file to test the functions in clock.py

### Reference Image for Final Project

Here's a reference image for the final project design

![Image of Project Demo.](media/images/project_inspo.jpg)

### Additonal updates

Things I've ordered off amazon this week to use in our project:
- PAM8403 Amplifiers
- SPI TFT LCD Display modules
- 3W 8Ω mini speakers
- 16mm colored push buttons

## Week of October 19th

### Minimum Viable Features:

1. Clock
  - Keep Track of Time
  - Handle date/time calculations
2. Interface
  - Buttons for Snooze, Dismiss, and Alarm Toggle
  - Speakers for Alarm Sound
  - Display Current Time and Next Alarm
3. Calendar Synchronization
  - Connect to calendar over wifi
  - Download upcoming events
  - Filter through events for wake up event
  - Calculate alarm time

Steps 1 and 2 are essential to have a working alarm clock. Step 3 is what makes this project an interesting one. Steps 1 and 2, if given an additional button(s) for setting the time & alarm, are enough for "a" finished product in itself.

### Additonal Desired feature(s):

The mimimum requirement to have the alarm clock "work" is for a single event to trigger the alarm.

Say we name an event in our calendar called "Alarm". Anytime we had that event in our calendar, our dev board would schedule an alarm at the event time.

We can level this up by using multiple types of events to schedule our alarm. Use a list of keywords, each keyword having different properties. "Gym" schedules an alarm 30 minutes before the event, giving you ample time to get to the gym, and gives you a hype song as your alarm. Maybe "Work" disables snooze button, and the alarm gradually gets louder as it beeps.

This level of customizability wouldn't be possible from just hitting buttons on the clock, we'll need a way to communicate with the board whilst it's encased in it's enclosure.

### File Structure

Implemented file structure to organize workflow.

| Added | Purpose |
| --- | --- |
| src/ | All application source code |
| config/ | User preferences and event rules |
| tests/ | Automated tests for software modules |
| scripts/ | Board setup, launch, and maintenance scripts |
| docs/ | Wiring diagrams, architecture, and setup instructions |
| hardware/ | Pin assignments, component specs, and enclosure files |
| data/ | Local runtime state or cached calendar events |
| requirements.txt | Python package dependencies |
| .gitignore | Files Git should not track |

I've also added files into folders to give an idea of how this will look.

## Weeks of October 26th & November 2nd

Week 9's primary task was to get the display screen set up and working. This task has proven to be monumental. After spending many, many hours in week 9 trying and failing to get the SPI TFT Display to work, I resorted to created a new Debian Image in week 10 to modify the device tree and add Arduino as a second CPU, as potential fixes.

This attempt, however, was also fruitless. Looking forward into week 11 and beyond, I think it's time to use a different screen which will be much easier to work with. Once we get our project in a working state, if we have time, we can consider circling back to our 3.5" TFT Display.

## Week of November 9th

### Display

The ST7796 display is working. I built a custom device tree for the Oz64 that
uses SPI mode 0 at 4 MHz instead of the stock mode 3 at 48 MHz, which had
produced noise. After enabling the framebuffer driver at boot, `/dev/fb0`
reports a 320×480 panel with a 16-bit RGB565 format, and color-band tests
survive a reboot.

Wiring and setup details are recorded in `hardware/pinout.md`,
`hardware/wiring.md`, and `hardware/components.md`.

### Clock

The clock now runs entirely on the board:

- Renders directly into the framebuffer with a small drawing layer; no Pillow
  or other third-party packages are required.
- Draws a 480×320 landscape canvas and rotates it in software to the native
  320×480 panel; the current mounting uses 270° so the image is flipped 180°
  from the original orientation.
- Shows `HH:MM` in large seven-segment digits with the seconds as a small
  superscript beside the minutes at roughly one quarter of the main digit
  height, blacking out the inactive segments.
- Shows the date in uppercase words without a timezone or ordinal suffix
  (`FRIDAY, NOVEMBER 13, 2026`).
- Splits the lower area into a `Today's Events` panel with clearly labelled
  example rows and a `Next Alarm` panel. Event rows read
  `Event: HH:MM - HH:MM` with all times aligned in one column. The progress bar
  and greeting were removed.
- Updates only the regions that changed, so a normal one-second refresh takes
  about 15 ms rather than a full-screen redraw.
- Sets the board timezone to `America/New_York` and uses the NTP-synchronized
  system clock.

The clock is installed as `oz64-clock.service`. It is enabled at boot and
restarts automatically, so it keeps counting without an SSH session.

### Tests

Added unit tests for time formatting, timezone and rotation settings, canvas
dirty regions, seven-segment drawing, rotated framebuffer output, and the app
layout. All tests pass locally and on the Oz64.

### Alarm controls

Added the alarm state machine and three physical controls:

- Red snooze button on header pin 11 (`XGPIOB[11]`, `gpiochip1` line 11).
  Snoozes for 9 minutes by default, then rings again.
- Green toggle button on pin 13 (`XGPIOB[12]`, line 12). Turns the repeating
  alarm on or off, and dismisses it while ringing.
- Yellow cancel button on pin 15 (`XGPIOB[22]`, line 22) was the original
  third control. Week 13 replaces it with the blue manual-schedule button.
- Buttons are active-low with external 10 kΩ pull-ups to +3V3 and 60 ms
  software debounce. The service installer creates a `gpio` group and a udev
  rule because `/dev/gpiochip*` is root-only by default.

### Alarm screens and sound

- A ringing alarm replaces the whole clock with a flashing deep-red screen,
  large white time, alarm label, and button prompts. This is deliberately very
  different from the normal black clock face.
- Snoozing shows a confirmation message and puts `SNOOZED UNTIL HH:MM` in the
  Next Alarm panel.
- Dismissing shows a full-screen greeting, the date, and today's event list for
  10 seconds, then returns to the clock. The event list is still labelled
  example data until Google Calendar sync is implemented.
- The alarm tone is generated as a WAV at runtime and looped through `aplay`;
  the alarm still rings visually if `alsa-utils` or the sound card is missing.
- `--test-alarm` rings immediately for bench testing, and `--screen alarm` /
  `--screen summary` render previews without touching the panel.

### Tests

Added tests for GPIO decoding and debounce, alarm triggering, snooze, dismiss,
toggle, WAV generation, and every app screen transition. 93 tests passed
locally and on the Oz64.

## Week of November 16th

### Manual schedule mode

- The blue button now opens a full-screen list of every event that overlaps the
  next 24 hours. The next event is highlighted.
- While the list is open, red moves the highlight to the next event, green
  toggles an alarm on or off for the highlighted event, and blue exits the mode.
  The mode also exits after 15 seconds without a button press.
- The main clock screen shows only the date, the time, and an
  `Alarms Scheduled` panel. The panel lists the daily alarm and any event
  alarms that are switched on.
- Manual schedule rows use larger text. Alarm state is shown by drawing the
  event in green instead of by a separate `Alarm On`/`Alarm Off` column.
- Added an `Event` model with per-event alarm state and a next-24-hour window
  helper. The example calendar now generates today's and tomorrow's events so
  the window is populated at any time of day.
- Removed the old one-shot `skip_date`/cancel-next-alarm path; per-event alarm
  switches in manual schedule mode replace it.
- Settings accept `buttons.schedule` for the blue button and still read the old
  `buttons.cancel` key so existing board configurations keep working.
- Added tests for event filtering, schedule mode entry and exit, event cycling,
  per-event alarm toggles, the inactivity timeout, and alarm priority.

Here's some images and a video of the Manual Schedule Mode in action.

![Image of Manual Schedule Mode](media/images/manual_schedule1.jpg)
![Image of Manual Schedule Mode](media/images/manual_schedule2.jpg)

[![Clock Demo Video](media/images/11_16_2026.jpg)](media/images/11_16_2026.mp4)


### Event wake-up alarms

- Added `event_alarms` settings as a list of
  `{"name", "minutes_before", "auto_alarm"}` rules. Event type names are
  case-insensitive, buffers are 0–720 minutes, and `auto_alarm` defaults to
  true.
- The rule list is the user's set of valid event types. `CLASS` uses a
  45-minute buffer, `LUNCH` 10 minutes, `STUDY` 15 minutes, `PRACTICE`
  30 minutes, and `DINNER` 10 minutes in the example configuration.
- Only the first matching event of each calendar day is scheduled
  automatically. Later matching events do not create a second automatic alarm.
- Event alarms are calculated as the event start minus its wake-up buffer and
  are now the only alarm source. The earliest active alarm wins.
- Removed the repeating daily alarm from the settings, controller, screens, and
  tests. The green button on the main screen is now a master alarm-mode switch.
- Turning alarm mode off cancels any ringing or snoozed alarm, hides the
  bottom panel, and centers the date and time on the screen. Turning it back
  on restores the same event alarms without changing their selected state.
- The blue button still opens the manual alarm-selection screen, capped at the
  next six events. Red moves the selection, green toggles the selected event,
  and blue exits; the mode also times out after 15 seconds.
- Red snooze does nothing unless an alarm is actually ringing. Green dismisses
  a ringing alarm.
- Event alarms ring with the existing flashing screen, speaker, snooze, and
  dismiss controls. The ringing screen shows the event name and start time.
- The main screen shows only the next alarm in much larger text: the alarm
  time and event name on one line, with the event time below, such as
  `09:25 CLASS` over `SAT 10:10-11:00`. The panel sits lower with the text near
  its bottom edge, and the date and time have more vertical separation.
- Replaced the compact 3x5 text font with a detailed 5x7 bitmap font and
  adjusted text scales so larger displays keep clean letter shapes.
- The manual selection row is marked with a small left-pointing arrow
  immediately after the event name, and the footer hints are drawn in red,
  green, and blue. Selection no longer changes the text colour; only events
  with alarms on are green.
- The ST7796 panel uses BGR channel order. Color constants are pre-packed for
  that order so framebuffer updates stay direct and fast; PPM previews swap
  the channels back to normal RGB.
- The framebuffer copy remains limited to changed rectangles. The panel's
  left-to-right scanout is hardware behaviour and cannot be skipped, but only
  changed regions are sent over SPI.
- Per-event overrides stay in memory and are preserved when alarm mode is
  turned off and back on.
- Added `ScheduledAlarm`, an event filter, and scheduling helpers, plus tests
  for rule matching, first-of-day selection, buffers, alarm-mode switching,
  manual selection, main-screen layout, and event ringing. 142 tests pass
  locally.

## Week of November 23rd

### Default Alarm and performance

- Added a persistent `default_alarm` setting with a time and enabled flag.
  It always appears as the first row of the manual alarm-selection screen,
  followed by up to five event alarms.
- Red on the main screen opens a Default Alarm editor showing only `HH:MM`.
  The selected digit stays visible except for a brief blank each second; blue
  cycles its value and green advances to the next digit, wrapping from minutes
  back to hours. The editor only allows valid times and exits on red or after
  15 seconds of inactivity. It shows a title, auto-exit countdown, and
  red/blue/green button hints like the manual selection screen.
- Changing a digit enables the Default Alarm and saves the updated settings.
  Green on its selection row toggles it on or off.
- Green dismisses a ringing alarm; red still snoozes while it sounds.
- Removed the per-pixel BGR swap from framebuffer copies. Colors are packed
  for the panel once, so updates are direct rectangle copies again. Board
  measurements: full frame about 38 ms, a 100x100 dirty region about 4 ms.
- The manual selection page now uses a small inline arrow after the alarm name
  instead of highlighting the selected row.
- Added tests for Default Alarm scheduling, persistence, digit editing,
  valid-time constraints, timeout behavior, and selection-row ordering.

### Alarm sounds and stereo speakers

- Added six generated stereo alarm profiles: `beep`, `chime`, `pulse`, `rise`,
  `bell`, and `siren`.
- Both 40 mm 3 W 8 Ω speakers play together through the PAM8403 left and right
  channels.
- The Default Alarm and each event-type rule now carry a `sound` setting, so
  different event types can ring with different tones.
- The player caches the selected profile and falls back to `beep` for unknown
  names.
- Added tests for stereo WAV generation, distinct profiles, per-alarm sound
  selection, keyboard-free editor hints, and settings validation. 166 tests
  pass locally.

### Google Calendar synchronization

- Added read-only Google Calendar sync through the calendar's secret iCal
  address, avoiding OAuth and third-party packages on the board.
- Added multiple calendar sources. Each calendar's name is used as the
  event type for alarm rules while preserving the event's real title from the
  calendar. Duplicate events across calendars are listed once, with the first
  configured calendar winning.
- Calendar refreshes run in a background thread every 15 minutes by default.
  The last successful result is cached in `data/calendar_events.json` for
  offline operation.
- Added `calendar_url` and `calendar_refresh_minutes` settings plus
  `--sync-calendar` and `--no-calendar` command-line options.
- Implemented an iCalendar parser for timed events, UTC/TZID timestamps,
  daily/weekly/monthly/yearly recurrences, `COUNT`, `UNTIL`, `INTERVAL`,
  `BYDAY`, `BYMONTHDAY`, `BYMONTH`, `RDATE`, `EXDATE`, and moved
  `RECURRENCE-ID` instances. All-day events are ignored.
- Calendar updates replace example events while preserving manual per-event
  alarm overrides. Sync failures keep the cached calendar and log without
  exposing the secret URL.
- The secret feed URL is stored in `/etc/oz64-clock.env` with mode `600`,
  loaded through a systemd drop-in rather than the tracked project config.
- Added parser, recurrence, cache, multi-calendar merge, duplicate handling,
  background-sync, settings, and app-update tests. 188 tests pass locally.

### Calendar-owned alarm settings

- Moved `minutes_before`, `auto_alarm`, and `sound` directly onto each entry in
  `calendars`, so every synchronized calendar is paired with its own event
  alarm rule. The calendar name remains the event type used for matching.
- Removed the separate `event_alarms` list, `calendar_url` shortcut, example
  calendar, and `--no-calendar` option. Events are only created from configured
  calendars, and an event that has no matching calendar is ignored.
- Calendar updates now require each cached event to carry its calendar type.
  Duplicate events across calendars still keep the first configured calendar's
  type.
- Added validation that calendar names are unique regardless of case.
- Updated the settings, filter, scheduler, app, calendar-sync, and documentation
  tests for the calendar-owned schema. 182 tests pass locally.

### Event-name truncation and alarm controls

- Added the `&` glyph to the built-in 5x7 font for calendar titles such as
  `Secured Web & Data System Development`.
- Event names that do not fit now end with a period at the last whole
  character, such as `ROBOTICS FOR EVE.` Instead of animating, the alarm time
  and schedule-row time stay fixed on the left.
- The same truncation is used on the main clock, schedule, ringing, and
  summary screens.
- Blue now dismisses a ringing alarm like green; red still snoozes.
- Added button-press and dismissal logging for diagnostics, and verified all
  three panel buttons on the board.
- Added truncation, font, and long-name screen tests. 190 tests pass locally
  and on the Oz64.

## Week of November 30th

Began work on 3D print. Designed body and currently in the process of printing.

### Backlight dimming

- Moved the TFT `BL` wire from +3V3 to header pin 12 (XGPIOB[19], PWM[2]).
- Added `src/backlight.py`, a standard-library PWM sysfs driver that exports
  and configures `pwmchip0` channel 2 at 1 kHz.
- Added day/night brightness settings. The clock uses full brightness during
  the day, `night_brightness` overnight, and full brightness while an alarm
  rings. A button press restores full brightness for `wake_seconds`.
- Added `scripts/backlight_setup.sh` and `oz64-backlight.service` to select the
  VIVO_D2 pinmux, load the PWM module, export the channel, and grant the clock
  user write access at boot.
- Added a `--no-backlight` option and a standalone
  `python3 -m src.backlight --brightness 50` hardware test.
- Added backlight schedule, sysfs driver, settings, and app-integration tests.
  209 tests pass locally.

### Tasks for the next two weeks:

- Assemble 3D print
- Settings page for user to manually modify their settings
- Potentially a website to do:
  - Add new calendars
  - Settings via GUI
  - Infopage
- mp4 files to have users select audio in settings
- ensure calendar syncs on boot
- Create Project Presentation

## Week of December 4th

### Boot sync and morning-only automatic alarms

- Calendar sync now starts immediately when the service boots. The service
  waits for `network-online.target`, and the first sync retries with a short
  backoff (10 s, 20 s, 40 s, then 60 s) until it succeeds, so a slow network at
  boot does not leave the clock on stale cache for 15 minutes.
- Automatic event alarms are now limited to events that start before noon. A
  first event at 2 PM no longer schedules a wake-up. Afternoon and evening
  events can still ring when enabled manually from the schedule screen.
- Added tests for morning eligibility, noon boundary, manual afternoon
  overrides, and the startup retry sequence.
- Fixed a possible screen lockout: every transient mode now gets a fallback
  timeout, and the blue button opens manual schedule from summary and
  confirmation screens instead of being ignored.
- Added regression tests for re-opening schedule after its timeout and for
  blue-button recovery from summary/message screens. 218 tests pass locally.
- Enabled the SoC pad pull-ups on all three button lines in
  `scripts/backlight_setup.sh`. A floating blue line was reading as pressed;
  the pull-up keeps it high when the switch is open. The blue switch itself
  still needs its ground connection checked: pressing it does not pull
  XGPIOB[22] low on the current harness.
- Added live button reloading. `sudo systemctl reload oz64-clock` (or
  `scripts/refresh_buttons.sh`) sends `SIGHUP`, closes and reopens the GPIO
  reader, and resets the debounce state without restarting the process or
  clearing in-memory alarm overrides.
- Button log lines now name the physical colour and function, for example
  `Button pressed: [BLUE] SCHEDULE (manual selection)`.
- 221 tests pass locally.

### 3D Print Completion

- Found poorly connected wire and properly attached it
- Printed and attached leg extensions so power cord doesn't stop clock from sitting nicely

### In Lab planning

- How do we make the intial connection to the board when there is no wifi set-up?
  - Bluetooth?
  - set up the board to be a wifi hotspot?
  - Needs to be default connection. Once wifi is added, lowest priority.
- Need to make a database for users
  - users can register and add known devices to their account
  - add wifi networks over web
  - add new calendars over web
- Add wifi symbol to show connected/disconnected
- Show something on screen while booting
- Change color scheme
- Fonts?

## Week of December 12th

### Google Calendar management from the website

- Added a small LAN calendar API to the clock service. It listens on port 8080
  by default and is controlled by the new `web` settings block; `--no-web`
  disables it.
- The setup website now has a Google Calendars page. It lists the calendars on
  the clock, adds a calendar with a name, secret iCal URL, minutes-before
  buffer, automatic-alarm switch, and sound, removes calendars added on the web,
  and can request an immediate sync.
- Calendars added on the web are stored in `config/calendars.local.json` with
  mode 600. The file is excluded from Git and from `scripts/deploy.sh`, and the
  secret iCal URLs are never written to `settings.json` or returned by the API.
- Adding a calendar updates the alarm rules, sync sources, and display without
  restarting the service.
- Added `src/webapi.py`, `server/routes/calendars.js`, `public/calendars.html`,
  and automated API/storage tests. 237 tests pass locally.

### Unified calendar storage

- Moved all calendars into the gitignored `config/calendars.local.json`
  (mode 600), including calendars previously listed in `settings.json`.
- Calendar metadata now stores only `url_env` names. Secret iCal URLs live only
  in `/etc/oz64-clock.env` on the clock, which is excluded from Git and from
  local deployment copies.
- Adding or removing a calendar through the web API updates both
  `calendars.local.json` and the clock env file without storing URLs in
  `calendars.local.json` or `settings.json`.

### Board connection network selection

- The board connection page now has a **Connect over** selector. It defaults
  to the board hotspot and lists any networks saved in the clock's Wi-Fi
  priority page (read from the clock's `/api/wifi` endpoint).
- If the board has no saved networks or is not reachable from the website yet,
  the hotspot remains the only option.
- The website session stores only the selected network name; passwords and
  full saved-network records stay on the board.

### Reliable imported MP3 playback and test duration rules

- Resampled playback to 16 kHz in `mpg123` so imported 44.1 kHz MP3 files play
  on the SG2000 DAC instead of failing with mpg123 status 133.
- Test playback now measures the MP3 duration with `ffprobe` (with a frame
  parser fallback): sounds shorter than 5 seconds loop until at least 5
  seconds total, while longer sounds play once in full.
- The test API returns the actual playback duration and the button stays in
  its playing state for that duration.

### Saved locations, one-line geocoding, computer fonts, faster sound test

- General settings now has a saved Locations list with Add/Remove/Use controls
  and one-line location search/autocomplete (Open-Meteo with Nominatim fallback).
  Timezone is filled from the selected location and sunrise/sunset times sync
  automatically.
- Font options now use real system TTF fonts via Pillow/DejaVu (installed as
  `python3-pil` and `fonts-dejavu-core`), replacing the synthetic bitmap styles.
- Test alarm playback starts immediately: MP3 duration is measured with the
  fast frame parser instead of the ~5 second `ffprobe` call on the board.

### Settings hub, dedicated setting pages, sunrise/sunset, calendar editing

- Restructured Settings into a hub with dedicated pages: General, Display,
  Alarms, Calendars, Wi-Fi, Clock address, and Board connection.
- General settings now include latitude/longitude (with browser geolocation).
  Display night start/end can sync automatically to locally calculated
  sunrise/sunset times for that location and timezone.
- Calendars page now shows only the clock's calendars, with a + button beside
  Refresh/Sync opening a separate add form and an Edit button per calendar
  (name, minutes-before, automatic alarm, sound; URL stays hidden/unchanged).
- Wi-Fi page follows the same pattern: list/reorder only, with + opening a
  separate add-network form.
- Added `PUT /api/calendars/<name>` for metadata-only calendar edits and
  extended `GET/POST /api/settings` with location/night-auto fields.

### General settings page and live clock settings

- Added a single **Settings** page (`/settings`) with collapsible sections:
  General (timezone, snooze, audio volume), Display (day/night brightness,
  night dimming toggle, night schedule, wake boost, font type), and Alarms
  (default alarm time/enabled/sound plus the full MP3 library).
- Added clock API `GET/POST /api/settings` and website proxy. Changes validate
  and save to `config/settings.json`, then apply live to the running clock:
  timezone, snooze, volume via the ALSA DAC mixer, font, default alarm, and
  backlight schedule/brightness.
- Added `audio_volume` and `font` fields to settings and four bitmap font
  styles (`classic`, `compact`, `wide`, `bold`).
- Existing `/alarms` and `/audio` links now redirect to `/settings#alarms`;
  Dashboard and top navigation point to Settings.

### Alarms page and sound test playback

- Renamed the audio page and navigation to **Alarms** (`/alarms`); `/audio`
  redirects to `/alarms`.
- Added a **Test** button next to every built-in and imported alarm sound that
  asks the clock to play that MP3 through its speaker for 5 seconds, using a
  dedicated `SoundPreview` timer that replaces any previous preview.
- Added clock API `POST /api/sounds/<name>/test` and website proxy route.

### Dashboard, audio page, and MP3 alarm sounds

- The website now opens a dashboard after connecting to the board, with direct
  links and shared top navigation to Clock address, Google Calendars, Alarm
  sounds, Wi-Fi priority, and Board connection.
- Added an Alarm sounds page (`/audio`) that lists built-in and imported
  sounds, validates and imports MP3 files (max 10 MB), and removes unused
  imported sounds.
- All alarm sounds are now stored as MP3 files: six built-ins under
  `media/sounds/` and imported sounds under gitignored `media/sounds/custom/`.
  The clock plays them with `mpg123`; WAV generation at runtime was removed.
- Added `/api/sounds` to the clock LAN API and website proxy, and the calendars
  page now populates its alarm-sound dropdown from the clock's MP3 library.

### Setup Wi-Fi hotspot

- The AIC8800 radio supports concurrent managed + AP mode, so the board now
  stays connected to the home Wi-Fi on `wlan0` and broadcasts
  `CE-PSU4250-Board` on `wlan0ap`.
- Added `scripts/hotspot_setup.sh` and `oz64-hotspot.service`. The service
  creates the AP interface, starts hostapd, runs DHCP/DNS with dnsmasq, and
  enables NAT through `wlan0`.
- Hotspot settings live in `/etc/oz64-hotspot.conf` (mode 600): SSID, password,
  channel, address, DHCP range, and uplink. Default address is
  `192.168.42.1`; default password is `oz64clock`.
- The hotspot starts at boot independently of the clock, so it can be used for
  first-time setup even if the board has no known Wi-Fi network yet.

### Idle speaker muting

- The speakers were hissing whenever the alarm was not playing. The SG2000 DAC
  now gets muted and powered down while idle, and the alarm player powers it
  back up only for the duration of the tone.
- Added the `AlsaMixer` helper around the `DAC Playback MUTE` and
  `DAC Playback Power Up/Down` controls. It is a no-op when `amixer` or the
  card is unavailable, so the clock still works on a dev machine.
- Added tests for the mute/power ordering, missing-`amixer` behavior, and
  returning the mixer to idle when the alarm stops.

### Wi-Fi page: add networks

- Renamed the Wi-Fi priority page to **Wi-Fi** throughout the website and
  removed backend priority numbers from the UI.
- Added an **Add a Wi-Fi network** form (SSID and password) on `/wifi`; the
  password is sent directly to the board and is not stored by the website.
- Extended `scripts/wifi_manager.py` (`oz64-wifi`) with an `add` action using
  `wpa_cli add_network`/`set_network`/`save_config`; newly added networks are
  appended at the bottom of the saved list.
- Added `POST /api/wifi/add` to the clock API and website proxy, plus helper,
  API, and UI tests.

### Wi-Fi priority page

- Added a fifth setup page that lists the Wi-Fi networks saved on the clock and
  lets the user move them up or down with arrows. Applying the order writes new
  wpa_supplicant priorities and saves the config.
- Added `scripts/wifi_manager.py`, installed as `/usr/local/sbin/oz64-wifi` with
  a narrow sudoers rule. The helper can only list saved networks and reorder
  existing ones; it never exposes PSKs or adds/removes networks.
- The helper backs up the config to `/etc/wpa_supplicant.conf.oz64-backup`
  before saving and returns only SSID, id, priority, and flags.
- Added the clock API endpoints `GET /api/wifi` and `POST /api/wifi/order`, the
  website proxy routes, the Wi-Fi priority page, and tests.


## Final Project

![Final clock](media/images/final_clock.jpg)

![Final schedule mode](media/images/final_schedule_mode.jpg)
