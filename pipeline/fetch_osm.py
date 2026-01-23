#!/usr/bin/env python3
"""
Fetch OpenStreetMap data for Portland metro area.
Downloads from Geofabrik or BBBike extracts.
"""

import os
import sys
import argparse
import requests
from pathlib import Path
from tqdm import tqdm

# Portland metro bounding box (approximate)
PORTLAND_BBOX = {
    'min_lon': -123.2,
    'max_lon': -122.2,
    'min_lat': 45.2,
    'max_lat': 45.7
}

# Smaller test area (downtown Portland)
QUICK_BBOX = {
    'min_lon': -122.72,
    'max_lon': -122.62,
    'min_lat': 45.50,
    'max_lat': 45.55
}

# Geofabrik Oregon extract URL
GEOFABRIK_OREGON = "https://download.geofabrik.de/north-america/us/oregon-latest.osm.pbf"

# BBBike custom extract endpoint
BBBIKE_EXTRACT = "https://extract.bbbike.org/cgi/extract.cgi"

DATA_DIR = Path(__file__).parent.parent / "data" / "raw"


def download_file(url: str, dest: Path, desc: str = "Downloading"):
    """Download a file with progress bar."""
    dest.parent.mkdir(parents=True, exist_ok=True)

    response = requests.get(url, stream=True)
    response.raise_for_status()

    total = int(response.headers.get('content-length', 0))

    with open(dest, 'wb') as f:
        with tqdm(total=total, unit='B', unit_scale=True, desc=desc) as pbar:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
                pbar.update(len(chunk))


def fetch_geofabrik():
    """Download Oregon extract from Geofabrik (large, ~200MB)."""
    dest = DATA_DIR / "oregon.osm.pbf"

    if dest.exists():
        print(f"Oregon extract already exists at {dest}")
        return dest

    print("Downloading Oregon extract from Geofabrik...")
    download_file(GEOFABRIK_OREGON, dest, "Oregon OSM")
    return dest


def extract_portland(source: Path, dest: Path, bbox: dict):
    """Extract Portland metro area from larger OSM file using osmium."""
    import osmium

    print(f"Extracting Portland area to {dest}...")

    # Use osmium-tool command line for extraction
    bbox_str = f"{bbox['min_lon']},{bbox['min_lat']},{bbox['max_lon']},{bbox['max_lat']}"

    os.system(f"osmium extract -b {bbox_str} {source} -o {dest} --overwrite")

    return dest


def main():
    parser = argparse.ArgumentParser(description="Fetch OSM data for Portland")
    parser.add_argument('--quick', action='store_true',
                        help='Use smaller test area (downtown only)')
    parser.add_argument('--force', action='store_true',
                        help='Re-download even if file exists')
    args = parser.parse_args()

    bbox = QUICK_BBOX if args.quick else PORTLAND_BBOX
    suffix = "_quick" if args.quick else ""

    portland_file = DATA_DIR / f"portland{suffix}.osm.pbf"

    if portland_file.exists() and not args.force:
        print(f"Portland OSM file already exists: {portland_file}")
        return

    # Download Oregon extract
    oregon_file = fetch_geofabrik()

    # Extract Portland area
    extract_portland(oregon_file, portland_file, bbox)

    print(f"Portland OSM data saved to {portland_file}")


if __name__ == "__main__":
    main()
