"""Actions that change a PLC refuse to run in an AI agent's shell. Runs anywhere, without a PLC."""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from human_only import HumanOnly, require_person
from webmon.s7 import S7Link


class HumanOnlyTests(unittest.TestCase):
    def test_refused_when_an_agent_started_the_process(self):
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), self.assertRaises(HumanOnly):
            require_person("download")

    def test_allowed_for_a_person(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("CLAUDECODE", None)
            require_person("download")

    def test_a_real_s7_write_never_reaches_the_plc_from_an_agent(self):
        link = S7Link.__new__(S7Link)  # no connection: the guard must come first
        link.client = mock.Mock()
        variable = SimpleNamespace(area="M", db=0, byte=0, bit=0, type="Bool")
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}), self.assertRaises(HumanOnly):
            link.write(variable, b"\x01")
        link.client.write_area.assert_not_called()


if __name__ == "__main__":
    unittest.main()
