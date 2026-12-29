import unittest
from datetime import datetime

from ferrydesk.bookings import Sailing, SailingFull, TooLate


def sailing() -> Sailing:
    return Sailing(departure=datetime(2031, 6, 14, 10, 40), seats=86, free_cancellation_hours=48)


class Bookings(unittest.TestCase):
    def test_the_last_seat_can_be_booked(self) -> None:
        s = sailing()
        s.book("A1", 86)
        self.assertEqual(s.free_seats(), 0)
        with self.assertRaises(SailingFull):
            s.book("A2", 1)

    def test_cancelling_in_time(self) -> None:
        s = sailing()
        s.book("A1", 4)
        self.assertEqual(s.cancel("A1", datetime(2031, 6, 12, 10, 40)), 4)

    def test_cancelling_too_late(self) -> None:
        s = sailing()
        s.book("A1", 4)
        with self.assertRaises(TooLate):
            s.cancel("A1", datetime(2031, 6, 13, 10, 40))


if __name__ == "__main__":
    unittest.main()
