"""Verify all six original console guest cases against owning build identities."""
import argparse
import configparser
import json
from pathlib import Path

from guest_cases import encoded, prepare_guest_summary, verify_guest_cases
from resource_provenance import json_bytes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog', type=Path)
    for name in ('source', 'main', 'harness', 'harness-manifest-sha256'):
        parser.add_argument('--expected-'+name, required=True)
    parser.add_argument('--expected-camera-fov', type=float, required=True,
                        help='Derived from the owning committed source by the trusted caller, not from a summary')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--prepare-summary', type=Path,
                        help='Construct a NONQUALIFYING original-only summary without video decoding')
    parser.add_argument('--inventory-output', type=Path,
                        help='Original-only inventory accompanying --prepare-summary, never a final proof')
    args = parser.parse_args()
    if bool(args.prepare_summary) != bool(args.inventory_output) or args.prepare_summary and args.output:
        parser.error('Preparation requires --prepare-summary and --inventory-output together, without strict --output')
    try:
        if args.catalog.is_symlink() or args.catalog.stat().st_size > 1024*1024:
            raise ValueError('Missing or oversized portable guest catalog')
        expected = {name: getattr(args, 'expected_'+name) for name in
                    ('source', 'main', 'harness', 'harness_manifest_sha256')}
        expected['camera_fov_degrees'] = args.expected_camera_fov
        specification = json_bytes(args.catalog.read_bytes())
        if args.prepare_summary:
            prepared = prepare_guest_summary(specification, args.catalog.resolve().parent, expected)
            protected = set(prepared['inputs'].snapshots) | {args.catalog.resolve()}
            require_output = (args.prepare_summary.resolve(), args.inventory_output.resolve())
            if require_output[0] == require_output[1] or any(path in protected for path in require_output):
                raise ValueError('Preparation output cannot replace its own original inputs')
            args.prepare_summary.write_bytes(encoded(prepared['summary']))
            args.inventory_output.write_bytes(encoded(prepared['inventory']))
            return 0  # Construction only; kind/decision never grant qualification.
        result = verify_guest_cases(specification, args.catalog.resolve().parent, expected)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, configparser.Error) as error:
        result = {'schema': 1, 'kind': 'animaltown-console-guest-verification',
                  'artifact_provenance_verified': False, 'qualification_provenance_verified': False,
                  'files': [], 'comparison': {'result': 'inconclusive', 'reason': str(error)}, 'physical_hardware': False}
    data = json.dumps(result, indent=2)+'\n'
    if args.output: args.output.write_text(data)
    else: print(data, end='')
    return 0 if result['comparison']['result'] == 'pass' else 2


if __name__ == '__main__':
    raise SystemExit(main())
