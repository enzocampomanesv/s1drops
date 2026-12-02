"""The report's OpenStreetMap base: offline it is left out, tiles are cached."""
import io

import numpy as np
from PIL import Image

from s1drops.app import basemap

BOX = (4_100_000.0, -146_000.0, 4_102_000.0, -144_500.0)


class _Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_tiles_cover_the_box_and_are_fetched_once(tmp_path, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), (242, 239, 233)).save(buf, "PNG")
    asked = []

    def fake(req, timeout):
        asked.append(req)
        return _Reply(buf.getvalue())

    monkeypatch.setattr(basemap.urllib.request, "urlopen", fake)
    img, (left, bottom, right, top) = basemap.osm(BOX, tmp_path, dark=True)
    assert left <= BOX[0] and bottom <= BOX[1] and right >= BOX[2] and top >= BOX[3]
    assert img.mean() < 70                      # darkened
    assert asked[0].get_header("User-agent")
    n = len(asked)
    assert 0 < n <= 20
    basemap.osm(BOX, tmp_path)
    assert len(asked) == n


def test_no_network_means_no_base(tmp_path, monkeypatch):
    def down(*a, **k):
        raise OSError("offline")

    monkeypatch.setattr(basemap.urllib.request, "urlopen", down)
    assert basemap.osm(BOX, tmp_path) is None


def test_a_bad_reply_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(basemap.urllib.request, "urlopen", lambda *a, **k: _Reply(b"<html>blocked</html>"))
    assert basemap.osm(BOX, tmp_path) is None
    assert not list((tmp_path / "osm").rglob("*.png")) if (tmp_path / "osm").exists() else True


def test_labels_stay_readable_when_darkened():
    out = basemap.darken(np.array([[[255, 255, 255], [40, 40, 40]]], dtype="uint8"))
    assert out[0, 0].mean() < 40 and out[0, 1].mean() > 150


def test_the_white_report_keeps_the_map_as_it_is(tmp_path, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), (242, 239, 233)).save(buf, "PNG")
    monkeypatch.setattr(basemap.urllib.request, "urlopen", lambda *a, **k: _Reply(buf.getvalue()))
    img, _ = basemap.osm(BOX, tmp_path)
    assert tuple(img[0, 0]) == (242, 239, 233)
