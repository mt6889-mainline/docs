#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Play a left/right tone pair on CPH2201 and measure the built-in mic in RAM."""

import array
import math
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from statistics import median

RATE = 48000
BLOCK = RATE // 4
FREQUENCIES = (988, 1480)
SINK = "alsa_output.platform-sound.HiFi__Speaker__sink"
SOURCE = "alsa_input.platform-sound.HiFi__Mic__source"


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def check_device(kind, name):
    if output("pactl", "get-default-" + kind) != name:
        sys.exit(f"Select the CPH2201 {kind} in the HiFi profile first.")
    level = output("wpctl", "get-volume", f"@DEFAULT_AUDIO_{kind.upper()}@").split()
    if len(level) != 2 or float(level[1]) <= 0:
        sys.exit(f"Unmute the {kind} first.")
    return float(level[1])


def tone_pair(volume):
    # Keep each channel below a quarter of full scale before software volume.
    peak = min(7800, 1500 / volume**3)
    wave = array.array("h")
    for block in range(12):
        channel = 0 if 2 <= block < 5 else 1 if 7 <= block < 10 else None
        if channel is None:
            wave.extend([0] * (2 * BLOCK))
            continue
        omega = 2 * math.pi * FREQUENCIES[channel] / RATE
        for frame in range(BLOCK):
            i = (block % 5 - 2) * BLOCK + frame
            fade = min(1, i / 2000, (3 * BLOCK - i - 1) / 2000)
            sample = round(peak * fade * math.sin(omega * i))
            wave.extend((0, sample) if channel else (sample, 0))
    return wave.tobytes()


def amplitude(samples, hz):
    # Goertzel power in one bin. Both tones span whole cycles per block.
    coeff = 2 * math.cos(2 * math.pi * hz / RATE)
    prev = older = 0.0
    for sample in samples:
        prev, older = sample + coeff * prev - older, prev
    return 2 * math.sqrt(prev**2 + older**2 - coeff * prev * older) / BLOCK


def measure(wave):
    args = ["pacat", "--raw", "--format=s16le", f"--rate={RATE}", "--latency-msec=50"]
    play = args + ["--playback", "--channels=2", "--device=" + SINK]
    record = args + ["--record", "--channels=1", "--device=" + SOURCE]
    readings = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        with subprocess.Popen(record, stdout=subprocess.PIPE) as mic:
            try:
                speaker = pool.submit(subprocess.run, play, input=wave, check=True, timeout=8)
                for _ in range(16):
                    samples = array.array("h", mic.stdout.read(2 * BLOCK))
                    if len(samples) != BLOCK:
                        sys.exit("The microphone stream stopped early.")
                    readings.append([amplitude(samples, hz) for hz in FREQUENCIES])
            finally:
                mic.terminate()
                try:
                    mic.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    mic.kill()
        speaker.result()
    return readings


def timeout(*_):
    raise TimeoutError("Audio server did not respond")


def main():
    if sys.argv[1:] != ["--play"]:
        sys.exit("Use --play to emit two short tones and meter the microphone for four seconds.")
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(15)
    volume = check_device("sink", SINK)
    check_device("source", SOURCE)
    if not 0.60 <= volume <= 0.85:
        sys.exit("Choose 60–85% speaker volume for this check. Keep the phone at arm’s length.")
    print("Measuring the microphone while playing the left and right channels.", flush=True)
    readings = measure(tone_pair(volume))
    ok = True
    for index, hz in enumerate(FREQUENCIES):
        start = 2 + 5 * index
        level = median(row[index] for row in readings[start:start + 3])
        noise = median(readings[i][index] for i in (1, 6, 12, 13, 14, 15))
        db = 20 * math.log10(max(0.01, level) / max(0.5, noise))
        channel = ("left", "right")[index]
        print(f"{channel} {hz} Hz, {db:.1f} dB above background in the tone bin")
        ok &= db >= 10
    if not ok:
        sys.exit("Inconclusive. Check the volume, clear both openings and repeat in a quiet room.")
    print("Both channels reached the microphone.")


if __name__ == "__main__":
    main()
