import tempfile
import unittest
from pathlib import Path
from install_community import check_destination, source_check


class InstallerTests(unittest.TestCase):
    def test_manifest(self):
        source_check()

    def test_existing_pairing_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / 'state'
            check_destination(state)
            state.mkdir(); check_destination(state)
            (state / 'phone.json').write_text('test-only')
            with self.assertRaises(RuntimeError):
                check_destination(state)
            self.assertEqual((state / 'phone.json').read_text(), 'test-only')
