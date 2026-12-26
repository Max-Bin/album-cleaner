"""Combine metadata, on-device results and AI labels into {album path: [asset ids]}."""
import collections
import datetime as dt
import re

from . import trips

SIMILAR = "Review/Similar or Duplicate"
JUNK = "Review/Blurry, Dark or Accidental"
OLD_SCREENSHOTS = "Review/Old Screenshots"
SAVED = "Review/Saved from the Web"
OUTDATED = "Review/Probably Outdated"
SHORT = "Review/Very Short Clips"
UNSURE = "Review/Not Sure"
DOCUMENTS = "Library/Documents"

ALBUMS = {
    "people": "Library/People", "food": "Library/Food", "scenery": "Library/Scenery",
    "plants": "Library/Plants", "animals": "Library/Animals", "transport": "Library/Transport",
    "event": "Library/Events", "things": "Library/Things", "home": "Library/Home",
    "work": "Library/Work", "document": DOCUMENTS, "saved": "Library/Saved Images",
    "other": "Library/Other",
}
# On-device Vision labels, used where there is no AI label: (label, confidence, identifiers)
LOCAL = [
    ("event", 0.4, "concert performance singer fireworks pyrotechnics parade festival"),
    ("animals", 0.5, "cat dog mammal bird fish animal"),
    ("food", 0.35, "food drink dessert plate bowl"),
    ("transport", 0.45, "aircraft airplane train airport train_station railroad"),
    ("people", 0.5, "people adult child baby"),
    ("document", 0.7, "document receipt ticket printed_page handwriting"),
    ("plants", 0.55, "flower blossom foliage plant tree"),
    ("scenery", 0.4, "outdoor sky land water_body street cityscape building night_sky"),
    ("things", 0.3, "container clothing toy consumer_electronics machine furniture"),
]
NIGHT = "night_sky fireworks pyrotechnics moon star concert performance"


def seen(feature, minimum, identifiers):
    labels = feature.get("labels", {})
    return any(labels.get(name, 0) >= minimum for name in identifiers.split())


def local_label(feature):
    if feature.get("faces"):
        return "people"
    return next((label for label, minimum, names in LOCAL if seen(feature, minimum, names)), "other")


def looks_bad(asset, feature):
    """Conservative check for photos: nearly black, or both ugly and blurred."""
    if asset["kind"] != 0 or "brightness" not in feature or seen(feature, 0.3, NIGHT):
        return False
    return (feature["brightness"] < 14 and feature["contrast"] < 14
            or feature["aesthetics"] < -0.35 and feature["sharpness"] < 60)


def review_album(asset, feature, label, duplicate, cfg):
    """Album for an item that may not be worth keeping, or None."""
    if duplicate:
        return SIMILAR
    if label == "junk":
        return JUNK
    if label == "outdated":
        return OUTDATED
    if label == "saved" and not asset["camera"]:
        return SAVED
    if asset["kind"] == 1 and (asset["duration"] or 0) < cfg["short_clip_seconds"]:
        return SHORT
    if label == "unsure" or label is None and looks_bad(asset, feature):
        return UNSURE
    return None


def make(cfg, assets, features, labels, groups, today=None):
    today = today or dt.date.today()
    cutoff = (today - dt.timedelta(days=cfg["screenshot_days"])).isoformat()
    duplicates = {u for g in groups for u in g["others"]}
    keepers = {g["keep"] for g in groups}
    trip_of = trips.find(assets, cfg["home"], cfg["home_radius_km"], cfg["trip_min_items"])
    plan = collections.defaultdict(list)
    for d in assets:
        uuid, feature = d["uuid"], features.get(d["uuid"], {})
        safe = d["protected"] or uuid in keepers
        if d["screenshot"]:
            if re.search(cfg["document_pattern"], feature.get("text", ""), re.I):
                album = DOCUMENTS
            elif d["day"] < cutoff and not safe:
                album = OLD_SCREENSHOTS
            else:
                album = "Library/Screenshots"
        else:
            label = labels.get(uuid)
            album = None if safe else review_album(d, feature, label, uuid in duplicates, cfg)
            if not album and uuid in trip_of:
                album = "Trips/" + trip_of[uuid]
            if not album:
                album = ALBUMS.get(label) or ALBUMS[local_label(feature)]
        plan[album].append(uuid)
    return dict(sorted(plan.items()))
