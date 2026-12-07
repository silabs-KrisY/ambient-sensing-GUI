import unittest

from monitor_core import BulbController, parse_score


class ScoreParserTests(unittest.TestCase):
    def test_parses_board_output(self):
        line = (
            "Movement Source VID=0xFE409A17 Burst=403 "
            "Score=0.636 Event=DETECTED"
        )
        self.assertAlmostEqual(parse_score(line), 0.636)

    def test_accepts_spacing_and_scientific_notation(self):
        self.assertAlmostEqual(parse_score("Score = 1.25e-1"), 0.125)

    def test_ignores_unrelated_lines(self):
        self.assertIsNone(parse_score("Motion sensing started"))


class BulbControllerTests(unittest.TestCase):
    def test_threshold_is_strict(self):
        controller = BulbController(threshold=0.5, off_delay=5.0)
        controller.observe(0.5, 0.0)
        self.assertFalse(controller.is_on)
        controller.observe(0.5001, 1.0)
        self.assertTrue(controller.is_on)

    def test_turns_off_after_continuous_below_threshold_interval(self):
        controller = BulbController(threshold=0.5, off_delay=5.0)
        controller.observe(0.8, 0.0)
        controller.observe(0.2, 1.0)
        controller.tick(5.99)
        self.assertTrue(controller.is_on)
        controller.tick(6.0)
        self.assertFalse(controller.is_on)

    def test_above_threshold_resets_off_timer(self):
        controller = BulbController(threshold=0.5, off_delay=5.0)
        controller.observe(0.8, 0.0)
        controller.observe(0.2, 1.0)
        controller.observe(0.9, 4.0)
        controller.observe(0.1, 5.0)
        controller.tick(9.9)
        self.assertTrue(controller.is_on)
        controller.tick(10.0)
        self.assertFalse(controller.is_on)

    def test_zero_delay_turns_off_immediately(self):
        controller = BulbController(threshold=0.5, off_delay=0.0)
        controller.observe(0.8, 0.0)
        controller.observe(0.2, 1.0)
        self.assertFalse(controller.is_on)


if __name__ == "__main__":
    unittest.main()
