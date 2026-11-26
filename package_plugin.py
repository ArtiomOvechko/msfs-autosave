"""Build the Community payload from the WASM module and Autosave panel sources."""
import argparse
import json
from pathlib import Path
import shutil
import struct
import xml.etree.ElementTree as ET
from uuid import UUID


ROOT = Path(__file__).resolve().parent
PACKAGE_NAME = 'msfs-autosave'
SOURCES = ROOT / 'plugin' / 'PackageSources'
DESCRIPTOR = SOURCES / 'InGamePanels' / 'InGamePanel_Autosave.xml'

# Legacy InGamePanels SPB property IDs and sizes. The format and text encoding
# can be checked with https://github.com/digitaljonx/fs2_spb2xml/blob/main/docs/FORMAT.md
# and the MSFS 2020 toolbar window template's XML and compiled sample.
PANEL_TAGS = (
    ('document', 'ee6fd77b-14bb-497c-ae59-0ccdd90eaa68', -1),
    ('type', 'bdac895e-5ed0-480d-8d09-c4085785c2ff', -1),
    ('version', 'e0829420-4fa2-4cb5-82b2-f18b6d0f9256', 8),
    ('filename', 'e714feba-bdca-4d18-865f-ee991266d625', -1),
    ('panel', '50f3ce29-abad-4fa5-83a2-e6f24df78991', -1),
    ('id', 'd3a57fc5-deff-4ec9-b84f-dc9b29018ab4', -1),
    ('Name', '5afa22a2-be9a-4bde-886d-a1a072879fda', -1),
    ('url', '68b57d5f-f513-4bd1-b321-615d0acf8d47', -1),
    ('resizeDirections', '57ce7f54-bbe6-446f-bff8-65ce02b53009', 4),
    ('minWidth', 'ba3ab7bc-8fe2-4d6b-9729-31831d4252df', 4),
    ('minHeight', 'f0ce4d3e-8236-48b2-a5b7-559bec77810a', 4),
    ('defaultWidth', '3242b0d8-a65b-46b1-9fcf-9f4bdf367da6', 4),
    ('defaultHeight', '2fa37e31-3d66-44ee-a95e-fcacc9aa93e5', 4),
    ('defaultTop', 'e6e4e1e5-1b55-4883-b1ff-14895c73c2ee', 4),
    ('defaultRight', '44837f1f-018e-4be0-b416-7aa70d2cfb4b', 4),
    ('icon', 'fbc73bd9-91c7-45e8-9444-3bc75da6651d', -1),
    ('buttonVisible', '9d9e20fe-ee40-4481-b975-076f58e8e14c', 4),
)

# Prefix of the position-dependent text mask, recovered from the template's
# public panel URL and checked against its other text fields.
TEXT_MASK = bytes.fromhex(
    '2a072b31325c638ebff152b5480c02540e566264b8c62183e7a46f901804a81ca'
    'cc4c87591420bd34dde25300855385d8d95'
)


def compile_panel(document):
    panel = document.find('InGamePanels.InGamePanelDefinition')
    if document.tag != 'SimBase.Document' or document.get('Type') != 'InGamePanels' or panel is None:
        raise ValueError('Expected one InGamePanels definition.')
    if panel.get('resizeDirections', '').lower() != 'both':
        raise ValueError('The Autosave panel must support resizing in both directions.')
    visible = {'true': 1, 'false': 0}[panel.attrib['buttonVisible'].lower()]
    version = tuple(int(part) for part in document.attrib['version'].replace(',', '.').split('.'))
    tag_ids = {name: number for number, (name, _, _) in enumerate(PANEL_TAGS, 1)}

    def tag(name, value):
        return struct.pack('<I', tag_ids[name]) + value

    def variable(name, value):
        return tag(name, struct.pack('<I', len(value)) + value)

    def text(name, value):
        encoded = value.encode('ascii') + b'\0'
        if len(encoded) > len(TEXT_MASK):
            raise ValueError(f'The legacy toolbar text field {name} is too long.')
        return variable(name, bytes(byte ^ mask for byte, mask in zip(encoded, TEXT_MASK)))

    end = struct.pack('<I', 0)
    dimensions = ('minWidth', 'minHeight', 'defaultWidth', 'defaultHeight', 'defaultTop', 'defaultRight')
    panel_bytes = (
        b''.join(text(name, panel.attrib[name]) for name in ('id', 'Name', 'url'))
        + tag('resizeDirections', struct.pack('<I', 3))
        + b''.join(tag(name, struct.pack('<f', float(panel.attrib[name]))) for name in dimensions)
        + text('icon', panel.attrib['icon'])
        + tag('buttonVisible', struct.pack('<I', visible))
        + end
    )
    document_bytes = (
        text('type', document.attrib['Type'])
        + tag('version', struct.pack('<2I', *version))
        + text('filename', document.findtext('Filename'))
        + variable('panel', panel_bytes)
        + end
    )
    header = struct.pack('<H12I', 0xEBAC, 20, 1, 0, 512, 1, 0, len(PANEL_TAGS) + 1, 0, 0, 0, 0, 0)
    tags = b''.join(struct.pack('<16si', UUID(guid).bytes_le, size) for _, guid, size in PANEL_TAGS)
    return header + tags + variable('document', document_bytes)


def build_package(module, output):
    with module.open('rb') as binary:
        if binary.read(8) != b'\x00asm\x01\x00\x00\x00':
            raise ValueError(f'Invalid WebAssembly module: {module}')
    document = ET.parse(DESCRIPTOR).getroot()
    panel_bytes = compile_panel(document)
    package_definition = ET.parse(ROOT / 'plugin' / 'PackageDefinitions' / 'msfs-autosave.xml').getroot()
    package = output / PACKAGE_NAME
    package.mkdir(parents=True)
    shutil.copytree(SOURCES / 'html_ui', package / 'html_ui')
    (package / 'modules').mkdir()
    shutil.copy2(module, package / 'modules' / 'Autosave.wasm')
    (package / 'InGamePanels').mkdir()
    (package / 'InGamePanels' / DESCRIPTOR.with_suffix('.spb').name).write_bytes(panel_bytes)

    assets = []
    for path in sorted(package.rglob('*')):
        if path.is_file():
            info = path.stat()
            assets.append({
                'path': path.relative_to(package).as_posix(),
                'size': info.st_size,
                'date': info.st_mtime_ns // 100 + 116444736000000000,
            })
    manifest = {
        'dependencies': [],
        'content_type': 'MISC',
        'title': package_definition.findtext('ItemSettings/Title'),
        'manufacturer': '',
        'creator': package_definition.findtext('ItemSettings/Creator'),
        'package_version': package_definition.attrib['Version'],
        'minimum_game_version': '1.38.2',
        'release_notes': {'neutral': {'LastUpdate': '', 'OlderHistory': ''}},
    }
    for name, data in (('manifest', manifest), ('layout', {'content': assets})):
        (package / f'{name}.json').write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    return package


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('module', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    print(build_package(args.module, args.output))
