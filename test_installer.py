import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import install_community as installer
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

    @unittest.skipUnless(installer.sys.platform == 'win32', 'Windows consent store')
    def test_permission_states_without_reading_real_registry(self):
        import winreg
        key = installer.CONSENT_ROOT
        app = key + '\\' + installer.CHATGPT_PACKAGE
        for machine, user, value, expected in (
            ('Allow', 'Allow', 'Allow', 'allowed'),
            ('Allow', 'Allow', 'Prompt', 'prompt'),
            ('Allow', 'Allow', 'Deny', 'off'),
            ('Deny', 'Allow', 'Allow', 'off'),
            ('Allow', 'Deny', 'Allow', 'off'),
            ('Allow', 'Allow', None, 'unknown'),
            (None, 'Allow', 'Allow', 'unknown'),
        ):
            with self.subTest(machine=machine, user=user, value=value):
                values = {(winreg.HKEY_LOCAL_MACHINE, key): machine,
                          (winreg.HKEY_CURRENT_USER, key): user,
                          (winreg.HKEY_CURRENT_USER, app): value}
                self.assertEqual(installer.screen_permission_status(lambda hive, path: values.get((hive, path))), expected)

    def test_allowed_does_not_open_settings(self):
        with patch.object(installer, 'screen_permission_status', return_value='allowed'), \
             patch('builtins.input') as ask, patch.object(installer.os, 'startfile', create=True) as launch:
            installer.prompt_screen_permission()
            ask.assert_not_called()
            launch.assert_not_called()

    def test_unknown_can_be_skipped(self):
        with patch.object(installer, 'screen_permission_status', return_value='unknown'), \
             patch('builtins.input', return_value='n'), patch.object(installer.os, 'startfile', create=True) as launch:
            installer.prompt_screen_permission()
            launch.assert_not_called()

    def test_prompt_opens_settings_and_rechecks(self):
        with patch.object(installer, 'screen_permission_status', side_effect=['prompt', 'allowed']) as status, \
             patch('builtins.input', side_effect=['y', '']), patch.object(installer.os, 'startfile', create=True) as launch:
            installer.prompt_screen_permission()
            launch.assert_called_once_with(installer.SCREEN_SETTINGS)
            self.assertEqual(status.call_count, 2)

    def test_off_and_settings_launch_failure_is_nonfatal(self):
        with patch.object(installer, 'screen_permission_status', return_value='off'), \
             patch('builtins.input', return_value='y'), patch.object(installer.os, 'startfile', create=True, side_effect=OSError):
            installer.prompt_screen_permission()
