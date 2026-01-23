#!/usr/bin/env python3
"""
Parse RLIS parcel data and Census demographics into cells for simulation.
"""

import argparse
import struct
from pathlib import Path
import numpy as np
import pandas as pd
import geopandas as gpd
from scipy.spatial import cKDTree
from tqdm import tqdm

DATA_DIR = Path(__file__).parent.parent / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"

# Land use classification
LAND_USE_RESIDENTIAL = ['RES', 'SFR', 'MFR', 'APT', 'CONDO', 'RESIDENTIAL']
LAND_USE_COMMERCIAL = ['COM', 'COMMERCIAL', 'RETAIL', 'OFFICE']
LAND_USE_INDUSTRIAL = ['IND', 'INDUSTRIAL', 'MANUFACTURING', 'WAREHOUSE']


def load_parcels() -> gpd.GeoDataFrame:
    """Load parcel data from RLIS."""
    parcel_path = RAW_DIR / "rlis" / "taxlot" / "taxlot.shp"

    if not parcel_path.exists():
        print(f"Parcel data not found at {parcel_path}")
        print("Run fetch_rlis.py --synthetic to create test data")
        return None

    print(f"Loading parcels from {parcel_path}...")
    gdf = gpd.read_file(parcel_path)

    # Ensure WGS84 CRS
    if gdf.crs is None:
        gdf = gdf.set_crs('EPSG:4326')
    elif gdf.crs != 'EPSG:4326':
        gdf = gdf.to_crs('EPSG:4326')

    return gdf


def load_census() -> pd.DataFrame:
    """Load Census ACS data."""
    census_path = RAW_DIR / "census" / "acs_block_groups.csv"

    if not census_path.exists():
        print(f"Census data not found at {census_path}")
        print("Run fetch_census.py --synthetic to create test data")
        return None

    return pd.read_csv(census_path)


def load_network_nodes() -> np.ndarray:
    """Load network node positions from binary file."""
    network_path = PROCESSED_DIR / "network.bin"

    if not network_path.exists():
        print(f"Network data not found at {network_path}")
        return None

    with open(network_path, 'rb') as f:
        magic = f.read(4)
        if magic != b'ROAD':
            raise ValueError(f"Invalid network file magic: {magic}")

        version, num_nodes, num_edges = struct.unpack('<III', f.read(12))

        # Read nodes
        nodes = np.zeros((num_nodes, 2), dtype=np.float32)
        for i in range(num_nodes):
            nodes[i] = struct.unpack('<ff', f.read(8))

    return nodes


