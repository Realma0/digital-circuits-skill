"""Headless Java invocation. Opt-in isolation uses defaults and never opens platform preferences."""
import hashlib
from importlib.util import find_spec
import os
from functools import lru_cache
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from zipfile import ZipFile

SCRIPTS = Path(__file__).resolve().parent


def isolated():
    return os.environ.get('DIGITAL_ISOLATED_PREFS', '').lower() in ('1', 'yes', 'true')


@lru_cache(maxsize=4)
def preference_classes(java, timeout):
    compiler = Path(java).with_name('javac.exe' if os.name == 'nt' else 'javac')
    if not compiler.is_file():
        raise ValueError('DIGITAL_ISOLATED_PREFS needs javac next to java. Select a full JDK with --java.')
    directory = TemporaryDirectory(prefix='digital-prefs-')
    p = subprocess.run([str(compiler), '-proc:none', '-encoding', 'UTF-8', '-classpath', directory.name,
                        '-d', directory.name, str(SCRIPTS/'SessionPreferences.java')],
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, errors='replace', timeout=timeout)
    if p.returncode:
        raise ValueError('Cannot prepare isolated Java preferences: ' + p.stderr.strip())
    return directory


def java_command(java, cp, timeout, english=True):
    cmd = [java, '-Djava.awt.headless=true', '-Dfile.encoding=UTF-8']
    if english:
        cmd.extend(['-Duser.language=en', '-Duser.country=US'])
    if isolated():
        cmd.append('-Djava.util.prefs.PreferencesFactory=SessionPreferences')
        cp = preference_classes(java, timeout).name + os.pathsep + str(cp)
    return [*cmd, '-cp', str(cp)]


@lru_cache(maxsize=4)
def compiled_helpers(java, jar, stamp, timeout):
    """Share compiled helpers within a Python invocation. Never reuse classes from the project."""
    compiler = Path(java).with_name('javac.exe' if os.name == 'nt' else 'javac')
    if not compiler.is_file():
        return None, 0.0
    folder = TemporaryDirectory(prefix='digital-helpers-')
    start = monotonic()
    sources = [str(SCRIPTS/f'{name}.java') for name in ('InspectPins', 'ProjectModel', 'PeripheralTest')]
    proc = subprocess.run([str(compiler), '-proc:none', '-encoding', 'UTF-8', '-cp', str(jar),
                           '-d', folder.name, *sources], stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, errors='replace', timeout=timeout)
    if proc.returncode:
        # A different Digital release may support only a subset of the helpers.
        # Run the requested source by itself and surface its own diagnostics.
        folder.cleanup()
        return None, monotonic()-start
    return folder, monotonic()-start


def helper_command(java, jar, timeout, name, english=True):
    stats = Path(jar).stat()
    folder, _ = compiled_helpers(java, str(jar), (stats.st_mtime_ns, stats.st_size), timeout)
    if folder is None:
        return [*java_command(java, jar, timeout, english), str(SCRIPTS/f'{name}.java')]
    return [*java_command(java, folder.name + os.pathsep + str(jar), timeout, english), name]


def runtime_info(java, jar, version):
    with ZipFile(jar) as bundle:
        manifest = bundle.read('META-INF/MANIFEST.MF').decode('utf-8', 'replace')
        if 'CLI.class' not in bundle.namelist():
            raise ValueError(f'{jar.name} does not contain the Digital CLI.')
    revision = next((x.split(':', 1)[1].strip() for x in manifest.splitlines()
                     if x.startswith('Build-SCM-Revision:')), 'unspecified')
    node = shutil.which('node')
    playwright = False
    if node:
        try:
            status = subprocess.run([node, '-e', "require.resolve('playwright')"], cwd=SCRIPTS,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
            playwright = status.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
    javac = Path(java).with_name('javac.exe' if os.name == 'nt' else 'javac')
    return {'java': str(java), 'java_major': version, 'digital_revision': revision,
            'python': sys.version.split()[0], 'terminal_encoding': sys.stdout.encoding, 'java_encoding': 'UTF-8',
            'sibling_javac': javac.is_file(), 'pypdf_importable': find_spec('pypdf') is not None,
            'playwright_resolvable': playwright, 'browser_channel': os.getenv('DIGITAL_BROWSER_CHANNEL', 'bundled'),
            'jar_sha256': hashlib.sha256(Path(jar).read_bytes()).hexdigest(),
            'preferences': 'process defaults' if isolated() else 'system profile',
            'optional_tools_on_path': {t: bool(shutil.which(t)) for t in
                                       ('node', 'customasm', 'pdftotext', 'pdftoppm', 'tesseract')}}
