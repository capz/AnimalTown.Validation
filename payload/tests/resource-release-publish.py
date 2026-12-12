"""Run the actual public publisher against disposable owned Git/build fixtures.

These are failure-boundary checks, not a successful full-pair qualification.
The actual publisher and pinned verifier execute. A recording synthetic pair or
missing Docker capability must stop before even the first mock GitHub request.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
parser = argparse.ArgumentParser(add_help=False)
parser.add_argument('--source-root', type=Path, default=ROOT)
options, remaining = parser.parse_known_args()
sys.argv = [sys.argv[0], *remaining]
SOURCE = options.source_root.resolve()

import importlib.util
spec = importlib.util.spec_from_file_location('publisher_guard_fixture', ROOT / 'tests/resource-release.py')
F = importlib.util.module_from_spec(spec)
spec.loader.exec_module(F)


ASSERT_OWNED_PREFLIGHT_STOPPED = rb'''
function Assert-OwnedPreflightStopped([int]$OwnedId){
    if($IsLinux){
        # Observe procfs directly instead of checking HasExited before the read.
        try{
            $stat=Get-Content -LiteralPath "/proc/$OwnedId/stat" -Raw -ErrorAction Stop
            if($stat -match '^\d+ \(.*\) Z '){return}
            throw 'Owned preflight process survived pipeline cancellation'
        }catch [System.Management.Automation.ItemNotFoundException]{
            # Reaped during observation, or the stat entry is unavailable.
            # Only accept a missing entry when a fresh check confirms exit.
        }
    }
    $owned=Get-Process -Id $OwnedId -ErrorAction SilentlyContinue
    if($owned -and !$owned.HasExited){throw 'Owned preflight process survived pipeline cancellation'}
}
'''


@unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux process states')
class LinuxPreflightStateChecks(unittest.TestCase):
    def test_running_zombie_and_reaped_children(self):
        with tempfile.TemporaryDirectory() as root:
            script = Path(root) / 'preflight-state.ps1'
            F.write(script, b'''param([int]$OwnedId)
$ErrorActionPreference='Stop'
''' + ASSERT_OWNED_PREFLIGHT_STOPPED + b'Assert-OwnedPreflightStopped $OwnedId\n')
            def inspect(pid):
                return subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-File', str(script), str(pid)],
                                      capture_output=True, timeout=10)
            with subprocess.Popen([sys.executable, '-c', 'input()'], stdin=subprocess.PIPE) as child:
                running = inspect(child.pid)
                self.assertNotEqual(running.returncode, 0)
                self.assertIn(b'Owned preflight process survived pipeline cancellation', running.stderr)
                child.stdin.write(b'\n')
                child.stdin.flush()
                deadline = time.monotonic() + 5
                while os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is None:
                    self.assertLess(time.monotonic(), deadline, 'child did not exit')
                    time.sleep(0.01)
                zombie = inspect(child.pid)
                self.assertEqual(zombie.returncode, 0, zombie.stderr)
                self.assertEqual(child.wait(timeout=5), 0)
                reaped = inspect(child.pid)
                self.assertEqual(reaped.returncode, 0, reaped.stderr)


class PublisherChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        def setup(source, harn, baseline):
            # The disposable owning source commits the actual bootstrap, not a
            # substitute verifier or receipt. Its installed payload stays ignored.
            for name in ('restore-validation.ps1', 'invoke-resource-guard.ps1'):
                F.write(source / 'tools' / name, (SOURCE / 'tools' / name).read_bytes())
                F.git(source, 'add', '-f', 'tools/' + name)
            config = json.loads((SOURCE / 'version.json').read_bytes())
            config['baseCommit'] = baseline
            config['requestSummaries'] = []
            F.write(source / 'version.json', config)
            F.write(source / '.github/workflows/releases.yml',
                    ('jobs:\n  online:\n    uses: capz/AnimalTown.Validation/.github/workflows/online.yml@' + harn + '\n').encode())
        def version(source, main):
            script = source / 'out/own-version.ps1'
            F.write(script, b'''param([string]$VersionScript,[string]$Root,[string]$Main)
$ErrorActionPreference='Stop'
. $VersionScript
$identity=Get-BuildVersion $Root -MainRef $Main -BuildKind branch -MergedPullRequests @()
$config=Invoke-VersionGit $Root @('show',($Main+':version.json'))
$hash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($config)))
$cache=@{schema=1;mainCommit=$Main;configHash=$hash;merges=@()}
[IO.File]::WriteAllText((Join-Path $Root 'out/version-context.json'),($cache|ConvertTo-Json -Depth 6)+"`n")
$identity|ConvertTo-Json -Depth 12
''')
            result = subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-File', str(script), '-VersionScript',
                                     str(SOURCE / 'tools/version.ps1'), '-Root', str(source), '-Main', main],
                                    capture_output=True, check=True, timeout=30)
            self.history = (source / 'out/version-context.json').read_bytes()
            return json.loads(result.stdout)
        self.f = F.ReleaseFixture(self.root, setup_source=setup, make_version=version)
        # Preserve the actual owning version resolver's cache, not the generic
        # library fixture's deliberately synthetic context.
        F.write(self.f.source / 'out/version-context.json', self.history)
        F.write(self.f.source / 'out/validation-plan.json',
                {'schema': 4, 'commit': self.f.expected['source'], 'emulator': []})
        self.gh_log = self.root / 'github-calls.log'
        self.gh = self.root / 'mock-gh.ps1'
        F.write(self.gh, b'''[IO.File]::AppendAllText($env:GUARD_GH_LOG,($args -join '|')+"`n")
throw 'The publisher reached GitHub before real resource acceptance'
''')

    def tearDown(self):
        self.temporary.cleanup()

    def invoke(self, mode=(), inputs=True, seconds=60, binding=None, guests=True):
        f = self.f
        command = ['pwsh', '-NoLogo', '-NoProfile', '-File', str(SOURCE / 'tools/publish-release.ps1'),
                   '-Root', str(f.source), '-Gh', str(self.gh), '-ResourceMainCommit', f.expected['main'],
                   '-ResourceVerifierSeconds', str(seconds),
                   '-ResourceVerifierImage', 'sha256:' + '7' * 64, *mode]
        if inputs:
            command += ['-ResourceInputs', str(f.inputs)]
        if guests:
            command += ['-GuestInputs', str(f.guest_inputs)]
        if binding:
            command += ['-ResourcePublicationBinding', binding]
        environment = dict(os.environ, ANIMALTOWN_VERSION_BUILD_KIND='branch', GUARD_GH_LOG=str(self.gh_log))
        result = subprocess.run(command, env=environment, capture_output=True, timeout=90)
        text = (result.stdout + result.stderr).decode(errors='replace')
        self.assertNotEqual(result.returncode, 0, text)
        self.assertFalse(self.gh_log.exists(), text)
        return text

    def rejected_code_preflight(self):
        result = subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-File',
                                 str(SOURCE / 'tools/invoke-resource-guard.ps1'),
                                 '-Root', str(self.f.source), '-VerifyOnly'], capture_output=True, timeout=30)
        text = (result.stdout + result.stderr).decode(errors='replace')
        self.assertNotEqual(result.returncode, 0, text)
        self.assertFalse(self.gh_log.exists(), text)
        return text

    def test_manual_package_publish_and_default_reject_unbound_live_graph(self):
        for mode in (('-PackageOnly',), ('-PublishOnly',), ()):
            with self.subTest(mode=mode):
                text = self.invoke(mode)
                self.assertIn('Supply immutable resource evidence', text)

    def test_missing_full_graph_or_explicit_budget_has_no_github_operation(self):
        self.assertIn('Guest preparation requires the same explicit full resource build graph',
                      self.invoke(('-PublishOnly',), inputs=False))
        self.assertIn('measured verification deadline', self.invoke(('-PublishOnly',), seconds=0))

    def test_public_entry_requires_guests_before_any_verifier_or_github_operation(self):
        for mode in (('-PackageOnly',), ('-PublishOnly',), ()):
            with self.subTest(mode=mode):
                self.assertIn('Supply the explicit six-case console guest catalog',
                              self.invoke(mode, binding='out/declared-but-unrestored.json', guests=False))

    def test_changed_prepared_asset_and_stale_version_fail_before_github(self):
        path = self.f.package / 'release-files/release-notes.md'
        original = path.read_bytes()
        F.write(path, b'changed notes')
        self.assertIn('Prepared release asset changed', self.invoke(('-PublishOnly',)))
        F.write(path, original)
        version = dict(self.f.version, mainCommit='f' * 40)
        F.write(self.f.source / 'out/version.json', version)
        self.assertIn('Built version metadata differs', self.invoke(('-PublishOnly',)))

    def test_modified_installed_module_cannot_reach_verifier_or_github(self):
        path = self.f.source / 'tools/resource_provenance.py'
        F.write(path, path.read_bytes() + b'\n# modified installed verifier\n')
        self.assertIn('Installed validation file changed or is missing', self.rejected_code_preflight())
        self.assertIn('Actual pinned resource guard refused the operation or is unavailable',
                      self.invoke(('-PublishOnly',), binding='out/declared-but-unrestored.json'))

    def test_untracked_python_shadow_is_rejected_before_helper_execution(self):
        path = self.f.harness / 'payload/tools/json.py'
        F.write(path, b'This undeclared file must never be imported.\n')
        self.assertIn('The pinned validation checkout has local changes', self.rejected_code_preflight())
        self.assertIn('Actual pinned resource guard refused the operation or is unavailable',
                      self.invoke(('-PublishOnly',), binding='out/declared-but-unrestored.json'))

    def test_existing_release_and_feed_restore_cannot_bypass_initial_acceptance(self):
        # The mock would advertise an already-published release if reached.
        # The actual public entry must still perform fresh strict verification
        # before querying it or taking any early-return/feed-restoration path.
        F.write(self.gh, b'''[IO.File]::AppendAllText($env:GUARD_GH_LOG,($args -join '|')+"`n")
'{"isDraft":false,"targetCommitish":"published","assets":[]}'
''')
        self.assertIn('Actual pinned resource guard refused the operation or is unavailable',
                      self.invoke(('-PublishOnly',), binding='out/declared-but-unrestored.json'))

    def test_actual_guest_preparation_block_is_optional_and_copies_only_original_previews(self):
        # Execute the actual preparation block through the real source-owned
        # bootstrap. This component positive cannot authorize publication; the
        # same synthetic original graph must still fail the actual strict CLI.
        f = self.f
        f.guests.add_preview_records()
        f.guest_summary.unlink()
        script = self.root / 'guest-preparation.ps1'
        F.write(script, b'''param($Root,$Wrapper,$Publisher,$Main,$Resource,$Guest,$Reports)
$ErrorActionPreference='Stop'
function Invoke-ResourceGuard([string[]]$Arguments){& $Wrapper -Root $Root -GuardArguments $Arguments}
$ResourceMainCommit=$Main;$ResourceInputs=$Resource;$GuestInputs=$Guest;$reports=$Reports
$tokens=$null;$errors=$null
$ast=[Management.Automation.Language.Parser]::ParseFile($Publisher,[ref]$tokens,[ref]$errors)
if($errors.Count){throw 'Owning publisher did not parse'}
$blocks=@($ast.FindAll({param($node) $node -is [Management.Automation.Language.IfStatementAst] -and
    $node.Clauses[0].Item1.Extent.Text -ceq '$GuestInputs'},$true))
if($blocks.Count -ne 1){throw 'Expected one explicit optional guest preparation block'}
& ([scriptblock]::Create($blocks[0].Extent.Text))
''')
        command = ['pwsh', '-NoLogo', '-NoProfile', '-File', str(script), '-Root', str(f.source),
                   '-Publisher', str(SOURCE / 'tools/publish-release.ps1'), '-Main', f.expected['main'],
                   '-Resource', str(f.inputs), '-Reports', str(f.summary.parents[2])]
        # No catalog means no helper invocation or guest output, even when the
        # deliberately absent wrapper could not execute.
        result = subprocess.run([*command, '-Wrapper', str(self.root / 'absent.ps1')],
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors='replace'))
        self.assertFalse(f.guest_summary.exists())
        result = subprocess.run([*command, '-Wrapper', str(SOURCE / 'tools/invoke-resource-guard.ps1'),
                                 '-Guest', str(f.guest_inputs)], capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors='replace'))
        summary = json.loads(f.guest_summary.read_bytes())
        self.assertEqual(summary['qualification_decision'], 'not-evaluated')
        self.assertFalse(summary['physical_hardware'])
        guest_expected = dict(f.expected, harness_manifest_sha256=F.R.sha(f.harness / 'payload.json'))
        guest = F.R.guest_graph(f.source, guest_expected, f.version, f.guest_inputs)
        plan = F.R.guest_preview_plan(guest)
        self.assertEqual(len(plan), 50)
        self.assertEqual(sum(name.endswith('.png') for name in plan), 32)
        for name, (original, ref) in plan.items():
            output = f.guest_summary.parent / name
            self.assertEqual(output.read_bytes(), original.read_bytes())
            self.assertEqual(F.R.sha(output), ref['sha256'])
        command = ['python3', '-B', str(ROOT / 'tools/verify-online-guests.py'), str(f.guest_inputs),
                   '--expected-source', f.expected['source'], '--expected-main', f.expected['main'],
                   '--expected-harness', f.expected['harness'], '--expected-harness-manifest-sha256',
                   F.R.sha(f.harness / 'payload.json'), '--expected-camera-fov', '53.54']
        refused = subprocess.run(command, capture_output=True, timeout=30)
        self.assertEqual(refused.returncode, 2, refused.stderr.decode(errors='replace'))
        self.assertFalse(json.loads(refused.stdout)['qualification_provenance_verified'])
        self.assertFalse(self.gh_log.exists())

    def test_missing_offline_history_does_not_query_github(self):
        (self.f.source / 'out/version-context.json').unlink()
        self.assertIn('Freeze version history', self.invoke(('-PublishOnly',)))

    def blocked_preflight(self):
        # A committed fixture module deliberately blocks before its first graph
        # read. The source-owned process deadline must interrupt that actual
        # process, rather than notice an elapsed budget after it finally returns.
        f = self.f
        path = f.harness / 'payload/tools/resource_release.py'
        data = path.read_bytes().replace(b'import argparse',
            b'import os,pathlib,time; pathlib.Path(os.environ["GUARD_PREFLIGHT_MARKER"]).write_text(str(os.getpid())); time.sleep(30)\nimport argparse', 1)
        self.assertNotEqual(data, path.read_bytes())
        F.write(path, data)
        manifest = json.loads((f.harness / 'payload.json').read_bytes())
        for row in manifest['files']:
            if row['path'] == 'tools/resource_release.py':
                row['sha256'] = F.R.sha(path)
        F.write(f.harness / 'payload.json', manifest)
        revision = F.commit(f.harness)
        F.write(f.source / 'validation.lock.json', {'schema': 1, 'repository': 'capz/AnimalTown.Validation', 'commit': revision})
        F.write(f.source / '.github/workflows/releases.yml',
                ('jobs:\n  online:\n    uses: capz/AnimalTown.Validation/.github/workflows/online.yml@' + revision + '\n').encode())
        F.commit(f.source)
        subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-File', str(f.harness / 'Install-Validation.ps1'),
                        '-SourceRoot', str(f.source)], capture_output=True, check=True, timeout=30)
        return f

    def test_total_deadline_interrupts_real_blocked_preflight_before_github(self):
        f = self.blocked_preflight()
        # PowerShell's native -File array binding is intentionally avoided in
        # actual consumer calls. Use its same array invocation here as well.
        script = self.root / 'deadline.ps1'
        F.write(script, b'''param($Wrapper,$Root)
& $Wrapper -Root $Root -GuardArguments @('verify','--maximum-verification-seconds','5')
''')
        began = time.monotonic()
        marker = self.root / 'preflight-entered.txt'
        result = subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-File', str(script),
                                 '-Wrapper', str(SOURCE / 'tools/invoke-resource-guard.ps1'), '-Root', str(f.source)],
                                env=dict(os.environ, GUARD_PREFLIGHT_MARKER=str(marker)), capture_output=True, timeout=25)
        self.assertNotEqual(result.returncode, 0)
        self.assertGreater(int(marker.read_text()), 0)
        self.assertLess(time.monotonic() - began, 24)
        self.assertIn(b'Total resource verifier deadline elapsed', result.stderr)
        self.assertFalse(self.gh_log.exists())

    def test_pipeline_stop_cleans_its_real_owned_preflight_process(self):
        f = self.blocked_preflight()
        script = self.root / 'cancel.ps1'
        F.write(script, b'''param($Wrapper,$Root,$Marker)
$ErrorActionPreference='Stop'
$env:GUARD_PREFLIGHT_MARKER=$Marker
''' + ASSERT_OWNED_PREFLIGHT_STOPPED + b'''
$pipeline=[PowerShell]::Create()
try{
    [void]$pipeline.AddCommand($Wrapper).AddParameter('Root',$Root).AddParameter('GuardArguments',@('verify','--maximum-verification-seconds','30'))
    $running=$pipeline.BeginInvoke()
    $clock=[Diagnostics.Stopwatch]::StartNew()
    while(!(Test-Path -LiteralPath $Marker) -and $clock.Elapsed.TotalSeconds -lt 12){Start-Sleep -Milliseconds 50}
    if(!(Test-Path -LiteralPath $Marker)){throw 'Actual owned preflight never started'}
    $ownedId=[int](Get-Content -LiteralPath $Marker)
    $stopping=$pipeline.BeginStop($null,$null)
    if(!$stopping.AsyncWaitHandle.WaitOne(15000)){throw 'Pipeline cancellation failed to finish bounded cleanup'}
    $pipeline.EndStop($stopping)
    try{$null=$pipeline.EndInvoke($running)}catch{}
    Assert-OwnedPreflightStopped $ownedId
}finally{$pipeline.Dispose()}
''')
        result = subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-File', str(script),
                                 '-Wrapper', str(SOURCE / 'tools/invoke-resource-guard.ps1'), '-Root', str(f.source),
                                 '-Marker', str(self.root / 'cancel-marker.txt')], capture_output=True, timeout=35)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors='replace'))
        self.assertFalse(self.gh_log.exists())

    def test_successful_nonqualifying_owned_child_returns_only_its_result(self):
        # Exercise the actual transport operation across the SAME owned child
        # boundary. Its preflight emits information output, which must never
        # become part of the returned path. This is not qualification success.
        f = self.f
        image = self.root / 'image.tar'
        F.write(image, b'Explicit synthetic image transport, not a loaded verifier')
        bundle = self.root / 'bundle'
        F.R.export_publication(f.source, f.harness, f.expected['main'], f.inputs, f.receipt,
                               image, 'sha256:' + '7' * 64, bundle, f.guest_inputs)
        archive = self.root / 'producer.zip'
        with zipfile.ZipFile(archive, 'w') as stream:
            for path in sorted(bundle.rglob('*')):
                if path.is_file():
                    stream.write(path, path.relative_to(bundle).as_posix())
        destination = self.root / 'quarantine'
        script = self.root / 'child-result.ps1'
        F.write(script, b'''param($Wrapper,$Root,$Archive,$Digest,$Destination)
$result=@(& $Wrapper -Root $Root -MaximumSeconds 30 -GuardArguments @('unpack','--archive',$Archive,
    '--expected-archive-sha256',$Digest,'--bundle-root',$Destination,'--maximum-extracted-bytes','100000000'))
if($result.Count -ne 1 -or $result[0] -cne $Destination){throw 'Diagnostic output corrupted the child result'}
[Console]::WriteLine($result[0])
''')
        result = subprocess.run(['pwsh', '-NoLogo', '-NoProfile', '-File', str(script),
                                 '-Wrapper', str(SOURCE / 'tools/invoke-resource-guard.ps1'), '-Root', str(f.source),
                                 '-Archive', str(archive), '-Digest', F.R.sha(archive), '-Destination', str(destination)],
                                capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors='replace'))
        self.assertEqual(result.stdout.decode().strip(), str(destination))
        self.assertEqual((destination / 'publication-context.json').read_bytes(), (bundle / 'publication-context.json').read_bytes())
        self.assertFalse(self.gh_log.exists())


if __name__ == '__main__':
    if not (SOURCE / 'tools/publish-release.ps1').is_file():
        raise SystemExit('Run this coupled check against the owning source with --source-root')
    unittest.main(verbosity=2)
