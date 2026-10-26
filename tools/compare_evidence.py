"""Compare live-value candidates within one observation series, excluding reuse."""
import argparse
import json
from pathlib import Path

if __package__:
    from .fusion_runtime import compare_snapshots
else:
    from fusion_runtime import compare_snapshots


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    parser.add_argument('--before', type=int, default=0)
    parser.add_argument('--after', type=int, default=1)
    args = parser.parse_args(argv)
    try:
        with args.capture.open(encoding='utf-8-sig') as source:
            capture = json.load(source)
        result = compare_snapshots(capture, args.before, args.after)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        parser.exit(1, f'comparison refused: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
