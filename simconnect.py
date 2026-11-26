"""Small Windows x64 adapter for the official SimConnect flight-save API."""
import ctypes as c
from pathlib import Path
import sys
from datetime import datetime, timezone

D = c.c_uint32


class SimConnect:
    def __init__(self):
        self.handle = c.c_void_p()
        self.dll = None
        self.running = False
        self.paused = True
        self.loaded_flights = []

    def connect(self):
        if self.dll is None:
            base = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
            local = base / 'SimConnect.dll'
            self.dll = c.WinDLL(str(local) if local.exists() else 'SimConnect.dll')
            definitions = {
                'Open': [c.POINTER(c.c_void_p), c.c_char_p, c.c_void_p, D, c.c_void_p, D],
                'Close': [c.c_void_p],
                'SubscribeToSystemEvent': [c.c_void_p, D, c.c_char_p],
                'RequestSystemState': [c.c_void_p, D, c.c_char_p],
                'GetNextDispatch': [c.c_void_p, c.POINTER(c.c_void_p), c.POINTER(D)],
                'FlightSave': [c.c_void_p, c.c_char_p, c.c_char_p, c.c_char_p, D],
                'MapClientEventToSimEvent': [c.c_void_p, D, c.c_char_p],
                'TransmitClientEvent': [c.c_void_p, D, D, D, D, D],
            }
            for name, args in definitions.items():
                fn = getattr(self.dll, 'SimConnect_' + name)
                fn.argtypes = args
                fn.restype = c.c_int32
        try:
            self.call('Open', c.byref(self.handle), b'MSFS Autosave', None, 0, None, 0)
            for event_id, name in [(1, b'SimStart'), (2, b'SimStop'), (3, b'Pause'), (4, b'FlightLoaded')]:
                self.call('SubscribeToSystemEvent', self.handle, event_id, name)
            for event_id, name in self.clock_events():
                self.call('MapClientEventToSimEvent', self.handle, event_id, name)
            self.call('RequestSystemState', self.handle, 10, b'Sim')
        except Exception:
            self.close()
            raise

    def call(self, name, *args):
        result = getattr(self.dll, 'SimConnect_' + name)(*args)
        if result < 0:
            raise RuntimeError(f'SimConnect {name}: HRESULT 0x{result & 0xffffffff:08X}')

    def poll(self):
        for _ in range(100):
            data, size = c.c_void_p(), D()
            result = self.dll.SimConnect_GetNextDispatch(self.handle, c.byref(data), c.byref(size))
            if result < 0 or not data.value:
                break
            if size.value < 12:
                continue
            words = c.cast(data, c.POINTER(D))
            kind = words[2]
            if kind == 3:
                raise ConnectionError('Simulator closed')
            if kind == 1 and size.value >= 24:
                raise RuntimeError(f'SimConnect exception {words[3]} (request {words[4]})')
            if kind == 4 and size.value >= 24:
                event, value = words[4], words[5]
                if event == 1:
                    self.running = True
                elif event == 2:
                    self.running = False
                elif event == 3:
                    self.paused = bool(value)
            if kind == 15 and size.value >= 20:
                request, value = words[3], words[4]
                if request == 10:
                    self.running = bool(value)
            if kind == 6 and size.value >= 25 and words[4] == 4:
                filename = c.string_at(data.value + 24, min(260, size.value - 24)).split(b'\0', 1)[0]
                self.loaded_flights.append(Path(filename.decode('mbcs')))

    @staticmethod
    def clock_events():
        return [(101, b'ZULU_YEAR_SET'), (102, b'ZULU_DAY_SET'),
                (103, b'ZULU_HOURS_SET'), (104, b'ZULU_MINUTES_SET'), (105, b'CLOCK_SECONDS_ZERO')]

    def use_current_time(self, now=None):
        # UTC avoids confusing the PC's timezone with the aircraft's timezone.
        # MSFS derives local time at the restored aircraft location from UTC.
        now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        for (event_id, _), value in zip(self.clock_events(),
                                       (now.year, now.timetuple().tm_yday, now.hour, now.minute, 0)):
            # SIMCONNECT_EVENT_FLAG_GROUPID_IS_PRIORITY = 0x10; highest priority = 1.
            self.call('TransmitClientEvent', self.handle, 0, event_id, value, 1, 0x10)

    def save(self, path):
        # SimConnect uses Windows ANSI strings, not UTF-8.
        self.call('FlightSave', self.handle, str(path).encode('mbcs'),
                  b'Autosave', b'Saved by MSFS Autosave', 0)

    def close(self):
        if self.handle.value and self.dll:
            self.dll.SimConnect_Close(self.handle)
        self.handle = c.c_void_p()
        self.running = False
        self.paused = True
        self.loaded_flights.clear()
