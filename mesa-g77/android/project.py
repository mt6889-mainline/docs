# SPDX-License-Identifier: MIT
"""Prepare a per-start Droidloom cell without modifying the installed image."""
import json
import shutil
import subprocess
from pathlib import Path

DRIVERS = Path('/usr/lib/mesa-G77/android')
CELL = Path('/etc/droidloom/cell.json')
VENDOR = Path('/usr/lib/droidloom/images/images/vendor.raw.img')
PROP = Path('/usr/lib/droidloom/current/overrides/vendor/build.prop')
RUN = Path('/run/mesa-g77-droidloom')
HW = '/vendor/lib64/hw'
LIBS = ('libgallium_dri.so', 'egl/libEGL_mesa.so', 'egl/libGLESv1_CM_mesa.so',
        'egl/libGLESv2_mesa.so')


def debugfs(command):
    return subprocess.check_output(['/usr/bin/debugfs', '-R', command, str(VENDOR)], text=True)


def prepare():
    config = RUN / 'cell.json'
    config.unlink(missing_ok=True)
    if b'oppo,cph2201' not in Path('/proc/device-tree/compatible').read_bytes().split(b'\0'):
        return 'different board'
    spec = json.loads(CELL.read_text())
    if spec.get('graphics_backend') != 'drm_dma_heap' or spec.get('vendor_image') != str(VENDOR):
        return 'different graphics backend or vendor image'
    entries = spec['android_file_overrides']
    files = {entry['target']: entry for entry in entries}
    if len(files) != len(entries) or any(k == HW or k.startswith(HW + '/') for k in files):
        return 'duplicate targets or existing HAL overrides'
    prop = files.get('/vendor/build.prop', {})
    if prop.get('source') != str(PROP):
        return 'different vendor property source'
    lines = PROP.read_text().splitlines()
    keys = [line for line in lines if line.startswith('ro.hardware.vulkan=')]
    if keys != ['ro.hardware.vulkan=freedreno']:
        return 'different Vulkan HAL selection'
    for lib in LIBS:
        entry = files.get('/vendor/lib64/' + lib)
        if not entry or not (DRIVERS / Path(lib).name).is_file():
            return 'missing Android library or override'
        entry['source'] = str(DRIVERS / Path(lib).name)

    # A directory bind hides all existing siblings. Preserve the mapper and
    # decline the override if an updated image adds any other modules.
    listing = debugfs('ls -p /lib64/hw')
    names = {line.split('/')[5] for line in listing.splitlines() if line.startswith('/')}
    if names != {'.', '..', 'mapper.minigbm.so', 'vulkan.freedreno.so'}:
        return 'different vendor HAL directory'
    hw = RUN / 'hw'
    hw.mkdir(exist_ok=True)
    mapper = hw / 'mapper.minigbm.so'
    mapper.unlink(missing_ok=True)
    debugfs(f'dump /lib64/hw/mapper.minigbm.so {mapper}')
    with mapper.open('rb') as stream:
        if stream.read(5) != b'\x7fELF\x02':
            return 'vendor mapper is not ELF64'
    mapper.chmod(0o644)
    shutil.copyfile(DRIVERS / 'vulkan.panfrost.so', hw / 'vulkan.panfrost.so')
    entries.append({'target': HW, 'source': str(hw)})
    lines[lines.index(keys[0])] = 'ro.hardware.vulkan=panfrost'
    (RUN / 'vendor.prop').write_text('\n'.join(lines) + '\n')
    prop['source'] = str(RUN / 'vendor.prop')
    # Publish only after every source has been prepared.
    staging = RUN / 'cell.new'
    staging.write_text(json.dumps(spec, indent=2) + '\n')
    staging.chmod(0o600)
    staging.replace(config)
    return None


if __name__ == '__main__':
    reason = prepare()
    if reason:
        print(f'Keeping the installed Droidloom configuration ({reason})')
