"""Find near-identical photos and duplicate videos. The best item of each group is kept."""
import base64
import math

import numpy as np
from PIL import Image

PHOTO_WINDOW = 180  # seconds between neighboring shots of one scene
VIDEO_DURATION_GAP = 0.35  # seconds
VIDEO_HASH_BITS = 38  # of 256


def quality(asset, feature):
    faces = feature.get("faces") or []
    return (100 * bool(asset["favorite"]) + 50 * bool(asset["protected"])
            + feature.get("aesthetics", 0)
            + (0.8 * sum(faces) / len(faces) if faces else 0)
            + 0.12 * math.log1p(max(0, feature.get("sharpness", 0)))
            + 0.1 * math.log10(max(1, (asset["width"] or 1) * (asset["height"] or 1))))


def threshold(feature):
    """Largest feature distance that still counts as the same shot."""
    labels = feature.get("labels", {})
    if max(labels.get("fireworks", 0), labels.get("pyrotechnics", 0)) > 0.3:
        return 0  # every burst is different
    if max(labels.get("concert", 0), labels.get("performance", 0)) > 0.3:
        return 0.2
    if labels.get("people", 0) > 0.3 or feature.get("faces"):
        return 0.27  # expressions differ, so be strict
    return 0.45


def photo_groups(assets, features):
    items = []
    for d in assets:
        f = features.get(d["uuid"], {})
        if d["kind"] == 0 and not d["screenshot"] and f.get("vector"):
            v = np.frombuffer(base64.b64decode(f["vector"]), np.float32)
            items.append((d, f, v / (np.linalg.norm(v) + 1e-9)))
    items.sort(key=lambda x: x[0]["ts"])
    used, groups = set(), []
    for i, first in enumerate(items):
        if i in used:
            continue
        group = [first]
        for j in range(i + 1, min(i + 60, len(items))):
            other = items[j]
            if other[0]["ts"] - group[-1][0]["ts"] > PHOTO_WINDOW:
                break
            if j in used:
                continue
            # Compare with every member, so a slowly changing scene does not chain together.
            if all(len(g[2]) == len(other[2])
                   and np.linalg.norm(g[2] - other[2]) < min(threshold(g[1]), threshold(other[1]))
                   for g in group):
                group.append(other)
                used.add(j)
        if len(group) > 1:
            group.sort(key=lambda x: quality(x[0], x[1]), reverse=True)
            groups.append([g[0] for g in group])
    return groups


def image_hash(path):
    """256-bit difference hash, or None for an unreadable or nearly blank frame."""
    try:
        with Image.open(path) as im:
            a = np.asarray(im.convert("L").resize((17, 16), Image.LANCZOS), float)
    except OSError:
        return None
    return (a[:, 1:] > a[:, :-1]).ravel() if a.std() > 12 else None


def video_groups(assets):
    """Videos of the same length whose sampled frames all look the same."""
    videos = [(d, [image_hash(p) for p in d["previews"]]) for d in assets if d["kind"] == 1]
    # The best copy comes first and becomes the one to keep.
    videos.sort(key=lambda x: (bool(x[0]["protected"]), x[0]["size"] or 0), reverse=True)

    def same(a, b):
        if a[0]["hash"] and a[0]["hash"] == b[0]["hash"]:
            return True
        if abs((a[0]["duration"] or 0) - (b[0]["duration"] or 0)) > VIDEO_DURATION_GAP:
            return False
        pairs = list(zip(a[1], b[1]))
        return bool(pairs) and len(a[1]) == len(b[1]) and all(
            x is not None and y is not None and np.count_nonzero(x != y) <= VIDEO_HASH_BITS for x, y in pairs)

    used, groups = set(), []
    for i, best in enumerate(videos):
        if i in used:
            continue
        copies = [j for j in range(i + 1, len(videos)) if j not in used and same(best, videos[j])]
        if copies:
            used.update(copies)
            groups.append([best[0]] + [videos[j][0] for j in copies])
    return groups


def find(cfg, features):
    assets = cfg.read("assets.json")
    groups = photo_groups(assets, features) + video_groups(assets)
    result = [{"keep": g[0]["uuid"], "others": [d["uuid"] for d in g[1:]]} for g in groups]
    cfg.write("similar.json", result)
    return result
