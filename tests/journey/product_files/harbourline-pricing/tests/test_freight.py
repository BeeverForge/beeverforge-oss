import unittest

from pricing.freight import chargeable_weight, freight


class Freight(unittest.TestCase):
    def test_light_bulky_cargo_pays_for_its_volume(self):
        self.assertEqual(chargeable_weight(10, 1), 333)

    def test_the_fuel_surcharge_is_a_line_of_its_own(self):
        self.assertEqual(freight(("PTLIS", "BRSSZ"), 100, 0), {"freight": 42.0, "fuel": 5.04})
