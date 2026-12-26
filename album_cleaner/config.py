"""Settings and the local working directory."""
import json
import os
from pathlib import Path

DEFAULTS = {
    "library": "~/Pictures/Photos Library.photoslibrary",
    "root_folder": "Album Cleaner",
    # Items in these albums are never read, analyzed or uploaded.
    "exclude_albums": [],
    # Being in one of your own albums protects an item from review.
    # List albums or folders here that should not count, such as those created by apps.
    "ignore_albums": [],
    "ocr_languages": ["en-US"],
    # Screenshots showing any of this text are filed as documents.
    "document_pattern": r"receipt|invoice|order (no|number)|booking|boarding|e-?ticket|check-?in|passport|contract",
    "screenshot_days": 180,
    "short_clip_seconds": 2,
    "home": None,  # [latitude, longitude]; enables trip albums
    "home_radius_km": 50,
    "trip_min_items": 5,
    "ai": {
        "base_url": "",
        "model": "",
        "api_key_env": "ALBUM_CLEANER_API_KEY",
        "extra_body": {},
        "timeout": 180,
    },
}


class Config(dict):
    """Merged settings, plus the directory that holds intermediate files."""

    def __init__(self, values=None, workdir=".album-cleaner"):
        values = dict(values or {})
        unknown = set(values) - set(DEFAULTS)
        ai = {**DEFAULTS["ai"], **values.pop("ai", {})}
        if "api_key" in ai:
            raise SystemExit("Do not put an API key in the config file. Set the environment "
                             f"variable {ai['api_key_env']} instead.")
        unknown |= {f"ai.{k}" for k in set(ai) - set(DEFAULTS["ai"])}
        if unknown:
            raise SystemExit("Unknown settings: " + ", ".join(sorted(unknown)))
        for name in ("base_url", "model"):
            ai[name] = os.environ.get("ALBUM_CLEANER_" + name.upper()) or ai[name]
        super().__init__({**DEFAULTS, **values, "ai": ai})
        self.workdir = Path(workdir)

    @classmethod
    def load(cls, path=None, workdir=".album-cleaner"):
        file = Path(path or "config.json")
        if not file.exists():
            if path:
                raise SystemExit(f"Config file not found: {path}")
            return cls(workdir=workdir)
        return cls(json.loads(file.read_text(encoding="utf-8")), workdir)

    @property
    def library(self):
        return Path(self["library"]).expanduser()

    def path(self, name):
        self.workdir.mkdir(parents=True, exist_ok=True)
        return self.workdir / name

    def read(self, name, default=None):
        file = self.workdir / name
        if file.exists():
            return json.loads(file.read_text(encoding="utf-8"))
        if default is None:
            raise SystemExit(f"{file} is missing. Run the earlier steps first (see README).")
        return default

    def write(self, name, data):
        file = self.path(name)
        tmp = file.with_name(file.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(file)
