"""Verify supplied artifacts/receipts; missing driver observations remain incomplete."""
import argparse
import json
from pathlib import Path
from resource_provenance import json_bytes, verify_pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs', type=Path, help='Explicit artifact paths in a schema1 JSON file')
    for name in ('source', 'main', 'harness'):
        parser.add_argument('--expected-' + name, required=True)
    parser.add_argument('--expected-harness-manifest-sha256', required=True,
                        help='SHA256 of payload.json from the pinned harness commit in the job context')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = verify_pair(json_bytes(args.inputs.read_bytes()), args.inputs.resolve().parent,
                         {name: getattr(args, 'expected_' + name) for name in
                          ('source', 'main', 'harness', 'harness_manifest_sha256')})
    text = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end='')
    return 0 if result['comparison']['result'] == 'pass' else 2


if __name__ == '__main__':
    raise SystemExit(main())
