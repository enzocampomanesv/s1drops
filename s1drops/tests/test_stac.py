"""Scene search: assets of newer scenes stay loadable."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pystac
from odc.stac import parse_item

from s1drops.cube.stac import search_items

COG = "image/tiff; application=geotiff; profile=cloud-optimized"


def _item(vh_roles):
    it = pystac.Item("s1", None, [36, -2, 37, -1], datetime(2026, 11, 23, tzinfo=timezone.utc),
                     {"sat:orbit_state": "ascending", "sat:relative_orbit": 57})
    it.geometry = {"type": "Polygon", "coordinates": [[[36, -2], [37, -2], [37, -1], [36, -1], [36, -2]]]}
    it.add_asset("vv", pystac.Asset("https://x/vv.tiff", media_type=COG, roles=["data"]))
    it.add_asset("vh", pystac.Asset("https://x/vh.tiff", media_type=COG, roles=vh_roles))
    return it


def _search(item):
    cat = SimpleNamespace(search=lambda **k: SimpleNamespace(items=lambda: iter([item])))
    return search_items((36, -2, 37, -1), "2026-10-02", "2026-11-28", catalog=cat)


def test_vh_tagged_as_an_overview_can_still_be_loaded():
    item = _item(["data", "overview"])
    assert ("vh", 1) not in parse_item(item).bands      # why the monthly update failed
    meta = _search(_item(["data", "overview"]))[0]
    assert meta.pols == ("vv", "vh")
    assert {("vv", 1), ("vh", 1)} <= set(parse_item(meta.item).bands)


def test_other_assets_keep_their_roles():
    item = _item(["data"])
    item.add_asset("rendered_preview", pystac.Asset("https://x/p.png", media_type="image/png", roles=["overview"]))
    assert _search(item)[0].item.assets["rendered_preview"].roles == ["overview"]
