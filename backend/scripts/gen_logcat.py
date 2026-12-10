"""Generate a large synthetic ``logcat -v threadtime`` file for performance testing.

Usage: python scripts/gen_logcat.py OUT_FILE [LINES]   (default 1 000 000 lines)

The content is random but realistic in shape: many tags and processes, occasional Java
crashes, ANRs and LMK kills. It contains no real device data.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

TAGS = [
    ("ActivityManager", 800),
    ("WindowManager", 800),
    ("BluetoothAdapterService", 1100),
    ("AudioFlinger", 520),
    ("CarService", 900),
    ("NetworkMonitor", 800),
    ("Choreographer", 1420),
    ("Launcher", 1420),
    ("MediaPlayer", 1488),
    ("VHAL", 610),
    ("GnssHAL", 640),
    ("PowerHalService", 900),
]
LEVELS = "VDDDIIIIIWWE"
WORDS = [
    "state",
    "changed",
    "connect",
    "request",
    "done",
    "start",
    "stop",
    "retry",
    "timeout",
    "ok",
]


def main(out: Path, lines: int) -> None:
    rnd = random.Random(42)
    t = 8 * 3600 * 1000  # ms since midnight
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("--------- beginning of main\n")
        n = 0
        while n < lines:
            t += rnd.randint(0, 3)
            h, mi, s = t // 3600000 % 24, t // 60000 % 60, t // 1000 % 60
            ts = f"12-10 {h:02d}:{mi:02d}:{s:02d}.{t % 1000:03d}"
            r = rnd.random()
            if r < 0.0002:
                pid = rnd.randint(2000, 9000)
                block = [
                    "FATAL EXCEPTION: main",
                    f"Process: com.example.app{pid % 7}, PID: {pid}",
                    "java.lang.IllegalStateException: synthetic failure",
                    f"\tat com.example.app{pid % 7}.Worker.run(Worker.java:{pid % 50})",
                    "\tat android.os.Handler.dispatchMessage(Handler.java:106)",
                ]
                for msg in block:
                    fh.write(f"{ts}  {pid:>4}  {pid:>4} E AndroidRuntime: {msg}\n")
                n += len(block)
            elif r < 0.0003:
                pid = rnd.randint(2000, 9000)
                fh.write(
                    f"{ts}   355   355 I lowmemorykiller: Kill 'com.example.bg{pid % 9}' ({pid}), "
                    f"uid 10{pid % 100:03d}, oom_score_adj 900 to free {pid}kB rss\n"
                )
                n += 1
            else:
                tag, pid = rnd.choice(TAGS)
                words = " ".join(rnd.choices(WORDS, k=rnd.randint(3, 12)))
                level = rnd.choice(LEVELS)
                fh.write(f"{ts}  {pid:>4}  {pid + rnd.randint(0, 40):>4} {level} {tag}: {words}\n")
                n += 1


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1_000_000)
