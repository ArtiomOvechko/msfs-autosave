import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scheduler import Scheduler
from installer import community_path, detect_content, identify_location, owned, OWNER


class TimingTests(unittest.TestCase):
    def test_limits(self):
        for minutes in (1, 60):
            timer = Scheduler()
            self.assertFalse(timer.tick(minutes * 60 - 1, True, True, False, minutes))
            self.assertTrue(timer.tick(1, True, True, False, minutes))
            self.assertFalse(timer.tick(1, True, True, False, minutes))

    def test_inactive_time_does_not_count(self):
        timer = Scheduler()
        for enabled, running, paused in [(False, True, False), (True, False, False), (True, True, True)]:
            self.assertFalse(timer.tick(1000, enabled, running, paused, 1))
        self.assertEqual(timer.elapsed, 0)
        self.assertFalse(timer.tick(59, True, True, False, 1))
        self.assertTrue(timer.tick(1, True, True, False, 1))

    def test_reset_on_setting_change(self):
        timer = Scheduler()
        timer.tick(59, True, True, False, 1)
        timer.reset()
        self.assertFalse(timer.tick(1, True, True, False, 1))


class InstallerTests(unittest.TestCase):
    def test_accept_content_community_and_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            content = base / 'Packages'
            community = content / 'Community'
            community.mkdir(parents=True)
            for candidate in [base, content, community]:
                self.assertEqual(community_path(str(candidate)), community)
            self.assertEqual(community_path(f'"{content}"'), community)

    def test_reject_unrelated_and_empty_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            for value in ['', temporary, 'relative']:
                with self.assertRaises(ValueError):
                    community_path(value)

    def test_detect_steam_and_store_custom_content(self):
        for store in [False, True]:
            with tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary)
                content = base / 'custom-content'
                (content / 'Community').mkdir(parents=True)
                cfg = (base / 'local' / 'Packages' / 'Microsoft.FlightSimulator_8wekyb3d8bbwe' / 'LocalCache' if store
                       else base / 'roaming' / 'Microsoft Flight Simulator') / 'UserCfg.opt'
                cfg.parent.mkdir(parents=True)
                cfg.write_text(f'InstalledPackagesPath "{content}"\n', encoding='utf-8')
                with patch.dict(os.environ, APPDATA=str(base / 'roaming'), LOCALAPPDATA=str(base / 'local')):
                    self.assertEqual(detect_content(), ('2020', content))
                    self.assertEqual(identify_location(str(content / 'Community')), ('2020', content / 'Community'))

    def test_2024_priority_and_2020_fallback(self):
        for store in [False, True]:
            with self.subTest(store=store), tempfile.TemporaryDirectory() as temporary:
                base = Path(temporary)
                roaming = base / 'roaming'
                local = base / 'local'
                content_2020 = base / 'custom-2020'
                content_2024 = base / 'custom-2024'
                (content_2020 / 'Community').mkdir(parents=True)
                content_2024.mkdir()
                config_2024 = (local / 'Packages' / 'Microsoft.Limitless_8wekyb3d8bbwe' / 'LocalCache'
                               if store else roaming / 'Microsoft Flight Simulator 2024')
                for config, content in (
                    (roaming / 'Microsoft Flight Simulator', content_2020),
                    (config_2024, content_2024),
                ):
                    config.mkdir(parents=True)
                    (config / 'UserCfg.opt').write_text(f'InstalledPackagesPath "{content}"\n', encoding='utf-16')
                with patch.dict(os.environ, APPDATA=str(roaming), LOCALAPPDATA=str(local)):
                    self.assertEqual(detect_content(), ('2020', content_2020))
                    (content_2024 / 'Community').mkdir()
                    self.assertEqual(detect_content(), ('2024', content_2024))
                    self.assertEqual(identify_location(str(content_2024)), ('2024', content_2024 / 'Community'))
                    self.assertEqual(identify_location(str(content_2020)), ('2020', content_2020 / 'Community'))

    def test_proton_detection_and_manual_config_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            host = Path(temporary)
            steam = host / 'home/deck/.local/share/Steam'
            config_path = 'users/steamuser/AppData/Roaming/Microsoft Flight Simulator'
            prefix = steam / 'steamapps/compatdata/1250410/pfx/drive_c'
            config_2020 = prefix / config_path
            content_2020 = prefix / 'MSFS Packages'
            (content_2020 / 'Community').mkdir(parents=True)
            config_2020.mkdir(parents=True)
            (config_2020 / 'UserCfg.opt').write_text('InstalledPackagesPath "C:\\MSFS Packages"\n')
            with patch('installer.HOST_ROOT', host), patch.dict(os.environ, HOME='/home/deck', clear=True):
                self.assertEqual(detect_content(), ('2020', content_2020))
                unix_config = '/' + config_2020.relative_to(host).as_posix()
                self.assertEqual(identify_location(unix_config), ('2020', content_2020 / 'Community'))
                self.assertEqual(identify_location('~/' + config_2020.relative_to(host / 'home/deck').as_posix()),
                                 ('2020', content_2020 / 'Community'))
                (steam / 'steamapps/libraryfolders.vdf').write_text('"path" "/run/media/deck/SD Card"\n')
                config_2024 = (host / 'run/media/deck/SD Card/steamapps/compatdata/2537590/pfx/drive_c' /
                               (config_path + ' 2024'))
                config_2024.mkdir(parents=True)
                content_2024 = host / 'run/media/deck/SD Card/Flight Simulator'
                (content_2024 / 'Community2024').mkdir(parents=True)
                (config_2024 / 'UserCfg.opt').write_text(
                    'InstalledPackagesPath "/run/media/deck/SD Card/Flight Simulator"\n')
                self.assertEqual(detect_content(), ('2024', content_2024))

    def test_manual_layout_requires_version_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            content = base / 'Packages'
            community = content / 'Community'
            community.mkdir(parents=True)
            with patch.dict(os.environ, APPDATA='', LOCALAPPDATA=''):
                with self.assertRaisesRegex(ValueError, 'identify the MSFS version'):
                    identify_location(str(community))
                (content / 'Official').mkdir()
                self.assertEqual(identify_location(str(base)), ('2020', community))
                (content / 'Official2024').mkdir()
                self.assertEqual(identify_location(str(base)), ('2024', community))
                community_2024 = content / 'Community2024'
                community_2024.mkdir()
                self.assertEqual(identify_location(str(community_2024)), ('2024', community_2024))
                community.rmdir()
                self.assertEqual(identify_location(str(base)), ('2024', community_2024))

    def test_marker_required_for_uninstall(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary)
            self.assertFalse(owned(target))
            marker = target / 'installer-owner.json'
            marker.write_text('{broken')
            self.assertFalse(owned(target))
            marker.write_text(json.dumps({'owner': OWNER}))
            self.assertTrue(owned(target))


if __name__ == '__main__':
    unittest.main()
