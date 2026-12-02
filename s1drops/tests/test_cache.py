import numpy as np
import pandas as pd
import xarray as xr

from s1drops.cube.build import assemble_tracks, tag_track
from s1drops.cube.cache import cache_key, read_cube, write_cube


def _fake_track(times, ny=4, nx=5):
    """A minimal loaded-track Dataset: vv/vh on (time, y, x)."""
    t = pd.to_datetime(times)
    shape = (len(t), ny, nx)
    rng = np.random.default_rng(0)
    return xr.Dataset(
        {
            "vv": (("time", "y", "x"), rng.random(shape).astype("float32")),
            "vh": (("time", "y", "x"), rng.random(shape).astype("float32")),
        },
        coords={"time": t, "y": np.arange(ny), "x": np.arange(nx)},
    )


def test_tag_and_assemble_interleaves_by_time():
    asc = tag_track(_fake_track(["2024-01-05", "2024-01-17"]), 1, "ascending")
    desc = tag_track(_fake_track(["2024-01-02", "2024-01-14", "2024-01-26"]), 95, "descending")
    cube = assemble_tracks([asc, desc])
    # 5 passes, sorted chronologically, orbit metadata carried per time
    assert cube.sizes["time"] == 5
    assert list(cube["time"].values) == sorted(cube["time"].values.tolist())
    first = cube.isel(time=0)
    assert str(first["orbit_state"].values) == "descending"  # 2024-01-02 is earliest
    assert int(first["relative_orbit"].values) == 95
    # both relative orbits present
    assert set(np.unique(cube["relative_orbit"].values).tolist()) == {1, 95}


def _fake_cube():
    asc = tag_track(_fake_track(["2024-01-05", "2024-01-17"]), 1, "ascending")
    desc = tag_track(_fake_track(["2024-01-02", "2024-01-14"]), 95, "descending")
    cube = assemble_tracks([asc, desc])
    ny, nx = cube.sizes["y"], cube.sizes["x"]
    mask = np.ones((ny, nx), dtype=bool)
    mask[0, 0] = False
    cube["aoi_mask"] = (("y", "x"), mask)
    cube.attrs.update({"crs": "EPSG:32631", "units": "linear_power_gamma0", "n_passes": 4})
    return cube


def test_zarr_roundtrip_preserves_coords_mask_attrs(tmp_path):
    cube = _fake_cube()
    path = write_cube(cube, tmp_path / "c.zarr")
    back = read_cube(path)
    # string orbit coordinate survives
    assert back["orbit_state"].values[0] in ("ascending", "descending")
    assert set(np.unique(back["orbit_state"].values).tolist()) == {"ascending", "descending"}
    assert int(back["relative_orbit"].values.max()) == 95
    # mask + attrs survive
    assert back["aoi_mask"].dtype == bool
    assert bool(back["aoi_mask"].values[0, 0]) is False
    assert back.attrs["crs"] == "EPSG:32631"
    assert back.attrs["units"] == "linear_power_gamma0"
    # values intact
    np.testing.assert_allclose(back["vv"].values, cube["vv"].values)


def test_coarsen_median_returns_block_medians():
    from s1drops.cube.build import coarsen_median

    rng = np.random.default_rng(1)
    data = rng.random((1, 20, 20)).astype("float32")
    ds = xr.Dataset(
        {"vv": (("time", "y", "x"), data)},
        coords={"time": [0], "y": np.arange(20), "x": np.arange(20)},
    )
    out = coarsen_median(ds, 10)["vv"].isel(time=0).values
    assert out.shape == (2, 2)
    for i in range(2):
        for j in range(2):
            block = data[0, i * 10 : (i + 1) * 10, j * 10 : (j + 1) * 10]
            assert abs(out[i, j] - np.median(block)) < 1e-5


def test_cache_key_includes_reduction_and_name():
    bbox = (3.35, 6.40, 3.50, 6.50)
    k1 = cache_key(bbox, "2024-01-01", "2025-01-01")  # default reduction
    assert k1.startswith("aoi_") and k1.endswith("_nm")
    # different range -> different key
    assert cache_key(bbox, "2024-01-01", "2024-06-01") != k1
    # different reduction -> different key (prevents stale-cube collisions)
    k_ov = cache_key(bbox, "2024-01-01", "2025-01-01", reduction="overview_med")
    assert k_ov != k1 and k_ov.endswith("_ov")
    # name overrides the hash
    assert (
        cache_key(bbox, "2024-01-01", "2025-01-01", name="lagos")
        == "lagos_2024-01-01_2025-01-01_nm"
    )


def test_usable_metas_filters_by_band():
    from s1drops.cube.build import usable_metas
    from s1drops.cube.stac import ItemMeta

    def m(pols):
        return ItemMeta(item=None, datetime="2024-01-01", orbit_state="ascending",
                        relative_orbit=1, pols=pols)

    metas = [m(("vv", "vh")), m(("vv",)), m(("hh", "hv")), m(("vv", "vh"))]
    keep = usable_metas(metas, ("vv", "vh"))
    assert len(keep) == 2                      # only the dual VV/VH scenes
    assert usable_metas(metas, ("vv",)) and len(usable_metas(metas, ("vv",))) == 3
    assert usable_metas([m(("hh", "hv"))], ("vv", "vh")) == []


