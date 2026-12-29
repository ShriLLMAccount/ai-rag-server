import unittest

from ferrydesk.fares import load_fares, ticket, total

FARES = load_fares()


class Fares(unittest.TestCase):
    def test_a_child_pays_less_and_a_baby_nothing(self) -> None:
        self.assertEqual([ticket(age, FARES) for age in (3, 4, 15, 16)], [0.0, 6.0, 6.0, 12.5])

    def test_a_family_with_bicycles(self) -> None:
        self.assertEqual(total([41, 39, 12], 2, FARES), 37.0)

    def test_a_group_of_ten_gets_the_discount(self) -> None:
        self.assertEqual(total([30] * 10, 0, FARES), 106.25)


if __name__ == "__main__":
    unittest.main()
