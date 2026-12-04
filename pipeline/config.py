"""Shared settings for the Saugus Assetto Corsa pipeline."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"          # downloaded, untouched source files
WORK = ROOT / "data" / "work"        # clipped / derived files
OUT = ROOT / "out"                   # build outputs (blend, fbx, reports)

CRS = "EPSG:6348"    # NAD83(2011) / UTM 19N, metres: native CRS of the 2021 lidar and 2025 orthos
TOWN = "SAUGUS"
AOI_BUFFER_M = 400   # data is clipped to the town line + this buffer (scenery beyond barriers)

MASSGIS = "https://s3.us-east-1.amazonaws.com/download.massgis.digital.mass.gov"
OVERTURE_RELEASE = None  # None = latest release found in the bucket

for p in (RAW, WORK, OUT):
    p.mkdir(parents=True, exist_ok=True)
