#!/usr/bin/env python3
"""
Fetch Census ACS data for Portland metro area demographics.
"""

import argparse
import json
from pathlib import Path
import requests
import pandas as pd
import geopandas as gpd

DATA_DIR = Path(__file__).parent.parent / "data" / "raw" / "census"

# Census API endpoint
CENSUS_API = "https://api.census.gov/data"

# ACS 5-year estimates variables
# See: https://api.census.gov/data/2022/acs/acs5/variables.html
ACS_VARIABLES = {
    'B01003_001E': 'total_population',
    'B19013_001E': 'median_household_income',
    'B25010_001E': 'avg_household_size',
    'B08201_001E': 'total_households',
    'B08201_002E': 'households_0_vehicles',
    'B08201_003E': 'households_1_vehicle',
    'B08201_004E': 'households_2_vehicles',
    'B08201_005E': 'households_3plus_vehicles',
    'B23025_002E': 'labor_force',
    'B23025_004E': 'employed',
}

# Oregon FIPS code
OREGON_FIPS = '41'

# Portland metro counties
PORTLAND_COUNTIES = {
    '005': 'Clackamas',
    '051': 'Multnomah',
    '067': 'Washington',
}


def fetch_acs_data(year: int = 2022, api_key: str = None) -> pd.DataFrame:
    """Fetch ACS 5-year estimates at block group level."""

    variables = ','.join(ACS_VARIABLES.keys())
    counties = ','.join(PORTLAND_COUNTIES.keys())

    url = f"{CENSUS_API}/{year}/acs/acs5"
    params = {
        'get': f'NAME,{variables}',
        'for': 'block group:*',
        'in': f'state:{OREGON_FIPS} county:{counties}',
    }

    if api_key:
        params['key'] = api_key

    print(f"Fetching ACS {year} data for Portland metro block groups...")

    response = requests.get(url, params=params)

    if response.status_code == 204:
        print("No data returned. Census API may require an API key.")
        print("Get one at: https://api.census.gov/data/key_signup.html")
        return None

    response.raise_for_status()
    data = response.json()

    # First row is headers
    headers = data[0]
    rows = data[1:]

    df = pd.DataFrame(rows, columns=headers)

    # Rename columns
    rename_map = {k: v for k, v in ACS_VARIABLES.items()}
    df = df.rename(columns=rename_map)

    # Create GEOID
    df['GEOID'] = df['state'] + df['county'] + df['tract'] + df['block group']

    # Convert numeric columns
    for col in ACS_VARIABLES.values():
        df[col] = pd.to_numeric(df[col], errors='coerce')

    return df


def fetch_block_group_shapes() -> gpd.GeoDataFrame:
    """Fetch block group geometries from Census TIGER/Line."""

    tiger_url = "https://www2.census.gov/geo/tiger/TIGER2022/BG"

    gdfs = []
    for county_fips in PORTLAND_COUNTIES.keys():
        file_name = f"tl_2022_{OREGON_FIPS}{county_fips}_bg.zip"
        url = f"{tiger_url}/{file_name}"

        print(f"Fetching block group shapes for {PORTLAND_COUNTIES[county_fips]}...")

        try:
            gdf = gpd.read_file(url)
            gdfs.append(gdf)
        except Exception as e:
            print(f"Failed to fetch {file_name}: {e}")
            continue

    if not gdfs:
        return None

    return pd.concat(gdfs, ignore_index=True)


def create_synthetic_census() -> pd.DataFrame:
    """Create synthetic census data for development."""
    import numpy as np

    print("Creating synthetic census data...")

    np.random.seed(42)
    n_block_groups = 1000

    df = pd.DataFrame({
        'GEOID': [f'41{np.random.choice(["005", "051", "067"])}{i:06d}0' for i in range(n_block_groups)],
        'NAME': [f'Block Group {i}' for i in range(n_block_groups)],
        'total_population': np.random.lognormal(7, 0.5, n_block_groups).astype(int),
        'median_household_income': np.random.lognormal(11, 0.3, n_block_groups).astype(int),
        'avg_household_size': np.random.normal(2.5, 0.5, n_block_groups).clip(1, 5),
        'total_households': np.random.lognormal(6, 0.5, n_block_groups).astype(int),
        'labor_force': np.random.lognormal(6, 0.5, n_block_groups).astype(int),
        'employed': np.random.lognormal(6, 0.5, n_block_groups).astype(int),
    })

    # Vehicle ownership (roughly realistic distribution)
    df['households_0_vehicles'] = (df['total_households'] * 0.08).astype(int)
    df['households_1_vehicle'] = (df['total_households'] * 0.35).astype(int)
    df['households_2_vehicles'] = (df['total_households'] * 0.40).astype(int)
    df['households_3plus_vehicles'] = (df['total_households'] * 0.17).astype(int)

    return df


def main():
    parser = argparse.ArgumentParser(description="Fetch Census ACS data")
    parser.add_argument('--year', type=int, default=2022, help='ACS year')
    parser.add_argument('--api-key', type=str, help='Census API key')
    parser.add_argument('--synthetic', action='store_true', help='Create synthetic data')
    args = parser.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if args.synthetic:
        df = create_synthetic_census()
    else:
        df = fetch_acs_data(year=args.year, api_key=args.api_key)

        if df is None:
            print("Falling back to synthetic data...")
            df = create_synthetic_census()

    # Save
    output_path = DATA_DIR / "acs_block_groups.csv"
    df.to_csv(output_path, index=False)
    print(f"Saved {len(df)} block groups to {output_path}")

    # Optionally fetch geometries
    if not args.synthetic:
        shapes = fetch_block_group_shapes()
        if shapes is not None:
            shapes_path = DATA_DIR / "block_groups.geojson"
            shapes.to_file(shapes_path, driver='GeoJSON')
            print(f"Saved block group shapes to {shapes_path}")


if __name__ == "__main__":
    main()
