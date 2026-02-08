#!/usr/bin/env python3
"""
Fetch parking data from Portland Open Data ArcGIS REST API.
Downloads parking slots dataset with 40,543+ parking spaces.
"""

import os
import json
import argparse
import requests
from pathlib import Path
from tqdm import tqdm

DATA_DIR = Path(__file__).parent.parent / "data" / "raw" / "parking"

# Portland Open Data ArcGIS Feature Service
# Parking Slots dataset
ARCGIS_BASE_URL = "https://www.portlandmaps.com/arcgis/rest/services/Public/Transportation_System_Plan/MapServer/14"
QUERY_URL = f"{ARCGIS_BASE_URL}/query"

# Portland bounding box (same as fetch_osm.py)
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


def fetch_parking_data(bbox: dict = None, output_path: Path = None) -> Path:
    """
    Fetch parking data from Portland ArcGIS REST API.

    Args:
        bbox: Optional bounding box to filter results
        output_path: Optional custom output path

    Returns:
        Path to the downloaded GeoJSON file
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if output_path is None:
        output_path = DATA_DIR / "parking_slots.geojson"

    if output_path.exists():
        print(f"Parking data already exists at {output_path}")
        return output_path

    print("Fetching parking data from Portland Open Data...")

    # Query parameters
    params = {
        'where': '1=1',
        'outFields': '*',
        'f': 'geojson',
        'outSR': '4326',  # WGS84
    }

    # Add bounding box if provided
    if bbox:
        # ArcGIS uses geometry envelope format
        params['geometry'] = f"{bbox['min_lon']},{bbox['min_lat']},{bbox['max_lon']},{bbox['max_lat']}"
        params['geometryType'] = 'esriGeometryEnvelope'
        params['spatialRel'] = 'esriSpatialRelIntersects'

    all_features = []
    offset = 0
    batch_size = 2000  # ArcGIS typically returns max 2000 records per request

    # Paginate through results
    with tqdm(desc="Downloading parking records", unit=" records") as pbar:
        while True:
            params['resultOffset'] = offset
            params['resultRecordCount'] = batch_size

            try:
                response = requests.get(QUERY_URL, params=params, timeout=60)
                response.raise_for_status()
                data = response.json()
            except requests.exceptions.RequestException as e:
                print(f"\nWarning: ArcGIS API request failed: {e}")
                print("Attempting fallback to synthetic data...")
                return create_synthetic_parking(output_path, bbox)

            if 'features' not in data:
                if 'error' in data:
                    print(f"\nArcGIS API error: {data['error']}")
                    print("Creating synthetic parking data instead...")
                    return create_synthetic_parking(output_path, bbox)
                break

            features = data['features']
            if not features:
                break

            all_features.extend(features)
            pbar.update(len(features))
            offset += len(features)

            # Check if there are more results
            if len(features) < batch_size:
                break

    if not all_features:
        print("No parking data retrieved from API. Creating synthetic data...")
        return create_synthetic_parking(output_path, bbox)

    # Create GeoJSON structure
    geojson = {
        'type': 'FeatureCollection',
        'features': all_features
    }

    # Save to file
    with open(output_path, 'w') as f:
        json.dump(geojson, f)

    print(f"\nDownloaded {len(all_features)} parking records to {output_path}")

    # Print summary
    print_parking_summary(all_features)

    return output_path


def create_synthetic_parking(output_path: Path, bbox: dict = None) -> Path:
    """
    Create synthetic parking data based on typical Portland parking distribution.
    Used as fallback when API is unavailable or for quick testing.
    """
    import numpy as np
    np.random.seed(42)

    if bbox is None:
        bbox = PORTLAND_BBOX

    print("Generating synthetic parking data...")

    features = []

    # Define parking zones with different densities
    zones = [
        # Downtown core - high density metered
        {
            'center': (-122.675, 45.515),
            'radius': 0.015,
            'count': 3000,
            'use_codes': ['METER', 'METER', 'DISABLED', 'LOADING'],
            'durations': ['2HR', '2HR', '1HR', '15MIN', 'UNLIMITED'],
            'metered': 0.85,
        },
        # Pearl District - medium-high density
        {
            'center': (-122.685, 45.528),
            'radius': 0.01,
            'count': 1500,
            'use_codes': ['METER', 'METER', 'PERMIT', 'CARSHARE'],
            'durations': ['2HR', '3HR', 'UNLIMITED'],
            'metered': 0.7,
        },
        # Lloyd District
        {
            'center': (-122.655, 45.53),
            'radius': 0.012,
            'count': 1200,
            'use_codes': ['METER', 'PERMIT', 'FREE'],
            'durations': ['2HR', '4HR', 'UNLIMITED'],
            'metered': 0.5,
        },
        # Inner SE (Hawthorne/Division)
        {
            'center': (-122.635, 45.505),
            'radius': 0.02,
            'count': 2000,
            'use_codes': ['FREE', 'PERMIT', 'METER'],
            'durations': ['2HR', 'UNLIMITED'],
            'metered': 0.3,
        },
        # Inner NE (Alberta/Mississippi)
        {
            'center': (-122.675, 45.555),
            'radius': 0.015,
            'count': 1500,
            'use_codes': ['FREE', 'PERMIT'],
            'durations': ['UNLIMITED', '2HR'],
            'metered': 0.15,
        },
        # NW 23rd
        {
            'center': (-122.695, 45.535),
            'radius': 0.008,
            'count': 800,
            'use_codes': ['METER', 'PERMIT', 'FREE'],
            'durations': ['2HR', '90MIN'],
            'metered': 0.6,
        },
        # Sellwood
        {
            'center': (-122.65, 45.465),
            'radius': 0.012,
            'count': 600,
            'use_codes': ['FREE', 'PERMIT'],
            'durations': ['UNLIMITED'],
            'metered': 0.1,
        },
        # St Johns
        {
            'center': (-122.755, 45.59),
            'radius': 0.01,
            'count': 400,
            'use_codes': ['FREE'],
            'durations': ['UNLIMITED'],
            'metered': 0.05,
        },
    ]

    # Spread additional parking throughout the metro area
    # Industrial areas
    for _ in range(20):
        zones.append({
            'center': (
                np.random.uniform(-122.8, -122.5),
                np.random.uniform(45.45, 45.6)
            ),
            'radius': np.random.uniform(0.005, 0.015),
            'count': np.random.randint(50, 300),
            'use_codes': ['FREE', 'PRIVATE'],
            'durations': ['UNLIMITED'],
            'metered': 0.0,
        })

    # Residential areas
    for _ in range(50):
        zones.append({
            'center': (
                np.random.uniform(-122.85, -122.45),
                np.random.uniform(45.4, 45.65)
            ),
            'radius': np.random.uniform(0.008, 0.02),
            'count': np.random.randint(30, 150),
            'use_codes': ['FREE', 'PERMIT'],
            'durations': ['UNLIMITED'],
            'metered': 0.0,
        })

    feature_id = 0
    for zone in zones:
        cx, cy = zone['center']
        r = zone['radius']

        # Filter to bbox
        if bbox:
            if cx < bbox['min_lon'] or cx > bbox['max_lon']:
                continue
            if cy < bbox['min_lat'] or cy > bbox['max_lat']:
                continue

        for _ in range(zone['count']):
            # Generate point within zone radius (gaussian distribution)
            angle = np.random.uniform(0, 2 * np.pi)
            dist = np.random.exponential(r / 2)
            dist = min(dist, r * 1.5)  # Clamp outliers

            lon = cx + dist * np.cos(angle)
            lat = cy + dist * np.sin(angle)

            # Skip if outside bbox
            if bbox:
                if lon < bbox['min_lon'] or lon > bbox['max_lon']:
                    continue
                if lat < bbox['min_lat'] or lat > bbox['max_lat']:
                    continue

            # Generate attributes
            use_code = np.random.choice(zone['use_codes'])
            duration = np.random.choice(zone['durations'])
            metered = 'Y' if np.random.random() < zone['metered'] else 'N'

            feature = {
                'type': 'Feature',
                'properties': {
                    'OBJECTID': feature_id,
                    'UseCode': use_code,
                    'ParkingDuration': duration,
                    'Metered': metered,
                    'APPZone': f"ZONE{np.random.randint(1, 20):02d}" if use_code == 'PERMIT' else None,
                    'Status': 'Active',
                },
                'geometry': {
                    'type': 'Point',
                    'coordinates': [lon, lat]
                }
            }
            features.append(feature)
            feature_id += 1

    geojson = {
        'type': 'FeatureCollection',
        'features': features
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, 'w') as f:
        json.dump(geojson, f)

    print(f"Generated {len(features)} synthetic parking spaces to {output_path}")
    print_parking_summary(features)

    return output_path


def print_parking_summary(features: list):
    """Print summary of parking data."""
    use_codes = {}
    durations = {}
    metered_count = 0

    for f in features:
        props = f.get('properties', {})

        use_code = props.get('UseCode', props.get('USECODE', 'Unknown'))
        if use_code:
            use_codes[use_code] = use_codes.get(use_code, 0) + 1

        duration = props.get('ParkingDuration', props.get('PARKINGDURATION', 'Unknown'))
        if duration:
            durations[duration] = durations.get(duration, 0) + 1

        if props.get('Metered', props.get('METERED', 'N')) == 'Y':
            metered_count += 1

    print("\nParking Summary:")
    print(f"  Total spots: {len(features)}")
    print(f"  Metered: {metered_count} ({100*metered_count/max(1,len(features)):.1f}%)")

    print("\n  By Use Code:")
    for code, count in sorted(use_codes.items(), key=lambda x: -x[1])[:10]:
        print(f"    {code}: {count}")

    print("\n  By Duration:")
    for dur, count in sorted(durations.items(), key=lambda x: -x[1])[:10]:
        print(f"    {dur}: {count}")


def main():
    parser = argparse.ArgumentParser(description="Fetch Portland parking data")
    parser.add_argument('--quick', action='store_true',
                        help='Use smaller test area (downtown only)')
    parser.add_argument('--synthetic', action='store_true',
                        help='Generate synthetic data (skip API)')
    parser.add_argument('--force', action='store_true',
                        help='Re-download even if file exists')
    args = parser.parse_args()

    bbox = QUICK_BBOX if args.quick else PORTLAND_BBOX
    suffix = "_quick" if args.quick else ""

    output_path = DATA_DIR / f"parking_slots{suffix}.geojson"

    if args.force and output_path.exists():
        output_path.unlink()

    if args.synthetic:
        create_synthetic_parking(output_path, bbox)
    else:
        fetch_parking_data(bbox, output_path)


if __name__ == "__main__":
    main()
