import unittest

from src.buttons import (
    Button,
    ButtonError,
    DebouncedButtonReader,
    GpioChipLineReader,
    _chip_path,
    debounce_samples,
)


class FakeLineReader:
    def __init__(self, states):
        self.states = [dict(state) for state in states]
        self.index = 0
        self.closed = False

    def read(self):
        state = self.states[min(self.index, len(self.states) - 1)]
        self.index += 1
        return dict(state)

    def close(self):
        self.closed = True


def state(**pressed):
    values = {button: False for button in Button}
    for name, down in pressed.items():
        values[Button(name)] = down
    return values


class DebouncedButtonReaderTests(unittest.TestCase):
    def test_press_is_emitted_after_debounce(self):
        reader = FakeLineReader(
            [
                state(),
                state(snooze=True),
                state(snooze=True),
                state(snooze=True),
            ]
        )
        buttons = DebouncedButtonReader(reader, samples=3)
        self.assertEqual(buttons.poll(), [])  # first poll establishes baseline
        self.assertEqual(buttons.poll(), [])
        self.assertEqual(buttons.poll(), [])
        self.assertEqual(buttons.poll(), [Button.SNOOZE])

    def test_release_must_also_debounce(self):
        reader = FakeLineReader(
            [
                state(),
                state(toggle=True),
                state(toggle=True),
                state(toggle=True),
                state(toggle=True),
                state(),
                state(),
                state(),
                state(toggle=True),
                state(toggle=True),
                state(toggle=True),
            ]
        )
        buttons = DebouncedButtonReader(reader, samples=3)
        self.assertEqual(buttons.poll(), [])
        self.assertEqual(buttons.poll(), [])
        self.assertEqual(buttons.poll(), [])
        self.assertEqual(buttons.poll(), [Button.TOGGLE])
        self.assertEqual(buttons.poll(), [])  # still held: no repeat
        self.assertEqual(buttons.poll(), [])  # release candidate 1
        self.assertEqual(buttons.poll(), [])  # release candidate 2
        self.assertEqual(buttons.poll(), [])  # release accepted, no event
        self.assertEqual(buttons.poll(), [])  # press candidate 1
        self.assertEqual(buttons.poll(), [])  # press candidate 2
        self.assertEqual(buttons.poll(), [Button.TOGGLE])

    def test_button_held_at_startup_does_not_fire(self):
        reader = FakeLineReader([state(schedule=True)] * 5)
        buttons = DebouncedButtonReader(reader, samples=3)
        for _ in range(5):
            self.assertEqual(buttons.poll(), [])

    def test_multiple_buttons_can_fire_together(self):
        reader = FakeLineReader(
            [
                state(),
                state(snooze=True, schedule=True),
                state(snooze=True, schedule=True),
                state(snooze=True, schedule=True),
            ]
        )
        buttons = DebouncedButtonReader(reader, samples=3)
        buttons.poll()
        buttons.poll()
        buttons.poll()
        self.assertEqual(
            set(buttons.poll()), {Button.SNOOZE, Button.SCHEDULE}
        )

    def test_read_error_is_not_fatal(self):
        class BrokenReader:
            def read(self):
                raise ButtonError("no device")

            def close(self):
                pass

        buttons = DebouncedButtonReader(BrokenReader(), samples=2)
        self.assertEqual(buttons.poll(), [])
        self.assertEqual(buttons.poll(), [])

    def test_close_is_forwarded(self):
        reader = FakeLineReader([state()])
        buttons = DebouncedButtonReader(reader, samples=1)
        buttons.close()
        self.assertTrue(reader.closed)

    def test_debounce_samples_rounds_up(self):
        self.assertEqual(debounce_samples(60, 20), 3)
        self.assertEqual(debounce_samples(61, 20), 4)
        self.assertEqual(debounce_samples(0, 20), 1)
        self.assertEqual(debounce_samples(10, 0), 1)


class GpioChipTests(unittest.TestCase):
    def test_missing_chip_raises_a_clear_error(self):
        with self.assertRaises(ButtonError):
            GpioChipLineReader(
                "/dev/gpiochip-does-not-exist",
                {Button.SNOOZE: 11},
            )

    def test_chip_path_normalisation(self):
        self.assertEqual(_chip_path("gpiochip1"), "/dev/gpiochip1")
        self.assertEqual(_chip_path("1"), "/dev/gpiochip1")
        self.assertEqual(_chip_path("/dev/gpiochip1"), "/dev/gpiochip1")

    def test_button_values(self):
        self.assertEqual(Button.SNOOZE.value, "snooze")
        self.assertEqual(Button.TOGGLE.value, "toggle")
        self.assertEqual(Button.SCHEDULE.value, "schedule")

    def test_duplicate_lines_are_rejected(self):
        with self.assertRaises(ButtonError):
            GpioChipLineReader(
                "/dev/gpiochip1",
                {Button.SNOOZE: 11, Button.TOGGLE: 11},
            )


if __name__ == "__main__":
    unittest.main()
