"""Report locations and isolated runtime scratch; no report calculations."""
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def temporary_directory(module):
    """Data-only scratch; never write source or bytecode into this directory."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', module):
        raise ValueError('Temporary directory owner must be a module name')
    parent = ROOT / 'outputs' / '.tmp' / module
    if not parent.resolve().is_relative_to((ROOT / 'outputs' / '.tmp').resolve()):
        raise ValueError('Temporary directory must remain inside outputs/.tmp')
    parent.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=parent, prefix='run-')


def run(module, arguments):
    """Run Python from this repository, changing only the child's environment."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', module):
        raise ValueError('Runtime owner must be a module name')
    # Libraries such as AppTest generate source in the system temporary folder.
    # Keep that child-only scratch with code, separate from output data scratch.
    parent = ROOT / module if module == 'verification' else ROOT / module / 'tests'
    if not parent.is_dir() or not parent.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError(f'Runtime owner has no test directory: {module}')
    for value in arguments:
        if str(value).lower().endswith(('.py', '.pyw', '.pyc', '.pyo')):
            if (ROOT / value).resolve().is_relative_to((ROOT / 'outputs').resolve()):
                raise ValueError('Python source must not be executed from outputs/')
    with tempfile.TemporaryDirectory(dir=parent, prefix='.runtime-') as folder:
        environment = os.environ.copy()
        environment.update(TEMP=folder, TMP=folder, TMPDIR=folder,
                           PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, *arguments], cwd=ROOT,
                              env=environment).returncode


def dated_path(folder, stem, *, at=None):
    """Readable UTC minute, with a short revision when a name is already used."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', stem):
        raise ValueError('Output names may contain only letters, numbers, underscores and hyphens')
    at = at or datetime.now(timezone.utc)
    stamp = at.astimezone(timezone.utc).strftime('%Y-%m-%d_%H-%M')
    # EOD's requested report date is already shown in the JSON; avoid repeating today's date.
    if stem == 'eod-' + at.astimezone(timezone.utc).date().isoformat():
        stem = 'eod'
    base = f'{stem}_{stamp}'
    revision = 1
    while True:
        tag = '' if revision == 1 else f'_r{revision}'
        path = Path(folder) / (base + tag + '.json')
        if not any(path.with_suffix(suffix).exists() for suffix in ['.json', '.snapshot.json', '.html', '.csv']):
            return path
        revision += 1


def output_path(report, stem, value=None):
    folder = ROOT / 'outputs' / report
    path = (ROOT / value).resolve() if value else dated_path(folder, stem)
    if not path.is_relative_to(folder) or path.suffix != '.json':
        raise ValueError(f'Output must be a JSON file inside outputs/{report}/')
    if path.exists():
        raise ValueError(f'Output already exists: {path.name}; choose a new filename')
    return path


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description='Run Python with isolated module scratch')
    parser.add_argument('module', help='Owning package (or verification); runtime scratch stays with its tests')
    parser.add_argument('arguments', nargs=argparse.REMAINDER, help='Python arguments, e.g. -m basis --help')
    args = parser.parse_args(argv)
    if not args.arguments:
        parser.error('Python arguments are required')
    try:
        return run(args.module, args.arguments)
    except ValueError as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