def test_merge_time_tolerates_spatial_ref_mismatch():
    import numpy as np
    import xarray as xr
    from s1drops.cube.manage import merge_time

    def mini(day, with_sr):
        n = 4
        t = np.datetime64(day) + np.arange(n) * np.timedelta64(12, "D")
        ds = xr.Dataset(
            {"vv": (("time", "y", "x"), np.ones((n, 2, 2), "float32"))},
            coords={"time": t, "x": [0, 1], "y": [0, 1],
                    "relative_orbit": ("time", np.ones(n, "int32")),
                    "orbit_state": ("time", np.array(["ascending"] * n, "<U10"))},
        )
        return ds.assign_coords(spatial_ref=0) if with_sr else ds

    old = mini("2024-01-01", with_sr=False)   # zarr-read cube without the CRS coord
    new = mini("2025-01-01", with_sr=True)     # fresh odc part with spatial_ref
    merged = merge_time([old, new])
    assert merged.sizes["time"] == 8
    assert "spatial_ref" not in merged.coords


def test_write_read_roundtrip(tmp_path):
    import numpy as np
    import xarray as xr
    from s1drops.cube.cache import write_cube, read_cube

    n = 5
    t = np.datetime64("2024-01-01") + np.arange(n) * np.timedelta64(12, "D")
    cube = xr.Dataset(
        {"vv": (("time", "y", "x"), np.ones((n, 4, 4), "float32"))},
        coords={"time": t, "x": [0, 1, 2, 3], "y": [0, 1, 2, 3],
                "relative_orbit": ("time", np.ones(n, "int32")),
                "orbit_state": ("time", np.array(["ascending"] * n, "<U10"))},
    )
    cube["aoi_mask"] = (("y", "x"), np.ones((4, 4), bool))
    p = write_cube(cube, tmp_path / "c.zarr")
    back = read_cube(p)
    assert back.sizes["time"] == n
    assert str(back["orbit_state"].values[0]) == "ascending"  # decode roundtrip
    # overwrite (exercises the pre-clean path) succeeds
    write_cube(cube, tmp_path / "c.zarr")


def test_registry_path_is_portable(tmp_path):
    import json
    from s1drops.cube.registry import REGISTRY_NAME, list_cubes

    reg = {"nairobi_x": {
        "key": "nairobi_x", "name": "nairobi", "path": r"C:\old\cache\nairobi_x.zarr",
        "crs": "EPSG:32637", "grid_transform": [100, 0, 0, 0, -100, 0], "grid_shape": [2, 2],
        "bbox_ll": [], "start": "2024-01-01", "end": "2024-02-01",
        "resolution": 100.0, "reduction": "native_median", "n_passes": 1,
        "created_at": "2024-01-01T00:00:00+00:00"}}
    (tmp_path / REGISTRY_NAME).write_text(json.dumps(reg))
    cubes = list_cubes(tmp_path)
    assert len(cubes) == 1
    assert cubes[0].path == str(tmp_path / "nairobi_x.zarr")  # resolved to current cache dir


def test_reduction_tag_resolution_aware():
    from s1drops.cube.cache import _reduction_tag, cache_key
    # 100 m keeps the bare tag (backward-compatible with v1 keys)
    assert _reduction_tag("native_median", 100.0) == "nm"
    assert _reduction_tag("overview_med", 100.0) == "ov"
    # non-100 m is suffixed so it can't collide with the 100 m cube
    assert _reduction_tag("native_median", 10.0) == "nm10"
    assert _reduction_tag("overview_med", 10.0) == "ov10"


def test_cache_key_10m_and_100m_distinct():
    from s1drops.cube.cache import cache_key
    k100 = cache_key((0, 0, 1, 1), "2024-01-01", "2025-01-01",
                     resolution=100.0, reduction="native_median", name="lagos")
    k10 = cache_key((0, 0, 1, 1), "2024-01-01", "2025-01-01",
                    resolution=10.0, reduction="native_median", name="lagos")
    assert k100 == "lagos_2024-01-01_2025-01-01_nm"      # unchanged from v1
    assert k10 == "lagos_2024-01-01_2025-01-01_nm10"
    assert k100 != k10                                    # no filename collision

def test_rewriting_a_store_with_a_layer_added_later(tmp_path):
    """A land-use layer added to a store afterwards has its own chunks; the
    monthly update reads it, merges and writes a new store, which must work."""
    import numpy as np
    import xarray as xr
    from s1drops.cube.cache import read_cube, write_cube
    from s1drops.cube.manage import merge_time

    t = np.array(["2024-01-01", "2024-01-13"], dtype="datetime64[ns]")
    ds = xr.Dataset({"vv": (("time", "y", "x"), np.ones((2, 300, 300), "float32"))},
                    coords={"time": t, "y": np.arange(300.0), "x": np.arange(300.0)})
    write_cube(ds, tmp_path / "a.zarr")
    xr.Dataset({"lcz": (("y", "x"), np.full((300, 300), 3, "int16"))}).to_zarr(
        tmp_path / "a.zarr", mode="a", consolidated=False)
    old = read_cube(tmp_path / "a.zarr")
    new = ds.assign_coords(time=t + np.timedelta64(30, "D"))
    write_cube(merge_time([old, new]), tmp_path / "b.zarr")
    back = read_cube(tmp_path / "b.zarr")
    assert back.sizes["time"] == 4 and int(back["lcz"].values[0, 0]) == 3
