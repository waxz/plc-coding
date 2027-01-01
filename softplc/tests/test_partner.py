"""examples/communication against partner.py's sockets, snap7 and pymodbus: what the same script checks on a PLC."""
import re
import unittest
from pathlib import Path

from softplc import cpp
from softplc.values import Unsupported

try:
    import partner
except ImportError:
    partner = None
try:
    cpp.compiler()
    BACKENDS = ("python", "cpp")
except Unsupported:
    BACKENDS = ("python",)


@unittest.skipUnless(partner, "needs asyncua, python-snap7 and pymodbus")
class Partner(unittest.TestCase):
    def test_every_exchange_in_both_backends(self):  # one after the other: the partners' ports are fixed
        for backend in BACKENDS:
            with self.subTest(backend):
                found = partner.in_softplc(backend)
                self.assertEqual([], [one for one in found if not one[2]])
                self.assertEqual({row["what"] for row in partner.coverage_report.ROWS if row["group"] == "Communication"},
                                 partner.passed_rows(found))

    def test_it_only_reads_a_plc(self):
        text = Path(partner.__file__).read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"write_value|set_value|write_area|write_attribute", text))


if __name__ == "__main__":
    unittest.main()
