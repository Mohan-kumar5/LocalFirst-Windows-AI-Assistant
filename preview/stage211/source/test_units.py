"""Exact conversion reference tests; no model or file/network effects."""
from fractions import Fraction
from decimal import Decimal
import unittest
from localfirst_units import natural_conversion,convert_units
from localfirst_policy import PolicyError

class UnitTests(unittest.TestCase):
    def test_examples_case_and_word_aliases(self):
        examples={
          "2.5 kW to W":"2.5 kW = 2500 W",
          "1 MW to mW":"1 MW = 1000000000 mW",
          "2200 µF to mF":"2200 µF = 2.2 mF",
          "2 μF to nF":"2 μF = 2000 nF",
          "2 uH to nH":"2 uH = 2000 nH",
          "50 kHz to Hz":"50 kHz = 50000 Hz",
          "15 kΩ to ohms":"15 kΩ = 15000 Ω",
          "-2.5 milliamps to A":"-2.5 mA = -0.0025 A",
          "1.2e3 W to kilowatts":"1200 W = 1.2 kW",
          "15 kVA to VA":"15 kVA = 15000 VA",
          "5 kvar to var":"5 kvar = 5000 var",
          "0.0 kW to W":"0 kW = 0 W",
          "1 kWh to Wh":"1 kWh = 1000 Wh",
          "1 mJ to J":"1 mJ = 0.001 J",
          "1 microseconds to ns":"1 µs = 1000 ns",
        }
        for query,expected in examples.items():
            with self.subTest(query=query):self.assertEqual(convert_units(query),expected)
    def test_independent_fraction_reference(self):
        # Reference factors explicitly given here (not imported from production).
        factors={"p":Fraction(1,10**12),"n":Fraction(1,10**9),"u":Fraction(1,10**6),
                 "m":Fraction(1,1000),"":Fraction(1),"k":Fraction(1000),
                 "M":Fraction(10**6),"G":Fraction(10**9)}
        comparisons=0
        for base in ("W","A","V","Ω","F","H","Hz","s","VA","var","J","Wh"):
            for prefix,factor in factors.items():
                for target,other in factors.items():
                    value=Fraction(125,100)
                    result=convert_units(f"1.25 {prefix}{base} to {target}{base}")
                    actual=Fraction(result.split(" = ")[1].split(" ")[0])
                    self.assertEqual(actual,value*factor/other)
                    comparisons+=1
        self.assertEqual(comparisons,768)
    def test_refuse_unsupported_dimensions_case_and_bounds(self):
        for query in ("2 kW to kVA","2 kVA to kvar","2 A to V","1 Wh to J","1 MW to mw",
                      "3 KW to W","1 foo to W","1 W to foo","NaN W to W","Infinity W to W",
                      "1e25 W to W","1.000000000000000000000001e24 W to W","9.999999999999999999999999e-25 W to W","1e-25 W to W","1e24 GW to W","1e-24 pW to W",
                      "10 W to W then run","1;2 W to W","1/2 W to W","1 W to W\n",
                      "1 W to W?","1 W\tto W","1,000 W to kW"):
            with self.subTest(query=query),self.assertRaises(PolicyError):convert_units(query)
    def test_exact_natural_full_utterance(self):
        for query in ("Convert 2.5 kW to W","what is 2.5 kW in watts?","2.5 kW to W",
                      "Please convert 2.5kW into W"):
            self.assertIsNotNone(natural_conversion(query))
        for query in ("don't convert 2 W to kW","convert 2 W to kW and explain",
                      "convert 2 W to kW\n","convert 2 W to kW??","'convert 2 W to kW'",
                      "convert 2 W to kW; open calculator","what is power?","convert 2 foo to bar",
                      "2 W to kW later","2 W to kW\t","convert 2 W to kW\nopen notepad"):
            self.assertIsNone(natural_conversion(query))
    def test_exact_large_significant_digits(self):
        result=convert_units("123456789012.123456789012345678901234 W to mW")
        self.assertEqual(result,"123456789012.123456789012345678901234 W = 123456789012123.456789012345678901234 mW")
    def test_decimal_range_edges(self):
        self.assertEqual(convert_units("1e24 W to W"),"1000000000000000000000000 W = 1000000000000000000000000 W")
        self.assertEqual(convert_units("1e-24 W to W"),"0.000000000000000000000001 W = 0.000000000000000000000001 W")
        self.assertEqual(convert_units("-0 W to mW"),"0 W = 0 mW")
