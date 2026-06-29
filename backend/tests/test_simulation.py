import unittest

from backend.simulation import simulate_vehicle_plan


class SimulationTests(unittest.TestCase):
    def test_simulator_returns_three_comparable_options(self):
        result = simulate_vehicle_plan(15000, 2500, 48, option_profile="balanced")

        self.assertIn("options", result)
        self.assertGreaterEqual(len(result["options"]), 1)
        self.assertLessEqual(len(result["options"]), 3)
        self.assertTrue(result["options"][0]["recommended"])

        for option in result["options"]:
            self.assertIn("marque", option)
            self.assertIn("modele", option)
            self.assertIn("mensualite", option)
            self.assertIn("cout_total", option)
            self.assertIn("interets_total", option)
            self.assertIn("abordable", option)


if __name__ == "__main__":
    unittest.main()
