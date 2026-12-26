import base64
import contextlib
import datetime as dt
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from album_cleaner import ai, label, library, photos, plan, similar, trips, video
from album_cleaner.config import Config


def asset(uuid, **kw):
    return {"uuid": uuid, "ts": 0, "day": "2025-01-01", "kind": 0, "screenshot": False, "favorite": 0,
            "protected": False, "camera": True, "duration": 0, "width": 100, "height": 100, "size": 1,
            "hash": None, "lat": None, "lon": None, "place": None, "previews": [], **kw}


def feature(vector, **kw):
    return {"vector": base64.b64encode(np.array(vector, np.float32).tobytes()).decode(), **kw}


class ConfigTest(unittest.TestCase):
    def test_rejects_api_key_in_file_and_unknown_settings(self):
        for bad in ({"ai": {"api_key": "x"}}, {"tpyo": 1}, {"ai": {"tpyo": 1}}):
            with self.assertRaises(SystemExit):
                Config(bad)

    def test_environment_overrides_endpoint(self):
        with mock.patch.dict(os.environ, {"ALBUM_CLEANER_MODEL": "m"}):
            self.assertEqual(Config({"ai": {"model": "other"}})["ai"]["model"], "m")

    def test_example_is_valid(self):
        Config.load(Path(__file__).parents[1] / "config.example.json")


class LibraryTest(unittest.TestCase):
    def test_camera_needs_more_than_a_file_name(self):
        self.assertTrue(library.is_camera("com.apple.camera", None))
        self.assertTrue(library.is_camera(None, "IMG_1.JPG"))
        self.assertFalse(library.is_camera("com.example.chat", "IMG_1.JPG"))
        self.assertFalse(library.is_camera(None, "download.png"))

    def test_albums_inside_skipped_folders_do_not_count(self):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.executescript("""
            create table ZGENERICALBUM (Z_PK, ZTITLE, ZPARENTFOLDER, ZKIND, ZTRASHEDSTATE);
            insert into ZGENERICALBUM values (1, 'Album Cleaner', null, 4000, 0), (2, 'Review', 1, 4000, 0),
                (3, 'Made here', 2, 2, 0), (4, 'Mine', null, 2, 0), (5, 'Deleted', null, 2, 1);
            create table Z_30ASSETS (Z_30ALBUMS, Z_3ASSETS);
            insert into Z_30ASSETS values (3, 7), (4, 7), (3, 8), (5, 9);""")
        self.assertEqual(library.album_members(con, {"Album Cleaner"}), {7: ["Mine"]})
        self.assertIn(8, library.album_members(con, {"Album Cleaner"}, {"Made here"}))


class SimilarTest(unittest.TestCase):
    def test_groups_close_shots_and_keeps_the_best(self):
        assets = [asset("a", ts=0), asset("b", ts=5), asset("c", ts=9), asset("d", ts=9999)]
        features = {"a": feature([1, 0]), "b": feature([1, .05], aesthetics=.9),
                    "c": feature([0, 1]), "d": feature([1, 0])}
        groups = similar.photo_groups(assets, features)
        self.assertEqual([[d["uuid"] for d in g] for g in groups], [["b", "a"]])

    def test_videos_need_equal_length_and_frames(self):
        with tempfile.TemporaryDirectory() as tmp:
            rng = np.random.default_rng(0)
            for name in "xy":
                Image.fromarray(rng.integers(0, 255, (16, 17), np.uint8)).resize((170, 160)).save(f"{tmp}/{name}.png")
            x, y = [f"{tmp}/x.png"], [f"{tmp}/y.png"]
            v = [asset("small", kind=1, duration=5, size=1, previews=x),
                 asset("big", kind=1, duration=5.1, size=9, previews=x),
                 asset("long", kind=1, duration=9, previews=x), asset("other", kind=1, duration=5, previews=y)]
            self.assertEqual([[d["uuid"] for d in g] for g in similar.video_groups(v)], [["big", "small"]])


