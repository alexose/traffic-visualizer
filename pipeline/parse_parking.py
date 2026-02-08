#!/usr/bin/env python3
"""
Parse parking data and aggregate to zones for simulation.
Outputs parking.bin with per-zone parking capacity.
"""

import argparse
import struct
import json
from pathlib import Path
import numpy as np

DATA_DIR = Path(__file__).parent.parent / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"


def load_parking_geojson(path: Path) -> list:
    """Load parking data from GeoJSON file."""
    if not path.exists():
        print(f"Parking data not found at {path}")
        print("Run fetch_parking.py first to download data")
        return []

    print(f"Loading parking data from {path}...")
    with open(path, 'r') as f:
        data = json.load(f)

    features = data.get('features', [])
    print(f"Loaded {len(features)} parking features")
    return features


def load_routes_zones(path: Path) -> tuple:
    """
    Load zone data from routes.bin to get zone grid information.

    Returns:
        (zones, num_zones) where zones is list of (lon, lat) centroids
    """
    if not path.exists():
        print(f"Routes data not found at {path}")
        return [], 0

    with open(path, 'rb') as f:
        magic = f.read(4)
        if magic != b'ROUT':
            raise ValueError(f"Invalid routes file magic: {magic}")

        version = struct.unpack('<I', f.read(4))[0]
        num_zones = struct.unpack('<I', f.read(4))[0]
        num_routes = struct.unpack('<I', f.read(4))[0]
        num_nodes = struct.unpack('<I', f.read(4))[0]

        # Read zones (12 bytes each: lon, lat, padding)
        zones = []
        for _ in range(num_zones):
            buf = f.read(12)
            lon = struct.unpack('<f', buf[0:4])[0]
            lat = struct.unpack('<f', buf[4:8])[0]
            zones.append((lon, lat))

    print(f"Loaded {num_zones} zones from routes.bin")
    return zones, num_zones


def classify_parking_type(props: dict) -> tuple:
    """
    Classify parking spot as street or off-street.

    Returns:
        (is_street, is_metered)
    """
    use_code = props.get('UseCode', props.get('USECODE', '')).upper() if props.get('UseCode') or props.get('USECODE') else ''

    # Off-street types (garages, lots)
    off_street_types = ['GARAGE', 'LOT', 'PRIVATE', 'STRUCTURE']

    is_street = True
    for ost in off_street_types:
        if ost in use_code:
            is_street = False
            break

    # Check if metered
    metered = props.get('Metered', props.get('METERED', 'N'))
    is_metered = metered == 'Y'

    return is_street, is_metered


def filter_active_parking(features: list) -> list:
    """Filter to only active parking spots."""
    active = []
    for f in features:
        props = f.get('properties', {})
        status = props.get('Status', props.get('STATUS', 'Active'))
        if status in ['Active', 'New', None, 'ACTIVE']:
            active.append(f)

    print(f"Filtered to {len(active)} active parking spots")
    return active


def assign_parking_to_zones(features: list, zones: list) -> dict:
    """
    Assign each parking spot to its nearest zone.

    Returns:
        Dict mapping zone_id -> {
            'street_spots': count,
            'offstreet_spots': count,
            'metered_spots': count,
        }
    """
    if not zones:
        print("Warning: No zones loaded, cannot aggregate parking")
        return {}

    # Build zone centroids array for spatial lookup
    zone_coords = np.array(zones)

    zone_parking = {}
    for zone_id in range(len(zones)):
        zone_parking[zone_id] = {
            'street_spots': 0,
            'offstreet_spots': 0,
            'metered_spots': 0,
        }

    for f in features:
        geom = f.get('geometry', {})
        if geom.get('type') != 'Point':
            continue

        coords = geom.get('coordinates', [])
        if len(coords) < 2:
            continue

        lon, lat = coords[0], coords[1]

        # Find nearest zone (simple Euclidean distance - OK for small areas)
        dists = np.sqrt((zone_coords[:, 0] - lon)**2 + (zone_coords[:, 1] - lat)**2)
        nearest_zone = int(np.argmin(dists))

        # Classify parking type
        props = f.get('properties', {})
        is_street, is_metered = classify_parking_type(props)

        if is_street:
            zone_parking[nearest_zone]['street_spots'] += 1
        else:
            zone_parking[nearest_zone]['offstreet_spots'] += 1

        if is_metered:
            zone_parking[nearest_zone]['metered_spots'] += 1

    return zone_parking


