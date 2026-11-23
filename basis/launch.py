"""Interactive entry point for the double-click Basis launcher."""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from .extract import cli


def main():
    arguments = sys.argv[1:]
    if arguments and arguments[0].lower() == '--no-pause':
        arguments = arguments[1:]
    if not arguments:
        try:
            quarter = input('Delivery quarter (e.g. 2027Q1): ').strip().upper()
            as_of = input('As-of date (YYYY-MM-DD; Enter for today): ').strip()
            previous = input('Previous comparison date (YYYY-MM-DD; Enter selects previous reporting cycle): ').strip()
        except (EOFError, KeyboardInterrupt):
            print('\nBasis extraction cancelled.', file=sys.stderr)
            return 1
        as_of = as_of or datetime.now(ZoneInfo('Europe/London')).date().isoformat()
        arguments = [quarter, '--as-of', as_of]
        if previous:
            arguments.extend(['--previous-as-of', previous])
    sys.argv = ['basis', *arguments]
    return cli()


if __name__ == '__main__':
    raise SystemExit(main())
