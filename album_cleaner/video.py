"""Cut dark or blurred lead-ins and endings off video files, without re-encoding."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np

SIZE = 160
MIN_KEEP = 1.5  # seconds of usable video
MIN_CUT = 0.4  # seconds worth cutting


def tool(name, hint):
    if not shutil.which(name):
        raise SystemExit(f"{name} not found. {hint}")
    return name


def duration(path):
    ffprobe = tool("ffprobe", "Install it with: brew install ffmpeg")
    r = subprocess.run([ffprobe, "-v", "error", "-show_format", "-of", "json", str(path)],
                       capture_output=True, text=True)
    try:
        return float(json.loads(r.stdout)["format"]["duration"])
    except (ValueError, KeyError):
        raise ValueError(f"not a readable video: {path}")


def measure(path, fps):
    """Per sampled frame: bright-pixel level (99th percentile) and sharpness."""
    ffmpeg = tool("ffmpeg", "Install it with: brew install ffmpeg")
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-an", "-vf",
                          f"fps={fps},scale={SIZE}:{SIZE},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    raw = raw[:len(raw) // SIZE ** 2 * SIZE ** 2]
    frames = np.frombuffer(raw, np.uint8).reshape(-1, SIZE, SIZE).astype(np.float32)
    light = np.percentile(frames, 99, axis=(1, 2)) if len(frames) else np.array([])
    sharp = np.abs(np.diff(frames, axis=1)).mean((1, 2)) + np.abs(np.diff(frames, axis=2)).mean((1, 2))
    return light, sharp


def usable_range(light, sharp, fps):
    """Longest run of good frames as (start, end) seconds, or None if there is nothing to cut."""
    n = len(light)
    if n < 3:
        return None
    good = (light > 95) & (sharp > max(5, 0.45 * np.percentile(sharp, 85)))
    smooth = good.copy()
    smooth[1:-1] |= good[:-2] & good[2:]  # forgive a single bad frame
    best, start = (0, 0), None
    for i in range(n + 1):
        if i < n and smooth[i]:
            start = i if start is None else start
        elif start is not None:
            best, start = max(best, (i - start, start)), None
    length, first = best
    lead, tail = first / fps, (n - first - length) / fps
    if length / fps < MIN_KEEP or max(lead, tail) < MIN_CUT:
        return None
    return lead, (first + length) / fps


def suggest(path):
    total = duration(path)
    fps = 5 if total < 40 else 2
    found = usable_range(*measure(path, fps), fps)
    return total, found and (found[0], min(found[1], total))


def cut(source, start, end, folder):
    """Write a trimmed copy with avconvert, which keeps the capture date and location."""
    source, folder = Path(source), Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{source.stem}-trimmed.mov"
    if target.exists():
        raise ValueError(f"already exists: {target}")
    r = subprocess.run([tool("avconvert", "It is part of macOS."), "--source", str(source), "-o", str(target),
                        "-p", "PresetPassthrough", "--start", f"{start:.2f}", "--duration", f"{end - start:.2f}",
                        "--disableMetadataFilter"], capture_output=True, text=True)
    if r.returncode:
        raise ValueError((r.stderr + r.stdout).strip()[-300:])
    return target
