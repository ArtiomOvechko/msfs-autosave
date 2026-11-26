import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

from snapshot import (DEFAULT_SAVE_TIME, DEFAULT_SAVE_WEATHER, decode_flight,
                      finalize_snapshot, metadata_path, needs_live_time, read_section, values)
from simconnect import SimConnect


FLIGHT = ('; native save\r\n[DateTimeSeason]\r\nYear=2026\r\nDay=314\r\nHours=17\r\n'
          'Minutes=12\r\nSeconds=37.25\r\nUseZuluTime=False\r\n'
          '[Weather]\r\nUseWeatherFile=True\r\nUseLiveWeather=False\r\n'
          'WeatherPresetFile=.\\WeatherPresets\\Rain.WPR\r\nWeatherCanBeLive=False\r\n'
          '[SimVars.0]\r\nLatitude=47.5\r\nLongitude=25.5\r\nAltitude=15000\r\n'
          '[UnrecognizedAircraftSection]\r\nOpaqueValue=Do not change me\r\n')


class SnapshotTests(unittest.TestCase):
    def test_defaults_use_live_time_and_weather(self):
        self.assertFalse(DEFAULT_SAVE_TIME)
        self.assertFalse(DEFAULT_SAVE_WEATHER)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Autosave.FLT'
            path.write_bytes(FLIGHT.encode())
            finalize_snapshot(path)
            text, _, _ = decode_flight(path.read_bytes())
            self.assertEqual(values(read_section(text, 'Weather')[2])['useliveweather'], 'True')
            self.assertTrue(needs_live_time(path))
            settings = json.loads(metadata_path(path).read_text())
            self.assertFalse(settings['save_time'])
            self.assertFalse(settings['save_weather'])

    def test_opt_in_preserves_native_time_and_preset_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Autosave.FLT'
            original = FLIGHT.encode()
            path.write_bytes(original)
            finalize_snapshot(path, True, True)
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(needs_live_time(path))
            settings = json.loads(metadata_path(path).read_text())
            self.assertTrue(settings['save_time'])
            self.assertTrue(settings['save_weather'])

    def test_independent_settings_and_untouched_aircraft_state(self):
        for save_time in (True, False):
            for save_weather in (True, False):
                with self.subTest(save_time=save_time, save_weather=save_weather), tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / 'Autosave.FLT'
                    path.write_bytes(FLIGHT.encode())
                    finalize_snapshot(path, save_time, save_weather)
                    updated, _, _ = decode_flight(path.read_bytes())
                    for section in ['DateTimeSeason', 'SimVars.0', 'UnrecognizedAircraftSection']:
                        self.assertEqual(read_section(updated, section)[2], read_section(FLIGHT, section)[2])
                    weather = values(read_section(updated, 'Weather')[2])
                    self.assertEqual(weather['useliveweather'], 'False' if save_weather else 'True')
                    if not save_weather:
                        self.assertEqual(weather['useweatherfile'], 'False')
                        self.assertEqual(weather['weatherpresetfile'], '')
                        self.assertEqual(weather['weathercanbelive'], 'True')
                    self.assertEqual(needs_live_time(path), not save_time)

    def test_live_weather_is_not_falsely_marked_as_frozen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Autosave.FLT'
            original = FLIGHT.replace('UseLiveWeather=False', 'UseLiveWeather=True').encode()
            path.write_bytes(original)
            warning = finalize_snapshot(path, True, True)
            self.assertIn('unsupported', warning)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(json.loads(metadata_path(path).read_text())['weather_capture'], 'not-frozen')

    def test_all_encodings_preserve_other_sections(self):
        for encoding, bom in [('latin-1', b''), ('utf-8', b'\xef\xbb\xbf'),
                              ('utf-16-le', b'\xff\xfe'), ('utf-16-be', b'\xfe\xff')]:
            with self.subTest(encoding=encoding), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'Autosave.FLT'
                source = FLIGHT.replace('Do not change me', 'Café')
                path.write_bytes(bom + source.encode(encoding))
                finalize_snapshot(path, False, False)
                result = path.read_bytes()
                self.assertTrue(result.startswith(bom))
                text, _, _ = decode_flight(result)
                self.assertEqual(read_section(text, 'UnrecognizedAircraftSection')[2],
                                 read_section(source, 'UnrecognizedAircraftSection')[2])
                self.assertTrue(needs_live_time(path))

    def test_unrelated_changed_or_malformed_files_cannot_adjust_clock(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Autosave.FLT'
            path.write_bytes(FLIGHT.encode())
            self.assertFalse(needs_live_time(path))
            finalize_snapshot(path, False, True)
            self.assertTrue(needs_live_time(path))
            path.write_bytes(path.read_bytes() + b';changed')
            self.assertFalse(needs_live_time(path))
            for bad in ['{broken', '[]', 'null']:
                metadata_path(path).write_text(bad)
                self.assertFalse(needs_live_time(path))

    def test_incomplete_native_file_is_not_rewritten(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Autosave.FLT'
            original = b'[SimVars.0]\nLatitude=1\n'
            path.write_bytes(original)
            with self.assertRaises(ValueError):
                finalize_snapshot(path, False, False)
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(metadata_path(path).exists())

    def test_overwrite_replaces_previous_live_time_policy(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Autosave.FLT'
            path.write_bytes(FLIGHT.encode())
            finalize_snapshot(path, False, False)
            self.assertTrue(needs_live_time(path))
            path.write_bytes(FLIGHT.encode())
            finalize_snapshot(path, True, True)
            self.assertFalse(needs_live_time(path))


class ClockTests(unittest.TestCase):
    def test_current_clock_uses_utc_and_aircraft_local_timezone(self):
        sim = SimConnect()
        calls = []
        sim.call = lambda *args: calls.append(args)
        # The caller's local date differs from UTC; the aircraft must use UTC.
        now = datetime(2026, 1, 1, 1, 15, 34, tzinfo=timezone(timedelta(hours=3)))
        sim.use_current_time(now)
        self.assertEqual([args[4] for args in calls], [2025, 365, 22, 15, 0])
        self.assertEqual([args[3] for args in calls], [101, 102, 103, 104, 105])
        self.assertTrue(all(args[0] == 'TransmitClientEvent' and args[-2:] == (1, 0x10) for args in calls))


if __name__ == '__main__':
    unittest.main()