class PlanTest(unittest.TestCase):
    def make(self, assets, features=None, labels=None, groups=(), **cfg):
        result = plan.make(Config(cfg), assets, features or {}, labels or {}, list(groups), dt.date(2025, 12, 31))
        return {u: k for k, ids in result.items() for u in ids}

    def test_protected_items_and_keepers_are_never_reviewed(self):
        got = self.make([asset("fav", protected=True), asset("keep"), asset("copy"), asset("bad"),
                         asset("shot", screenshot=True, protected=True)],
                        labels={"fav": "junk", "keep": "junk", "copy": "food", "bad": "junk"},
                        groups=[{"keep": "keep", "others": ["copy", "fav"]}])
        self.assertEqual({u for u, k in got.items() if k.startswith("Review/")}, {"copy", "bad"})
        self.assertEqual(got["copy"], plan.SIMILAR)

    def test_screenshots(self):
        got = self.make([asset("old", screenshot=True), asset("new", screenshot=True, day="2025-12-01"),
                         asset("receipt", screenshot=True)], {"receipt": {"text": "Your RECEIPT"}})
        self.assertEqual(got, {"old": plan.OLD_SCREENSHOTS, "new": "Library/Screenshots",
                               "receipt": plan.DOCUMENTS})

    def test_works_without_ai_labels(self):
        dark = {"brightness": 3, "contrast": 2, "aesthetics": 0, "sharpness": 1, "labels": {}}
        got = self.make([asset("cat"), asset("dark"), asset("night")],
                        {"cat": {"labels": {"cat": .9}}, "dark": dark, "night": {**dark, "labels": {"moon": .9}}})
        self.assertEqual(got["cat"], "Library/Animals")
        self.assertEqual(got["dark"], plan.UNSURE)
        self.assertFalse(got["night"].startswith("Review/"))

    def test_trips_split_on_a_day_at_home(self):
        away, home = {"lat": 48.85, "lon": 2.35, "place": "Paris"}, {"lat": 51.5, "lon": -.12}
        assets = [asset("a", day="2025-03-01", **away), asset("nogps", day="2025-03-01"),
                  asset("b", day="2025-03-03", **away), asset("h", day="2025-03-04", **home),
                  asset("c", day="2025-03-05", **away)]
        self.assertEqual(trips.find(assets, [51.5, -.12], 50, 1),
                         {"a": "2025-03-01 Paris", "nogps": "2025-03-01 Paris", "b": "2025-03-01 Paris",
                          "c": "2025-03-05 Paris"})
        self.assertEqual(trips.find(assets, None, 50, 1), {})


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers.get("Authorization"), body))
        status, content = self.server.replies.pop(0)
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/elsewhere")
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

    def log_message(self, *args):
        pass


class LabelTest(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.server.calls, self.server.replies = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = Config({"ai": {"base_url": f"http://127.0.0.1:{self.server.server_port}/v1/", "model": "m",
                                  "extra_body": {"temperature": 0}}}, self.tmp.name)
        Image.new("RGB", (50, 80), "red").save(self.tmp.name + "/p.jpg")

    def client(self):
        with mock.patch.dict(os.environ, {"ALBUM_CLEANER_API_KEY": "test"}):
            return ai.Client(self.cfg["ai"], retries=2, backoff=0)

    def run_label(self, assets):
        self.cfg.write("assets.json", assets)
        with contextlib.redirect_stdout(io.StringIO()):
            return label.run(self.cfg, client=self.client())

    def test_retries_then_stores_only_valid_labels(self):
        self.server.replies = [(503, ""), (200, 'Sure:\n```json\n{"1": "Food", "2": "nonsense"}\n```')]
        photo = [self.tmp.name + "/p.jpg"]
        result = self.run_label([asset("a", previews=photo), asset("b", previews=photo),
                                 asset("s", previews=photo, screenshot=True), asset("none")])
        self.assertEqual(result, (1, 0))
        self.assertEqual(self.cfg.read("labels.json"), {"a": "food"})
        path, auth, body = self.server.calls[-1]
        self.assertEqual((path, auth, body["model"], body["temperature"]),
                         ("/v1/chat/completions", "Bearer test", "m", 0))
        self.assertTrue(body["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_client_errors_and_redirects_are_not_followed(self):
        for status in (401, 302):
            self.server.replies = [(status, "")]
            self.server.calls.clear()
            with self.assertRaises(ai.AIError):
                self.client().ask("hi", b"")
            self.assertEqual(len(self.server.calls), 1)


class PhotosTest(unittest.TestCase):
    def test_apply_batches_and_skips_existing(self):
        ids = [str(i) for i in range(120)]
        album, calls = {"0"}, []

        def call(path, new=()):
            calls.append((path, len(new)))
            album.update(new)
            return set(album)

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(photos.apply(Config(), {"Review/X": ids}, call), {})
        self.assertEqual(calls, [(["Album Cleaner", "Review", "X"], n) for n in (0, 50, 50, 19)])


class VideoTest(unittest.TestCase):
    def test_usable_range(self):
        light = np.array([10.] * 5 + [200] * 20 + [10] * 5)
        sharp = np.array([1.] * 5 + [20] * 20 + [1] * 5)
        self.assertEqual(video.usable_range(light, sharp, 5), (1, 5))
        self.assertIsNone(video.usable_range(light[5:25], sharp[5:25], 5))
        self.assertIsNone(video.usable_range(light * 0, sharp, 5))


if __name__ == "__main__":
    unittest.main()
