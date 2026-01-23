#!/usr/bin/env python3
"""
Fetch RLIS (Regional Land Information System) parcel data from Oregon Metro.
"""

import os
import zipfile
import argparse
import requests
from pathlib import Path
from tqdm import tqdm

DATA_DIR = Path(__file__).parent.parent / "data" / "raw" / "rlis"

# Oregon Metro RLIS download URLs (public datasets)
RLIS_URLS = {
    'taxlots': 'https://gis.oregonmetro.gov/parcel/taxlot.zip',
    'zoning': 'https://gis.oregonmetro.gov/zoning/zoning.zip',
}

# Alternative: RLIS Discovery (may require registration)
RLIS_DISCOVERY = "https://rlisdiscovery.oregonmetro.gov/"


def download_file(url: str, dest: Path, desc: str = "Downloading"):
    """Download a file with progress bar."""
    dest.parent.mkdir(parents=True, exist_ok=True)

    response = requests.get(url, stream=True, timeout=30)
    response.raise_for_status()

    total = int(response.headers.get('content-length', 0))

    with open(dest, 'wb') as f:
        with tqdm(total=total, unit='B', unit_scale=True, desc=desc) as pbar:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
                pbar.update(len(chunk))


def extract_zip(zip_path: Path, extract_dir: Path):
    """Extract zip file."""
    print(f"Extracting {zip_path.name}...")
    with zipfile.ZipFile(zip_path, 'r') as z:
        z.extractall(extract_dir)


def fetch_rlis_data(force: bool = False):
    """Fetch RLIS taxlot data."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Check if already downloaded
    taxlot_shp = DATA_DIR / "taxlot" / "taxlot.shp"
    if taxlot_shp.exists() and not force:
        print(f"RLIS taxlot data already exists: {taxlot_shp}")
        return

    print("Note: RLIS data requires manual download from Oregon Metro.")
    print(f"Please visit: {RLIS_DISCOVERY}")
    print("Download 'Taxlots' shapefile and extract to:", DATA_DIR / "taxlot")
    print()
    print("Alternatively, trying direct download...")

    try:
        # Try direct download (may not work depending on Metro's current setup)
        zip_path = DATA_DIR / "taxlot.zip"
        download_file(RLIS_URLS['taxlots'], zip_path, "Taxlots")
        extract_zip(zip_path, DATA_DIR / "taxlot")
        os.remove(zip_path)
        print("Successfully downloaded RLIS taxlot data")
    except Exception as e:
        print(f"Direct download failed: {e}")
        print()
        print("Please download manually from RLIS Discovery:")
        print(f"  {RLIS_DISCOVERY}")
        print()
        print("Steps:")
        print("1. Search for 'taxlot' in the data catalog")
        print("2. Download the shapefile version")
        print(f"3. Extract to: {DATA_DIR / 'taxlot'}")

        # Create placeholder for development
        create_synthetic_parcels()


def create_synthetic_parcels():
    """Create synthetic parcel data for development/testing."""
    import geopandas as gpd
    from shapely.geometry import Point, box
    import numpy as np

    print("Creating synthetic parcel data for development...")

    # Portland metro bounding box
    bounds = {
        'min_lon': -122.9,
        'max_lon': -122.4,
        'min_lat': 45.4,
        'max_lat': 45.6
    }

    # Generate grid of synthetic parcels
    np.random.seed(42)
    n_parcels = 50000

    lons = np.random.uniform(bounds['min_lon'], bounds['max_lon'], n_parcels)
    lats = np.random.uniform(bounds['min_lat'], bounds['max_lat'], n_parcels)

    # Assign land use types
    # Higher density residential near center
    center_lon = (bounds['min_lon'] + bounds['max_lon']) / 2
    center_lat = (bounds['min_lat'] + bounds['max_lat']) / 2

    dist_from_center = np.sqrt((lons - center_lon)**2 + (lats - center_lat)**2)
    dist_norm = dist_from_center / dist_from_center.max()

    land_use = []
    for d in dist_norm:
        r = np.random.random()
        if d < 0.2:
            # Downtown: more commercial
            land_use.append('COM' if r < 0.6 else 'RES')
        elif d < 0.5:
            # Inner: mixed
            land_use.append('RES' if r < 0.7 else 'COM')
        else:
            # Outer: more residential
            land_use.append('RES' if r < 0.9 else 'IND' if r < 0.95 else 'COM')

    # Create GeoDataFrame
    geometry = [Point(lon, lat) for lon, lat in zip(lons, lats)]
    gdf = gpd.GeoDataFrame({
        'TAXLOTID': [f'SYNTH{i:06d}' for i in range(n_parcels)],
        'LANDUSE': land_use,
        'TOTALVAL': np.random.lognormal(12, 1, n_parcels).astype(int),
        'YEARBUILT': np.random.randint(1900, 2020, n_parcels),
        'BLDGSQFT': np.random.lognormal(7, 1, n_parcels).astype(int),
    }, geometry=geometry, crs='EPSG:4326')

    # Save
    output_dir = DATA_DIR / "taxlot"
    output_dir.mkdir(parents=True, exist_ok=True)
    gdf.to_file(output_dir / "taxlot.shp")

    print(f"Created {n_parcels} synthetic parcels in {output_dir}")


def main():
    parser = argparse.ArgumentParser(description="Fetch RLIS parcel data")
    parser.add_argument('--force', action='store_true', help='Re-download even if exists')
    parser.add_argument('--synthetic', action='store_true', help='Create synthetic data')
    args = parser.parse_args()

    if args.synthetic:
        create_synthetic_parcels()
    else:
        fetch_rlis_data(force=args.force)


if __name__ == "__main__":
    main()
