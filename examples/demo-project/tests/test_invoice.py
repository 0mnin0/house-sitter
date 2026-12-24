import unittest

from invoice import tax, total


class InvoiceTest(unittest.TestCase):
    def test_tax_rounds_half_up(self):
        self.assertEqual(tax(1050, 19), 200)  # 199.5
        self.assertEqual(tax(50, 19), 10)     # 9.5
        self.assertEqual(tax(1000, 19), 190)

    def test_tax_is_computed_once_on_the_whole_net_amount(self):
        # 3 lines of 33 cents: tax on 99 cents is 18.81, not 3 times 6.27
        self.assertEqual(total([(1, 33), (1, 33), (1, 33)], 19), 118)


if __name__ == "__main__":
    unittest.main()
