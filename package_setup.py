"""Collect an application-local CPython runtime without freezing the installer."""
import argparse
from pathlib import Path
import shutil
import sys
import zipfile

from package_plugin import build_package


def build_setup(module, bundle):
    python = Path(sys.base_prefix)
    version = f'{sys.version_info.major}{sys.version_info.minor}'
    runtime = bundle / 'runtime'
    runtime.mkdir(parents=True)
    for name in (f'python{version}.dll', 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
        shutil.copy2(python / name, bundle / name)
    shutil.copy2(python / 'LICENSE.txt', runtime / 'PYTHON-LICENSE.txt')
    shutil.copytree(python / 'DLLs', runtime / 'DLLs',
                    ignore=shutil.ignore_patterns('*.pdb', '*.lib', '__pycache__'))
    shutil.copytree(python / 'tcl', runtime / 'tcl')
    # Bundle the standard library as source so the shipped logic can be inspected.
    excluded = {'site-packages', '__pycache__', 'test', 'tests', 'idlelib', 'ensurepip'}
    with zipfile.ZipFile(runtime / f'python{version}.zip', 'w', zipfile.ZIP_DEFLATED) as archive:
        for source in sorted((python / 'Lib').rglob('*.py')):
            relative = source.relative_to(python / 'Lib')
            if not excluded.intersection(relative.parts):
                archive.write(source, relative.as_posix())
    (bundle / f'python{version}._pth').write_text(
        f'runtime/python{version}.zip\nruntime/DLLs\n.\n', encoding='ascii')
    root = Path(__file__).resolve().parent
    for name in ('installer.py', 'setup.ico', 'setup-icon-license.txt', 'LICENSE'):
        shutil.copy2(root / name, bundle / name)
    package = build_package(module, runtime)
    shutil.move(str(package), str(bundle / 'payload'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('module', type=Path)
    parser.add_argument('bundle', type=Path)
    args = parser.parse_args()
    build_setup(args.module, args.bundle)
