"""Native FLT save policies; deliberately does not fabricate a weather snapshot."""
import hashlib
import json
from pathlib import Path
import re


DEFAULT_SAVE_TIME = False
DEFAULT_SAVE_WEATHER = False


def decode_flight(raw):
    if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return raw.decode('utf-16'), 'utf-16-le' if raw[:2] == b'\xff\xfe' else 'utf-16-be', raw[:2]
    if raw.startswith(b'\xef\xbb\xbf'):
        return raw[3:].decode('utf-8'), 'utf-8', raw[:3]
    # All policy keys/values are ASCII. Latin-1 preserves any original ANSI or
    # UTF-8 non-ASCII bytes exactly without guessing the machine's code page.
    return raw.decode('latin-1'), 'latin-1', b''


def sections(text):
    return list(re.finditer(r'^\s*\[([^\]\r\n]+)\][^\r\n]*(?:\r?\n|$)', text, re.MULTILINE))


def read_section(text, name):
    matches = sections(text)
    found = [i for i, match in enumerate(matches) if match[1].strip().casefold() == name.casefold()]
    if len(found) != 1:
        raise ValueError(f'Expected one [{name}] section in the native flight save.')
    index = found[0]
    start = matches[index].end()
    end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
    return start, end, text[start:end]


def values(body):
    return {match[1].casefold(): match[2].strip() for match in
            re.finditer(r'^\s*([^=;#\r\n]+?)\s*=([^\r\n]*)', body, re.MULTILINE)}


def set_values(text, section, updates):
    start, end, body = read_section(text, section)
    newline = '\r\n' if '\r\n' in text else '\n'
    for key, value in updates.items():
        pattern = re.compile(r'^(\s*' + re.escape(key) + r'\s*=)[^\r\n]*', re.MULTILINE | re.IGNORECASE)
        if pattern.search(body):
            body = pattern.sub(lambda match: match[1] + value, body)
        else:
            if body and not body.endswith('\n'):
                body += newline
            body += f'{key}={value}{newline}'
    return text[:start] + body + text[end:]


def metadata_path(path):
    return Path(str(path) + '.autosave.json')


def finalize_snapshot(path, save_time=DEFAULT_SAVE_TIME, save_weather=DEFAULT_SAVE_WEATHER):
    """Call only once the simulator's FLT write has settled.

    Returns a user-facing warning, if the native save cannot freeze its weather.
    Time fields and all aircraft state remain the simulator's own serialization.
    """
    path = Path(path)
    original = path.read_bytes()
    text, encoding, bom = decode_flight(original)
    _, _, date = read_section(text, 'DateTimeSeason')
    if not all(key in values(date) for key in ('year', 'day', 'hours', 'minutes', 'seconds')):
        raise ValueError('Native flight save has incomplete time fields; snapshot was not finalized.')
    _, _, weather = read_section(text, 'Weather')
    weather_values = values(weather)
    warning = ''
    weather_capture = 'native'
    if not save_weather:
        text = set_values(text, 'Weather', {
            'UseLiveWeather': 'True', 'UseWeatherFile': 'False',
            'WeatherPresetFile': '', 'WeatherCanBeLive': 'True',
        })
        weather_capture = 'live-on-restore'
    elif weather_values.get('useliveweather', '').casefold() not in ('false', '0'):
        weather_capture = 'not-frozen'
        warning = 'Weather snapshot unavailable: this save may use Live Weather. Exact Live Weather capture is unsupported.'
    else:
        warning = 'Weather uses the native saved preset; edited or unsaved preset details may not restore exactly.'

    result = bom + text.encode(encoding)
    # A stale sidecar must never apply a previous policy to a new overwrite.
    metadata_path(path).unlink(missing_ok=True)
    if result != original:
        temporary = path.with_suffix(path.suffix + '.policy.tmp')
        try:
            temporary.write_bytes(result)
            if path.read_bytes() != original:
                raise OSError('Simulator is still updating the flight file; try again after it finishes.')
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    metadata = dict(schema=1, owner='msfs2020-autosave', save_time=bool(save_time),
                    save_weather=bool(save_weather), weather_capture=weather_capture,
                    flight_sha256=hashlib.sha256(result).hexdigest())
    sidecar = metadata_path(path)
    temporary = sidecar.with_suffix('.tmp')
    try:
        temporary.write_text(json.dumps(metadata, indent=2), encoding='utf-8')
        temporary.replace(sidecar)
    finally:
        temporary.unlink(missing_ok=True)
    return warning


def needs_live_time(path):
    """Only app-created, hash-matched saves may adjust the simulator clock."""
    try:
        path = Path(path)
        metadata = json.loads(metadata_path(path).read_text(encoding='utf-8'))
        return (metadata.get('schema') == 1 and metadata.get('owner') == 'msfs2020-autosave'
                and metadata.get('save_time') is False
                and metadata.get('flight_sha256') == hashlib.sha256(path.read_bytes()).hexdigest())
    except (OSError, ValueError, AttributeError, TypeError):
        return False
