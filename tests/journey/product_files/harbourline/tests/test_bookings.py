import unittest
from datetime import datetime, timedelta

from harbourline.bookings import BookingRefused, Quote, book
from harbourline.capacity import Sailing, SailingFull

NOON = datetime(2026, 4, 6, 12)


def quote(**said):
    return Quote(**{"id": "q1", "shipper": "ines", "issued_at": NOON, "accepted": True,
                    "kilograms": 100.0, **said})


class Bookings(unittest.TestCase):
    def test_an_accepted_quote_is_booked_and_takes_room(self):
        sailing = Sailing("s", capacity_kg=150)
        self.assertEqual(book(quote(), sailing, NOON).sailing, "s")
        self.assertEqual(sailing.left_kg, 50)

    def test_a_quote_not_accepted_is_refused(self):
        with self.assertRaises(BookingRefused):
            book(quote(accepted=False), Sailing("s", 150), NOON)

    def test_an_expired_quote_is_refused(self):
        with self.assertRaises(BookingRefused):
            book(quote(), Sailing("s", 150), NOON + timedelta(hours=49))

    def test_a_full_sailing_is_refused(self):
        with self.assertRaises(SailingFull):
            book(quote(), Sailing("s", 50), NOON)
