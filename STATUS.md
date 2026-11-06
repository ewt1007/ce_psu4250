# Project Work by Week

## Week 5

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
  
## Week 7

### Project Timeline

Created project timeline; breaks up project into two distinct segments:

- Software/Hardware -> Handling our logic and calendar synchronization
- Designing and Assembling an enclosure to house our project

### Code

Created a python file to demo some clock logic. Included a test file to test the functions in clock.py

### Reference Image for Final Project

Here's a reference image for the final project design

![Image of Project Demo.](images/project_inspo.jpg)

### Additonal updates

Things I've ordered off amazon this week to use in our project:
- PAM8403 Amplifiers
- SPI TFT LCD Display modules
- 3W 8Ω mini speakers
- 16mm colored push buttons

## Week 8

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

## Weeks 9 & 10

Week 9's primary task was to get the display screen set up and working. This task has proven to be monumental. After spending many, many hours in week 9 trying and failing to get the SPI TFT Display to work, I resorted to created a new Debian Image in week 10 to modify the device tree and add Arduino as a second CPU, as potential fixes.

This attempt, however, was also fruitless. Looking forward into week 11 and beyond, I think it's time to use a different screen which will be much easier to work with. Once we get our project in a working state, if we have time, we can consider circling back to our 3.5" TFT Display.

