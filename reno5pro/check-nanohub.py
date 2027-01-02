#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Read 80 NanoHub RGBW sample sets and the existing inertial interfaces."""

import json
from pathlib import Path
import time

root = next(p for p in Path('/sys/bus/iio/devices').glob('iio:device*')
            if (p/'name').read_text().strip() == 'mt6885-nanohub')
labels = [(root/f'in_intensity{i}_label').read_text().strip() for i in range(4)]
assert labels == [f'tcs3701-rgbw-{i}' for i in range(4)], labels
minimum, maximum, latencies = [2**31-1]*4, [-2**31]*4, []
for count in range(80):
    start=time.monotonic()
    words=[int((root/f'in_intensity{i}_raw').read_text()) for i in range(4)]
    legacy=int((root/'in_illuminance_raw').read_text())
    elapsed=time.monotonic()-start
    assert all(-2**31 <= v < 2**31 for v in words)
    # A set slower than the 100 ms cache may straddle conversions.
    if elapsed < .08:
        assert words[0] == legacy, (words,legacy,elapsed)
    minimum=[min(a,b) for a,b in zip(minimum,words)]
    maximum=[max(a,b) for a,b in zip(maximum,words)]
    latencies.append(elapsed)
    print(json.dumps({'sample':count,'words':words,'legacy':legacy,'seconds':elapsed}),flush=True)
    time.sleep(.12)
for sensor in ('accel','anglvel','magn'):
    values=[int((root/f'in_{sensor}_{axis}_raw').read_text()) for axis in 'xyz']
    scale=float((root/f'in_{sensor}_scale').read_text())
    assert scale > 0
    print(json.dumps({'sensor':sensor,'raw':values,'scale':scale}),flush=True)
print(json.dumps({'passed':True,'samples':len(latencies),'minimum':minimum,'maximum':maximum,
                  'max_read_seconds':max(latencies),'labels':labels}),flush=True)
