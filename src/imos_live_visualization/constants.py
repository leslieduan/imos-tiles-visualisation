"""
Product definitions for all IMOS atlas products.

Each Product dataclass holds the S3 source path, variable name(s), LOD grid layout,
zoom thresholds, and chunk/padding dimensions used by the chunking modules.
"""

import datetime
import math
import os
from dataclasses import dataclass, field
from pathlib import Path

import s3fs

_PROJECT_ROOT = Path(__file__).parent.parent.parent
NETCDF_TMP_DIR = Path(os.environ.get("NETCDF_TMP_DIR", str(_PROJECT_ROOT / "tmp")))


MAX_LODS = 4
MIN_COARSEST_GRID: tuple[int, int] = (2, 2)

# LOD level → minimum map zoom to show that level. Applied universally to all products.
LOD_ZOOM_THRESHOLDS: dict[int, int] = {2: 4, 3: 5, 4: 6}

# Normalise coordinate names across all products.
COORD_NAMES = {"TIME": "time", "LATITUDE": "lat", "LONGITUDE": "lon"}


@dataclass(frozen=True)
class Product:
    id: str
    source_path: str
    variable: str | list[str] = ""
    lod_grids: dict[int, tuple[int, int]] = field(default_factory=dict)
    lod_zoom_thresholds: dict[int, int] = field(default_factory=lambda: dict(LOD_ZOOM_THRESHOLDS))
    chunk_px: tuple[int, int] = (240, 192)
    padding: int = 1

    @staticmethod
    def _compute_lod_grids(
        data_width: int,
        data_height: int,
        chunk_px: tuple[int, int],
        max_lods: int = MAX_LODS,
        min_coarsest: tuple[int, int] = MIN_COARSEST_GRID,
    ) -> dict[int, tuple[int, int]]:
        """
        Derive LOD grids from data dimensions and chunk size.

        LOD 1 is coarsest (fewest tiles); the highest LOD is finest (one chunk per
        native data chunk). Each level doubles the grid via ceil(finest / 2^k), so
        coverage is never under-counted at intermediate scales.

        Constraints:
        - levels whose (cols, rows) fall below min_coarsest are dropped
        - at most max_lods levels are returned (the finest end is kept)

        Example:
            Product._compute_lod_grids(3000, 1500, (256, 256))
            # → {1: (3, 2), 2: (6, 3), 3: (12, 6)}
        """
        cw, ch = chunk_px

        finest_cols = max(1, math.ceil(data_width / cw))
        finest_rows = max(1, math.ceil(data_height / ch))

        max_depth = (
            math.floor(math.log2(max(finest_cols, finest_rows)))
            if max(finest_cols, finest_rows) > 1
            else 0
        )

        levels = []
        for k in range(max_depth + 1):
            scale = 2**k
            levels.append(
                (max(1, math.ceil(finest_cols / scale)), max(1, math.ceil(finest_rows / scale)))
            )

        # Reverse: coarsest → finest; drop levels below min_coarsest; cap at max_lods
        levels.reverse()
        min_cols, min_rows = min_coarsest
        levels = [lvl for lvl in levels if lvl[0] >= min_cols and lvl[1] >= min_rows]

        return {i + 1: lvl for i, lvl in enumerate(levels[-max_lods:])}

    def update_lod_grids(self, data_width: int, data_height: int) -> None:
        """Compute and cache lod_grids from native data dimensions. No-op if already set."""
        if self.lod_grids:
            return
        object.__setattr__(
            self, "lod_grids", self._compute_lod_grids(data_width, data_height, self.chunk_px)
        )


def download_s3_netcdf(source_path: str, date: datetime.datetime) -> tuple[Path, str]:
    """Find and download a NetCDF file from S3 to NETCDF_TMP_DIR.

    Returns (local_path, s3_path). The caller is responsible for deleting local_path.
    """
    s3 = s3fs.S3FileSystem(anon=True)
    file_list = s3.ls(f"{source_path}/{date.year}/")
    s3_path = next((f for f in file_list if date.strftime("%Y%m%d") in f), None)
    if s3_path is None:
        raise FileNotFoundError(
            f"No NetCDF file found for {date.strftime('%Y-%m-%d')} in {source_path}"
        )
    NETCDF_TMP_DIR.mkdir(parents=True, exist_ok=True)
    local_path = NETCDF_TMP_DIR / Path(s3_path).name
    s3.get(s3_path, str(local_path))
    return local_path, s3_path


OCEAN_CURRENT = Product(
    id="ocean_current_gsla_ucur_vcur",
    source_path="imos-data/IMOS/OceanCurrent/GSLA/NRT",
    variable=["UCUR", "VCUR"],
)
SEA_LEVEL_ANOMALY = Product(
    id="ocean_current_gsla_gsla",
    source_path="imos-data/IMOS/OceanCurrent/GSLA/NRT",
    variable="GSLA",
)
SST_ANOM_MOSAIC = Product(
    id="austemp_sst_anomaly_sst_anom_mosaic",
    source_path="imos-data/IMOS/SRS/AusTemp/ssta",
    variable="sst_anom_mosaic",
)
MARINE_HEATWAVE_DHD_MOSAIC = Product(
    id="ausTemp_marine_heatwave_aus_dhd_mosaic",
    source_path="imos-data/IMOS/SRS/AusTemp/Marine-Heatwave",
    variable="dhd_mosaic",
)
MARINE_HEATWAVE_SSTA_MOSAIC = Product(
    id="ausTemp_marine_heatwave_aus_ssta_mosaic",
    source_path="imos-data/IMOS/SRS/AusTemp/Marine-Heatwave",
    variable="ssta_mosaic",
)
