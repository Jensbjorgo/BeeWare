import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moderation import NameFilter  # noqa: E402


class NameFilterTests(unittest.TestCase):
    filter = NameFilter(["Jernbanetorget", "Per Kroghs vei", "Ola Narr", "Solli plass"])

    def assert_flags(self, text, expected):
        self.assertEqual(self.filter.problems(text), expected, text)

    def test_people_are_flagged(self):
        self.assert_flags("Ola truet folk på Karl Johan", ["navn: Ola"])
        self.assert_flags("Jens og Kari selger", ["navn: Jens, Kari"])
        self.assert_flags("Truende mann, han heter Per", ["navn: Per"])
        self.assert_flags("Trusler fra Mohammed på bussen", ["navn: Mohammed"])
        self.assert_flags("Det var Hansen igjen", ["navn: Hansen"])
        self.assert_flags("Olas venner bråker", ["navn: Olas"])
        self.assert_flags("OLA TRUET MEG", ["navn: OLA"])
        self.assert_flags("det var maria", ["navn: maria"])

    def test_places_named_after_people_are_not(self):
        for text in (
            "Truende oppførsel ved Karl Johan", "Slåssing på Karl Johans gate", "Karl Johan-gata",
            "Ved Kirsten Flagstads plass", "Olav Vs gate", "slåss ved Kong Olav", "St. Olavs hospital inngang",
            "Per Kroghs vei 3", "Truende ved Ola Narr", "Liv og røre ved Solli plass", "Henrik Ibsens gate",
        ):
            self.assert_flags(text, [])

    def test_names_that_are_also_words_need_a_capital_inside_a_sentence(self):
        for text in ("Hans venn slo en mann", "Per i dag er det rolig", "fem per gruppe", "liv og røre",
                     "Bussen stoppet, mange folk", "Mann i 30-årene selger ved inngangen"):
            self.assert_flags(text, [])

    def test_contact_details_and_plates_are_flagged(self):
        self.assert_flags("Ring 98765432", ["telefonnummer"])
        self.assert_flags("ring +47 987 65 432", ["telefonnummer"])
        self.assert_flags("bil AB 12345 kjører rart", ["bilnummer"])
        self.assert_flags("se snap @noen_der", ["brukernavn fra sosiale medier"])
        self.assert_flags("skriv til noen@example.com", ["e-postadresse"])
        self.assert_flags("skjedde kl 2300 den 22.12.2026, linje 31", [])


if __name__ == "__main__":
    unittest.main()