def export_parking_binary(zone_parking: dict, num_zones: int, output: Path):
    """
    Export parking data as compact binary file.

    Format:
    - Header: magic (4 bytes: "PARK"), version (4), num_zones (4)
    - Per zone: [street_spots: u16, offstreet_spots: u16, metered_spots: u16] * num_zones
    """
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, 'wb') as f:
        # Header
        f.write(b'PARK')
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', num_zones))

        # Per-zone data
        total_street = 0
        total_offstreet = 0
        total_metered = 0

        for zone_id in range(num_zones):
            zp = zone_parking.get(zone_id, {})
            street = min(zp.get('street_spots', 0), 65535)
            offstreet = min(zp.get('offstreet_spots', 0), 65535)
            metered = min(zp.get('metered_spots', 0), 65535)

            f.write(struct.pack('<HHH', street, offstreet, metered))

            total_street += street
            total_offstreet += offstreet
            total_metered += metered

    print(f"\nExported parking data to {output}")
    print(f"  File size: {output.stat().st_size / 1024:.2f} KB")
    print(f"\nParking Statistics:")
    print(f"  Total street parking: {total_street:,}")
    print(f"  Total off-street parking: {total_offstreet:,}")
    print(f"  Total metered: {total_metered:,}")
    print(f"  Grand total: {total_street + total_offstreet:,}")

    # Print zone distribution
    non_empty_zones = sum(1 for zp in zone_parking.values()
                         if zp.get('street_spots', 0) + zp.get('offstreet_spots', 0) > 0)
    print(f"\n  Zones with parking: {non_empty_zones} / {num_zones}")

    # Print top 10 zones by parking
    sorted_zones = sorted(zone_parking.items(),
                         key=lambda x: x[1].get('street_spots', 0) + x[1].get('offstreet_spots', 0),
                         reverse=True)[:10]
    print(f"\n  Top 10 zones by parking:")
    for zone_id, zp in sorted_zones:
        total = zp.get('street_spots', 0) + zp.get('offstreet_spots', 0)
        print(f"    Zone {zone_id}: {total} spots ({zp.get('street_spots', 0)} street, {zp.get('offstreet_spots', 0)} off-street)")


def main():
    parser = argparse.ArgumentParser(description="Parse parking data")
    parser.add_argument('--quick', action='store_true', help='Use quick dataset')
    args = parser.parse_args()

    suffix = "_quick" if args.quick else ""

    # Load parking data
    parking_path = RAW_DIR / "parking" / f"parking_slots{suffix}.geojson"
    features = load_parking_geojson(parking_path)

    if not features:
        print("No parking data to process. Run fetch_parking.py first.")
        return

    # Filter to active spots
    features = filter_active_parking(features)

    # Load zone information from routes.bin
    routes_path = PROCESSED_DIR / "routes.bin"
    zones, num_zones = load_routes_zones(routes_path)

    if not zones:
        # If no routes.bin, create a basic grid of zones
        print("No routes.bin found, creating default zone grid...")
        # Create a 20x20 grid covering Portland
        min_lon, max_lon = -122.85, -122.45
        min_lat, max_lat = 45.4, 45.65
        grid_size = 20
        zones = []
        for i in range(grid_size):
            for j in range(grid_size):
                lon = min_lon + (max_lon - min_lon) * (i + 0.5) / grid_size
                lat = min_lat + (max_lat - min_lat) * (j + 0.5) / grid_size
                zones.append((lon, lat))
        num_zones = len(zones)
        print(f"Created {num_zones} default zones")

    # Assign parking to zones
    zone_parking = assign_parking_to_zones(features, zones)

    # Export binary
    output_path = PROCESSED_DIR / f"parking{suffix}.bin"
    export_parking_binary(zone_parking, num_zones, output_path)


if __name__ == "__main__":
    main()
