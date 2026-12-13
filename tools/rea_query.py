"""Query the persistent local REA bridge and retain its complete evidence envelope.

The console prints a bounded digest; full native evidence stays in --output.
"""
import argparse
import json
from pathlib import Path
import urllib.request


def query(name, arguments, output, timeout=600, limit=12000):
    output = Path(output)
    if output.exists():
        raise ValueError('refuse to overwrite retained REA evidence')
    request = urllib.request.Request('http://127.0.0.1:18771',
        data=json.dumps({'name': name, 'args': arguments}).encode('utf-8'),
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.load(response)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=True, indent=1)
        stream.write('\n')
    envelope = result.get('result', {}).get('structuredContent', {})
    normalized = envelope.get('normalized_result')
    if isinstance(normalized, dict) and isinstance(normalized.get('items'), list):
        summary = [{key: row[key] for key in ('address', 'procedure', 'status', 'pseudocode') if key in row}
                   for row in normalized['items']]
    else:
        summary = normalized if normalized is not None else {'status': 'inspect retained evidence',
            'rpc_error': bool(result.get('error')), 'tool_error': bool(result.get('result', {}).get('isError'))}
    print(json.dumps({'output': str(output), 'summary': summary}, ensure_ascii=True)[:limit])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tool')
    parser.add_argument('--args', default='{}', help='REA arguments as JSON')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--limit', default=12000, type=int)
    args = parser.parse_args()
    if not 256 <= args.limit <= 40000: parser.error('limit must be 256..40000 characters')
    query(args.tool, json.loads(args.args), args.output, limit=args.limit)


if __name__ == '__main__':
    main()
