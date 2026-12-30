#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise fingerprint staging with synthetic firmware and no credentials."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
script = root / 'phonewave/devices/cph2201/boot/add-fingerprint.py'
scratch = root / '.work/tmp'
scratch.mkdir(parents=True, exist_ok=True)
required = {
    '020f0000000000000000000000000000.drbin',
    '030c0000000000000000000000000000.drbin',
    '05060000000000000000000000000000.tabin',
    '05070000000000000000000000000000.drbin',
    '05120000000000000000000000000000.drbin',
    '05120000000000000000000000000001.drbin',
    '07061000000000000000000000000000.tlbin',
}
with tempfile.TemporaryDirectory(prefix='fingerprint-profile-', dir=scratch) as work:
    work = Path(work)
    device = work / '.work/device'
    registry = device / 'trustonic'
    registry.mkdir(parents=True)
    for name in required | {f'{i:032x}.tlbin' for i in range(1, 36)}:
        (registry / name).write_bytes(b'synthetic test fixture ' + name.encode())
    (device / 'serial').write_text('fixture-handset\n')
    (device / 'trustonic.serial').write_text('fixture-handset\n')

    def manifest():
        lines = [f'{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(work)}\n'
                 for p in sorted(registry.iterdir()) if p.is_file()]
        (device / 'trustonic.sha256').write_text(''.join(lines))

    def run(target, success):
        result = subprocess.run(['python3', str(script), str(target)],
                                env={**os.environ, 'ROOT': str(work)},
                                capture_output=True, text=True, timeout=10)
        assert (result.returncode == 0) == success, result.stdout + result.stderr

    manifest()
    target = work / 'tail'
    target.mkdir()
    (target / 'phone.conf').write_text('modem=dmail\n')
    run(target, True)
    first = (target / 'phone.conf').read_bytes()
    run(target, True)
    assert (target / 'phone.conf').read_bytes() == first
    assert first.count(b'tee=trustonic\n') == 1
    assert first.count(b'gatekeeper=trustonic\n') == 1
    assert len(list((target / 'firmware/trustonic').iterdir())) == 42
    profile = json.loads((target / 'denial/fingerprint.json').read_text())
    assert (profile['sensor'], profile['illumination_backend']) == ('goodix-g3s', 'panel_fd')
    assert (profile['panel_width'], profile['panel_height']) == (1080, 2400)
    assert (profile['x'], profile['y'], profile['width'], profile['height']) == (445, 2112, 190, 190)
    assert profile['max_duration_ms'] == 3000
    assert (target / 'systemd/system/multi-user.target.wants/g3s-resident.service').is_symlink()

    rejected = work / 'rejected'
    rejected.mkdir()
    conf = rejected / 'phone.conf'
    for conflict in ['tee=other\n', 'gatekeeper=other\n']:
        conf.write_text(conflict)
        run(rejected, False)
        assert conf.read_text() == conflict
        assert sorted(p.name for p in rejected.iterdir()) == ['phone.conf']
    conf.write_text('modem=dmail\n')
    (device / 'trustonic.serial').write_text('other-handset\n')
    run(rejected, False)
    (device / 'trustonic.serial').write_text('fixture-handset\n')
    firmware = registry / sorted(required)[0]
    original = firmware.read_bytes()
    firmware.write_bytes(original + b'tampered')
    run(rejected, False)
    firmware.write_bytes(original)
    gatekeeper = registry / '07061000000000000000000000000000.tlbin'
    gatekeeper.unlink()
    manifest()
    run(rejected, False)
    assert sorted(p.name for p in rejected.iterdir()) == ['phone.conf']
print('Fingerprint profile staging passed with synthetic firmware')
