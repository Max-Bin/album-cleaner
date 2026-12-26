"""Read-only access to the Photos library: metadata and local preview files."""
import collections
import datetime as dt
import plistlib
import re
import sqlite3
import urllib.parse

APPLE_EPOCH = 978307200  # 2001-01-01 in Unix time
SCREEN_RECORDING = 103
ALBUM, FOLDER = 2, 4000
COPIED = (None, "com.apple.sharingd")  # imported from a card or computer, or AirDropped
CAMERA_NAME = re.compile(r"(_?DSC|IMG_|DJI|GOPR|GX|GH|MVI|P\d{7})", re.I)

ASSETS = """
select a.Z_PK pk, a.ZUUID uuid, a.ZDATECREATED + {epoch} ts, a.ZLATITUDE lat, a.ZLONGITUDE lon,
       a.ZKIND kind, a.ZKINDSUBTYPE subtype, a.ZISDETECTEDSCREENSHOT screenshot, a.ZFAVORITE favorite,
       a.ZADJUSTMENTSSTATE edited, a.ZDURATION duration, a.ZWIDTH width, a.ZHEIGHT height,
       x.ZTIMEZONEOFFSET tz, x.ZIMPORTEDBYBUNDLEIDENTIFIER source, x.ZORIGINALFILENAME name,
       x.ZORIGINALFILESIZE size, x.ZORIGINALSTABLEHASH hash, x.ZREVERSELOCATIONDATA place
from ZASSET a join ZADDITIONALASSETATTRIBUTES x on x.ZASSET = a.Z_PK
where a.ZTRASHEDSTATE = 0 and a.ZHIDDEN = 0 and a.ZVISIBILITYSTATE = 0
order by a.ZDATECREATED
"""


def connect(library):
    db = library / "database" / "Photos.sqlite"
    try:
        con = sqlite3.connect("file:" + urllib.parse.quote(str(db)) + "?mode=ro", uri=True)
        con.execute("select 1 from ZASSET limit 1")
    except sqlite3.Error as e:
        raise SystemExit(f"Cannot read {db}: {e}\nGive your terminal Full Disk Access in "
                         "System Settings > Privacy & Security, then try again.")
    con.row_factory = sqlite3.Row
    return con


def album_members(con, skip_folders, always=()):
    """Map asset key -> album titles, except albums inside `skip_folders` that are not in `always`."""
    # The numbers in the join table's name differ between macOS versions.
    for (table,) in con.execute("select name from sqlite_master where type='table'").fetchall():
        if re.fullmatch(r"Z_\d+ASSETS", table):
            cols = [r["name"] for r in con.execute(f"pragma table_info({table})")]
            album = next((c for c in cols if re.fullmatch(r"Z_\d+ALBUMS", c)), None)
            asset = next((c for c in cols if re.fullmatch(r"Z_\d+ASSETS", c)), None)
            if album and asset:
                break
    else:
        raise SystemExit("This Photos library version is not supported: album table not found.")
    nodes = {r["Z_PK"]: r for r in con.execute(
        "select Z_PK, ZTITLE, ZPARENTFOLDER, ZKIND, ZTRASHEDSTATE from ZGENERICALBUM")}

    def skipped(key):
        while key in nodes:
            if nodes[key]["ZKIND"] == FOLDER and nodes[key]["ZTITLE"] in skip_folders:
                return True
            key = nodes[key]["ZPARENTFOLDER"]
        return False

    keep = {k for k, r in nodes.items()
            if r["ZKIND"] == ALBUM and not r["ZTRASHEDSTATE"] and (r["ZTITLE"] in always or not skipped(k))}
    members = collections.defaultdict(list)
    for r in con.execute(f"select {asset} asset, {album} album from {table}"):
        if r["album"] in keep:
            members[r["asset"]].append(nodes[r["album"]]["ZTITLE"] or "")
    return members


def is_camera(source, name):
    """True if a camera took it. Apps also save files as IMG_1234, so the name alone is not enough."""
    return (source or "").startswith("com.apple.camera") or source in COPIED and bool(CAMERA_NAME.match(name or ""))


def place_name(blob):
    """City (or the closest thing to it) from the place data that Photos stored."""
    try:
        objects = plistlib.loads(blob)["$objects"]

        def get(ref):
            return objects[ref.data] if isinstance(ref, plistlib.UID) else ref

        address = get(objects[1]["postalAddress"])
        for key in ("_city", "_subAdministrativeArea", "_state", "_country"):
            value = get(address.get(key, ""))
            if isinstance(value, str) and value and value != "$null":
                return value
    except Exception:  # undocumented format: a missing name is fine
        pass
    return None


def preview_files(library):
    files = collections.defaultdict(list)
    for sub in ("resources/derivatives", "originals"):
        for p in (library / sub).rglob("*"):
            if len(p.name) >= 36 and p.suffix.lower() in (".jpeg", ".jpg", ".heic", ".png"):
                files[p.name[:36].upper()].append((p.stat().st_size, str(p)))
    return files


def pick_previews(files, kind):
    """One small but usable image for a photo; up to four frames for a video."""
    files = sorted(files)
    if not files:
        return []
    if kind == 1:
        frames = sorted(p for _, p in files if "_cvt_" in p)
        if len(frames) > 4:
            frames = [frames[i * (len(frames) - 1) // 3] for i in range(4)]
        return frames or [files[-1][1]]
    return [next((p for size, p in files if size > 25000), files[-1][1])]


def scan(cfg):
    con = connect(cfg.library)
    excluded, ignored = set(cfg["exclude_albums"]), set(cfg["ignore_albums"])
    albums = album_members(con, ignored | {cfg["root_folder"]}, excluded)
    files = preview_files(cfg.library)
    assets = []
    for row in con.execute(ASSETS.format(epoch=APPLE_EPOCH)):
        d = dict(row)
        titles = albums.get(d.pop("pk"), [])
        if excluded & set(titles):
            continue
        place = d.pop("place")
        d["place"] = place_name(place) if place else None
        if d["lat"] is not None and d["lat"] <= -180:  # Photos stores -180 for "no location"
            d["lat"] = d["lon"] = None
        offset = d["tz"]
        if offset is None:
            offset = dt.datetime.fromtimestamp(d["ts"]).astimezone().utcoffset().total_seconds()
        d["day"] = (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=d["ts"] + offset)).strftime("%Y-%m-%d")
        d["screenshot"] = bool(d["screenshot"]) or d["subtype"] == SCREEN_RECORDING
        d["camera"] = not d["screenshot"] and is_camera(d["source"], d["name"])
        # Items you favorited, edited or filed yourself are never suggested for removal.
        d["protected"] = bool(d["favorite"] or d["edited"] or set(titles) - ignored)
        d["previews"] = pick_previews(files.get(d["uuid"].upper(), []), d["kind"])
        assets.append(d)
    cfg.write("assets.json", assets)
    return assets
