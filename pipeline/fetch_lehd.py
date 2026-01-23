#!/usr/bin/env python3
"""
Fetch LEHD LODES (Longitudinal Employer-Household Dynamics Origin-Destination Employment Statistics)
data for Portland metro area commute flows.
"""

import argparse
import gzip
from pathlib import Path
import requests
import pandas as pd
import numpy as np
from tqdm import tqdm

DATA_DIR = Path(__file__).parent.parent / "data" / "raw" / "lehd"

# LEHD LODES download base URL
LEHD_BASE = "https://lehd.ces.census.gov/data/lodes/LODES8"

# Oregon state abbreviation
STATE = "or"

# Portland metro counties (for filtering)
PORTLAND_COUNTIES = ['005', '051', '067']  # Clackamas, Multnomah, Washington


def download_lodes_file(state: str, year: int, segment: str) -> Path:
    """Download LODES OD file.

    Args:
        state: Two-letter state abbreviation
        year: Data year
        segment: 'main' or 'aux' (aux includes cross-state commutes)
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # LODES file naming convention
    # od_[state]_[segment]_JT00_[year].csv.gz
    filename = f"od_{state}_{segment}_JT00_{year}.csv.gz"
    url = f"{LEHD_BASE}/{state}/od/{filename}"

    output_path = DATA_DIR / filename

    if output_path.exists():
        print(f"Already downloaded: {filename}")
        return output_path

    print(f"Downloading {filename}...")

    response = requests.get(url, stream=True)
    response.raise_for_status()

    total = int(response.headers.get('content-length', 0))

    with open(output_path, 'wb') as f:
        with tqdm(total=total, unit='B', unit_scale=True) as pbar:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
                pbar.update(len(chunk))

    return output_path


def load_lodes_data(file_path: Path) -> pd.DataFrame:
    """Load and parse LODES OD data."""
    print(f"Loading {file_path.name}...")

    df = pd.read_csv(file_path, compression='gzip', dtype={
        'w_geocode': str,
        'h_geocode': str,
        'S000': int,  # Total jobs
        'SA01': int,  # Jobs age 29 or younger
        'SA02': int,  # Jobs age 30-54
        'SA03': int,  # Jobs age 55+
        'SE01': int,  # Jobs earning $1,250/month or less
        'SE02': int,  # Jobs earning $1,251-$3,333/month
        'SE03': int,  # Jobs earning $3,333+/month
        'SI01': int,  # Goods producing
        'SI02': int,  # Trade/transport/utilities
        'SI03': int,  # Other services
    })

    return df


def filter_portland_metro(df: pd.DataFrame) -> pd.DataFrame:
    """Filter LODES data to Portland metro area."""

    # LODES geocodes are census block codes (15 digits)
    # Format: SSCCCTTTTTTBBBB (state, county, tract, block)

    # Extract county from home and work geocodes
    df['h_county'] = df['h_geocode'].str[2:5]
    df['w_county'] = df['w_geocode'].str[2:5]

    # Filter to Portland metro counties (either home or work)
    mask = (
        df['h_county'].isin(PORTLAND_COUNTIES) |
        df['w_county'].isin(PORTLAND_COUNTIES)
    )

    filtered = df[mask].copy()
    print(f"Filtered to {len(filtered)} OD pairs in Portland metro")

    return filtered


def aggregate_to_block_groups(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate block-level data to block group level for efficiency."""

    # Block group is first 12 characters of block code
    df['h_bg'] = df['h_geocode'].str[:12]
    df['w_bg'] = df['w_geocode'].str[:12]

    # Aggregate
    agg = df.groupby(['h_bg', 'w_bg']).agg({
        'S000': 'sum',
        'SA01': 'sum',
        'SA02': 'sum',
        'SA03': 'sum',
        'SE01': 'sum',
        'SE02': 'sum',
        'SE03': 'sum',
    }).reset_index()

    agg.columns = ['home_bg', 'work_bg', 'total_jobs', 'age_young', 'age_middle',
                   'age_senior', 'earn_low', 'earn_mid', 'earn_high']

    print(f"Aggregated to {len(agg)} block group OD pairs")

    return agg


def create_synthetic_flows() -> pd.DataFrame:
    """Create synthetic commute flow data for development."""

    print("Creating synthetic commute flow data...")

    np.random.seed(42)

    # Generate block groups
    n_block_groups = 1000
    block_groups = [
        f'41{np.random.choice(["005", "051", "067"])}{i:06d}0'
        for i in range(n_block_groups)
    ]

    # Generate OD pairs with distance decay
    # More flows within same county, fewer long-distance

    flows = []
    for home_bg in tqdm(block_groups[:500], desc="Generating flows"):
        n_destinations = np.random.poisson(10)

        # Bias toward same county
        home_county = home_bg[2:5]
        same_county = [bg for bg in block_groups if bg[2:5] == home_county]
        other_county = [bg for bg in block_groups if bg[2:5] != home_county]

        for _ in range(n_destinations):
            if np.random.random() < 0.7 and same_county:
                work_bg = np.random.choice(same_county)
            else:
                work_bg = np.random.choice(block_groups)

            n_workers = int(np.random.lognormal(2, 1))
            if n_workers > 0:
                flows.append({
                    'home_bg': home_bg,
                    'work_bg': work_bg,
                    'total_jobs': n_workers,
                    'age_young': int(n_workers * 0.2),
                    'age_middle': int(n_workers * 0.6),
                    'age_senior': int(n_workers * 0.2),
                    'earn_low': int(n_workers * 0.25),
                    'earn_mid': int(n_workers * 0.45),
                    'earn_high': int(n_workers * 0.30),
                })

    return pd.DataFrame(flows)


def main():
    parser = argparse.ArgumentParser(description="Fetch LEHD LODES data")
    parser.add_argument('--year', type=int, default=2021, help='Data year')
    parser.add_argument('--synthetic', action='store_true', help='Create synthetic data')
    args = parser.parse_args()

    if args.synthetic:
        df = create_synthetic_flows()
    else:
        try:
            # Download main OD file
            main_file = download_lodes_file(STATE, args.year, 'main')

            # Load and filter
            df = load_lodes_data(main_file)
            df = filter_portland_metro(df)
            df = aggregate_to_block_groups(df)

        except Exception as e:
            print(f"Failed to fetch LODES data: {e}")
            print("Falling back to synthetic data...")
            df = create_synthetic_flows()

    # Save
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    output_path = DATA_DIR / "od_flows.csv"
    df.to_csv(output_path, index=False)
    print(f"Saved {len(df)} OD pairs to {output_path}")


if __name__ == "__main__":
    main()
