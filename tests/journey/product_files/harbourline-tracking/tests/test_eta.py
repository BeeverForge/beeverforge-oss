import unittest
from datetime import datetime, timedelta

from tracking.eta import delay_event

TOLD = datetime(2026, 5, 2, 8)


class Eta(unittest.TestCase):
    def test_more_than_six_hours_later_is_told(self):
        said = delay_event("s", TOLD, TOLD + timedelta(hours=7))
        self.assertEqual(said["event"], "sailing.delayed")

    def test_six_hours_later_is_not(self):
        self.assertIsNone(delay_event("s", TOLD, TOLD + timedelta(hours=6)))
