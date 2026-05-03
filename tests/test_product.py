from imos_live_visualization.constants import Product


def test_compute_lod_grids():
    grids = Product._compute_lod_grids(3000, 1500, (256, 256))
    assert grids == {1: (3, 2), 2: (6, 3), 3: (12, 6)}


def test_compute_lod_grids_too_small_returns_empty():
    assert Product._compute_lod_grids(100, 100, (256, 256)) == {}


def test_update_lod_grids_populates():
    p = Product(id="test", source_path="s3://bucket/path", variable="var")
    p.update_lod_grids(480, 384)
    assert p.lod_grids != {}


def test_update_lod_grids_noop_when_already_set():
    preset = {1: (2, 2)}
    p = Product(id="test", source_path="s3://bucket/path", variable="var", lod_grids=preset)
    p.update_lod_grids(9999, 9999)
    assert p.lod_grids == preset
