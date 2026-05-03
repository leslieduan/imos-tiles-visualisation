import numpy as np

from imos_live_visualization.ssta_chunking import _extract_chunk

# 4×4 array, 2×2 grid of 2×2 chunks, padding=1 → output shape always (4, 4)
ARR = np.arange(1, 17, dtype=float).reshape(4, 4)


def test_extract_chunk_output_shape():
    chunk = _extract_chunk(ARR, cx=0, cy=0, total_w=4, total_h=4, chunk_px=(2, 2), padding=1)
    assert chunk.shape == (4, 4)


def test_extract_chunk_interior_borrows_real_neighbors():
    # 6×6 array, 3×3 grid — middle chunk has no boundary, borrows real pixels
    arr = np.arange(36, dtype=float).reshape(6, 6)
    chunk = _extract_chunk(arr, cx=1, cy=1, total_w=6, total_h=6, chunk_px=(2, 2), padding=1)
    np.testing.assert_array_equal(chunk, arr[1:5, 1:5])


def test_extract_chunk_corner_replicates_edge():
    chunk = _extract_chunk(ARR, cx=0, cy=0, total_w=4, total_h=4, chunk_px=(2, 2), padding=1)
    expected = np.pad(ARR[0:3, 0:3], ((1, 0), (1, 0)), mode="edge")
    np.testing.assert_array_equal(chunk, expected)