def classify_land_use(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Classify parcels by land use type."""

    # Try to find a land use column
    land_use_cols = ['LANDUSE', 'LAND_USE', 'PROPTYPE', 'PROP_TYPE', 'PRPCLASS']
    land_use_col = None

    for col in land_use_cols:
        if col in gdf.columns:
            land_use_col = col
            break

    if land_use_col is None:
        print("Warning: No land use column found, using random classification")
        np.random.seed(42)
        gdf['cell_type'] = np.random.choice([0, 1, 2], size=len(gdf), p=[0.7, 0.25, 0.05])
        return gdf

    # Classify
    def classify(value):
        if pd.isna(value):
            return 0  # Default to residential
        value = str(value).upper()
        for pattern in LAND_USE_RESIDENTIAL:
            if pattern in value:
                return 0  # Residential
        for pattern in LAND_USE_COMMERCIAL:
            if pattern in value:
                return 1  # Commercial
        for pattern in LAND_USE_INDUSTRIAL:
            if pattern in value:
                return 2  # Industrial
        return 0  # Default

    gdf['cell_type'] = gdf[land_use_col].apply(classify)
    return gdf


def estimate_capacity(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Estimate dwelling units and employment capacity."""

    # Try to find building area column
    area_cols = ['BLDGSQFT', 'BLDG_SQFT', 'SQFT', 'TOTALAREA']
    area_col = None

    for col in area_cols:
        if col in gdf.columns:
            area_col = col
            break

    if area_col:
        gdf['building_area'] = pd.to_numeric(gdf[area_col], errors='coerce').fillna(1000)
    else:
        # Estimate from parcel area
        gdf['building_area'] = gdf.geometry.area * 10.764  # m² to sqft, with coverage factor

    # Estimate capacity based on land use type
    # Residential: 1 dwelling unit per 1000 sqft
    # Commercial: 1 employee per 300 sqft
    # Industrial: 1 employee per 500 sqft

    def calc_capacity(row):
        area = max(row['building_area'], 100)
        if row['cell_type'] == 0:  # Residential
            return max(1, int(area / 1000))
        elif row['cell_type'] == 1:  # Commercial
            return max(1, int(area / 300))
        else:  # Industrial
            return max(1, int(area / 500))

    gdf['capacity'] = gdf.apply(calc_capacity, axis=1)
    return gdf


def assign_to_network(gdf: gpd.GeoDataFrame, nodes: np.ndarray) -> gpd.GeoDataFrame:
    """Assign each parcel to nearest network node."""

    print("Building spatial index for network nodes...")
    tree = cKDTree(nodes)

    # Get parcel centroids
    centroids = gdf.geometry.centroid
    coords = np.array([[p.x, p.y] for p in centroids])

    print("Assigning parcels to network nodes...")
    distances, indices = tree.query(coords)

    gdf['network_node'] = indices.astype(np.uint32)
    gdf['node_distance'] = distances

    return gdf


def export_cells_binary(gdf: gpd.GeoDataFrame, output: Path):
    """Export cells as compact binary file.

    Format:
    - Header: magic (4 bytes), version (4 bytes), num_cells (4 bytes)
    - Cells: [lon: f32, lat: f32, type: u8, capacity: u16, network_node: u32] * num_cells
    """
    output.parent.mkdir(parents=True, exist_ok=True)

    # Get centroids
    centroids = gdf.geometry.centroid

    with open(output, 'wb') as f:
        # Header
        f.write(b'CELL')
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', len(gdf)))

        # Cells
        for idx, row in tqdm(gdf.iterrows(), total=len(gdf), desc="Writing cells"):
            centroid = centroids[idx]
            f.write(struct.pack('<ff', centroid.x, centroid.y))
            f.write(struct.pack('<B', row['cell_type']))
            f.write(struct.pack('<H', min(row['capacity'], 65535)))
            f.write(struct.pack('<I', row['network_node']))

    print(f"Exported {len(gdf)} cells to {output}")
    print(f"File size: {output.stat().st_size / 1024 / 1024:.2f} MB")

    # Print stats
    print("\nCell statistics:")
    for cell_type, name in [(0, 'Residential'), (1, 'Commercial'), (2, 'Industrial')]:
        subset = gdf[gdf['cell_type'] == cell_type]
        print(f"  {name}: {len(subset)} cells, {subset['capacity'].sum()} total capacity")


def main():
    parser = argparse.ArgumentParser(description="Parse parcel data")
    parser.add_argument('--quick', action='store_true', help='Use quick dataset')
    args = parser.parse_args()

    suffix = "_quick" if args.quick else ""

    # Load data
    gdf = load_parcels()
    if gdf is None:
        return

    nodes = load_network_nodes()
    if nodes is None:
        # Create dummy nodes for testing
        print("Creating dummy network nodes...")
        bounds = gdf.total_bounds
        nodes = np.random.uniform(
            [bounds[0], bounds[1]],
            [bounds[2], bounds[3]],
            size=(10000, 2)
        ).astype(np.float32)

    # Process parcels
    gdf = classify_land_use(gdf)
    gdf = estimate_capacity(gdf)
    gdf = assign_to_network(gdf, nodes)

    # Export
    output_path = PROCESSED_DIR / f"cells{suffix}.bin"
    export_cells_binary(gdf, output_path)


if __name__ == "__main__":
    main()
