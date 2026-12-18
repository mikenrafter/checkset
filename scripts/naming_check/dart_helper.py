"""Prepare the bundled Dart package in an optional writable directory."""
import hashlib
import os
from pathlib import Path
import shutil


BUNDLED_PACKAGE = Path(__file__).parent / 'dart'


def source_hash(package):
    files = [package / 'pubspec.yaml', package / 'pubspec.lock']
    files.extend(sorted((package / 'bin').rglob('*')))
    digest = hashlib.sha256()
    for path in files:
        if path.is_file():
            digest.update(str(path.relative_to(package)).encode() + b'\0')
            digest.update(path.read_bytes() + b'\0')
    return digest.digest()


def dart_package():
    """Return the helper path; refresh override sources while retaining resolved dependencies.

    A changed pubspec or lockfile invalidates package_config so the caller asks
    for dart pub get again. Filesystem failures propagate as OSError.
    """
    override = os.environ.get('CHECKSET_DART_HELPER')
    if not override:
        return BUNDLED_PACKAGE
    package = Path(override).expanduser().resolve()
    if source_hash(package) == source_hash(BUNDLED_PACKAGE):
        return package
    package.mkdir(parents=True, exist_ok=True)
    for name in ('pubspec.yaml', 'pubspec.lock'):
        source, destination = BUNDLED_PACKAGE / name, package / name
        if not destination.is_file() or destination.read_bytes() != source.read_bytes():
            (package / '.dart_tool/package_config.json').unlink(missing_ok=True)
            shutil.copyfile(source, destination)
    if (package / 'bin').exists():
        shutil.rmtree(package / 'bin')
    for source in sorted((BUNDLED_PACKAGE / 'bin').rglob('*')):
        destination = package / source.relative_to(BUNDLED_PACKAGE)
        if source.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
    return package
