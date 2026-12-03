"""Verify original build/session/video evidence; missing proof stays inconclusive."""
import argparse
import json
from pathlib import Path
from resource_provenance import EvidenceError, json_bytes, verify_pair


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs', type=Path, help='Explicit artifact paths and run reports in a schema2 JSON file; legacy schema1 stays inconclusive')
    for name in ('source', 'main', 'harness'):
        parser.add_argument('--expected-' + name, required=True)
    parser.add_argument('--expected-harness-manifest-sha256', required=True,
                        help='SHA256 of payload.json from the pinned harness commit in the job context')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        if args.inputs.stat().st_size > 1024 * 1024:
            raise EvidenceError('Oversized resource evidence input specification')
        result = verify_pair(json_bytes(args.inputs.read_bytes()), args.inputs.resolve().parent,
                             {name: getattr(args, 'expected_' + name) for name in
                              ('source', 'main', 'harness', 'harness_manifest_sha256')})
    except (EvidenceError, OSError) as error:
        result = {'schema': 1, 'artifact_provenance_verified': False, 'qualification_provenance_verified': False,
                  'files': [], 'comparison': {'result': 'inconclusive', 'reason': str(error)}, 'physical_hardware': False}
    text = json.dumps(result, indent=2) + '\n'
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end='')
    return 0 if result['comparison']['result'] == 'pass' else 2


if __name__ == '__main__':
    raise SystemExit(main())
