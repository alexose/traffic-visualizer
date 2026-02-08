#!/usr/bin/env python3
"""
Generate simplified agent data for fast simulation with diverse trip types.

Agents are defined by:
- home_zone (u16)
- dest_zone (u16) - destination (work, store, hospital, etc.)
- home_node (u32)
- dest_node (u32)
- departure_time (u16) - minutes from midnight
- return_time (u16) - minutes from midnight
- trip_type (u8)

Total: 17 bytes per agent
"""

import argparse
import struct
from pathlib import Path
import numpy as np
from tqdm import tqdm
from trip_types import TRIP_TYPES, sample_trip_type, get_trip_times
from trip_types import (
    DEST_RESIDENTIAL, DEST_COMMERCIAL, DEST_RETAIL, DEST_INDUSTRIAL,
    DEST_HEALTHCARE, DEST_EDUCATION, DEST_ENTERTAINMENT, DEST_AIRPORT,
    DEST_RECREATION, DEST_WORSHIP,
    DEST_EXTERNAL_I5_NORTH, DEST_EXTERNAL_I5_SOUTH, DEST_EXTERNAL_I84_EAST,
    DEST_EXTERNAL_I205_NORTH, DEST_EXTERNAL_I205_SOUTH,
    DEST_EXTERNAL_US26_WEST, DEST_EXTERNAL_US26_EAST
)
from through_traffic import (
    load_network_binary, identify_highway_entries, get_entry_node,
    print_entry_summary
)

DATA_DIR = Path(__file__).parent.parent / "data"
PROCESSED_DIR = DATA_DIR / "processed"

# Portland Airport (PDX) approximate coordinates
PDX_LON = -122.5975
PDX_LAT = 45.5898

# Map trip type destination codes to cell types
# Cell types: 0=residential, 1=commercial, 2=industrial
DEST_TO_CELL_TYPE = {
    DEST_RESIDENTIAL: 0,
    DEST_COMMERCIAL: 1,
    DEST_RETAIL: 1,       # retail mapped to commercial
    DEST_INDUSTRIAL: 2,
    DEST_HEALTHCARE: 1,   # healthcare mapped to commercial
    DEST_EDUCATION: 1,    # schools mapped to commercial
    DEST_ENTERTAINMENT: 1,  # entertainment mapped to commercial
    DEST_AIRPORT: None,   # special handling
    DEST_RECREATION: 0,   # parks often near residential
    DEST_WORSHIP: 0,      # churches often near residential
    # External boundary points (special handling)
    DEST_EXTERNAL_I5_NORTH: None,
    DEST_EXTERNAL_I5_SOUTH: None,
    DEST_EXTERNAL_I84_EAST: None,
    DEST_EXTERNAL_I205_NORTH: None,
    DEST_EXTERNAL_I205_SOUTH: None,
    DEST_EXTERNAL_US26_WEST: None,
    DEST_EXTERNAL_US26_EAST: None,
}

# All external destination codes
EXTERNAL_DEST_CODES = {
    DEST_EXTERNAL_I5_NORTH, DEST_EXTERNAL_I5_SOUTH, DEST_EXTERNAL_I84_EAST,
    DEST_EXTERNAL_I205_NORTH, DEST_EXTERNAL_I205_SOUTH,
    DEST_EXTERNAL_US26_WEST, DEST_EXTERNAL_US26_EAST
}

# Trip type name to ID for binary encoding
TRIP_TYPE_IDS = {name: i for i, name in enumerate(TRIP_TYPES.keys())}


def load_routes_info(quick: bool = False):
    """Load zone info from routes file."""
    suffix = "_quick" if quick else ""
    routes_path = PROCESSED_DIR / f"routes{suffix}.bin"

    if not routes_path.exists():
        print(f"Routes file not found: {routes_path}")
        print("Run precompute_routes.py first")
        return None, None

    with open(routes_path, 'rb') as f:
        magic = f.read(4)
        if magic != b'ROUT':
            raise ValueError(f"Invalid routes magic: {magic}")

        version, num_zones, num_routes, num_nodes = struct.unpack('<IIII', f.read(16))

        # Read zones
        zones = []
        for _ in range(num_zones):
            lon, lat = struct.unpack('<ff', f.read(8))
            rep_node = struct.unpack('<I', f.read(4))[0]
            zones.append({'lon': lon, 'lat': lat, 'node': rep_node})

        # Read node-to-zone mapping
        node_to_zone = []
        for _ in range(num_nodes):
            zone_id = struct.unpack('<H', f.read(2))[0]
            node_to_zone.append(zone_id)

    print(f"Loaded {num_zones} zones")
    return zones, node_to_zone


def load_cells(quick: bool = False):
    """Load cell data to determine residential/commercial zones."""
    suffix = "_quick" if quick else ""
    cells_path = PROCESSED_DIR / f"cells{suffix}.bin"

    if not cells_path.exists():
        return None

    cells = []
    with open(cells_path, 'rb') as f:
        magic = f.read(4)
        if magic != b'CELL':
            return None

        version, num_cells = struct.unpack('<II', f.read(8))

        for _ in range(num_cells):
            buf = f.read(15)
            lon = struct.unpack('<f', buf[0:4])[0]
            lat = struct.unpack('<f', buf[4:8])[0]
            cell_type = buf[8]
            capacity = struct.unpack('<H', buf[9:11])[0]
            network_node = struct.unpack('<I', buf[11:15])[0]
            cells.append({
                'lon': lon, 'lat': lat,
                'type': cell_type,
                'capacity': capacity,
                'node': network_node
            })

    return cells


def classify_zones(zones, cells, node_to_zone):
    """Classify zones by cell type capacity."""
    zone_capacity = {
        0: np.zeros(len(zones)),  # residential
        1: np.zeros(len(zones)),  # commercial
        2: np.zeros(len(zones)),  # industrial
    }

    if cells:
        for cell in cells:
            node = cell['node']
            if node < len(node_to_zone):
                zone_id = node_to_zone[node]
                cell_type = cell['type']
                if cell_type in zone_capacity:
                    zone_capacity[cell_type][zone_id] += cell['capacity']

    # If no cell data, distribute evenly
    for cell_type in zone_capacity:
        if zone_capacity[cell_type].sum() == 0:
            zone_capacity[cell_type] = np.ones(len(zones))

    return zone_capacity


def find_airport_zone(zones):
    """Find the zone closest to PDX airport."""
    best_zone = 0
    best_dist = float('inf')

    for i, zone in enumerate(zones):
        dist = (zone['lon'] - PDX_LON)**2 + (zone['lat'] - PDX_LAT)**2
        if dist < best_dist:
            best_dist = dist
            best_zone = i

    return best_zone


def get_destination_zone(trip_info, home_zone, zones, zone_capacity, airport_zone, rng):
    """Select destination zone based on trip type configuration."""
    num_zones = len(zones)
    dest_type = trip_info['dest']
    strategy = trip_info['dest_strategy']

    # Map dest_type to cell_type for capacity lookup
    cell_type = DEST_TO_CELL_TYPE.get(dest_type, 1)

    # Special case: airport
    if dest_type == DEST_AIRPORT:
        return airport_zone

    # Get base probabilities from capacity
    if cell_type is not None:
        probs = zone_capacity[cell_type].copy()
    else:
        probs = np.ones(num_zones)

    # Ensure non-zero probabilities
    probs = np.maximum(probs, 0.01)

    home_lon = zones[home_zone]['lon']
    home_lat = zones[home_zone]['lat']
    zone_lons = np.array([z['lon'] for z in zones])
    zone_lats = np.array([z['lat'] for z in zones])

    if strategy == 'nearest':
        # Weight heavily by proximity
        distances = np.sqrt((zone_lons - home_lon)**2 + (zone_lats - home_lat)**2)
        distance_weights = 1.0 / (distances + 0.001) ** 3
        probs = probs * distance_weights

    elif strategy == 'weighted_distance':
        # Balance capacity with distance decay
        distances = np.sqrt((zone_lons - home_lon)**2 + (zone_lats - home_lat)**2)
        distance_weights = 1.0 / (distances + 0.01) ** 1.2
        probs = probs * distance_weights

    elif strategy == 'random':
        # Pure capacity-based, no distance bias
        pass

    elif strategy == 'specific':
        # This would be for things like airport, already handled above
        pass

    # Normalize
    probs /= probs.sum()

    return rng.choice(num_zones, p=probs)


def generate_agents(num_agents: int, zones, cells, node_to_zone, zone_capacity,
                    boundary_entries=None, seed: int = 42):
    """Generate agent data with diverse trip types.

    Args:
        num_agents: Number of agents to generate
        zones: List of zone dictionaries
        cells: List of cell dictionaries
        node_to_zone: Mapping from node ID to zone ID
        zone_capacity: Dict mapping cell type to zone capacity arrays
        boundary_entries: Dict mapping external dest codes to BoundaryEntry objects
        seed: Random seed
    """
    rng = np.random.default_rng(seed)

    num_zones = len(zones)

    # Find special destinations
    airport_zone = find_airport_zone(zones)
    print(f"Airport zone: {airport_zone} at ({zones[airport_zone]['lon']:.4f}, {zones[airport_zone]['lat']:.4f})")

    # Print boundary entry summary if available
    if boundary_entries:
        print(f"\nBoundary entries available for through-traffic:")
        for code, entry in boundary_entries.items():
            print(f"  {entry.name}: {len(entry.node_ids)} entry nodes")

    # Build cell lists by zone and type
    cells_by_zone_type = {
        (z, t): [] for z in range(num_zones) for t in range(3)
    }

    if cells:
        for i, cell in enumerate(cells):
            node = cell['node']
            if node < len(node_to_zone):
                zone_id = node_to_zone[node]
                cell_type = cell['type']
                if cell_type < 3:
                    cells_by_zone_type[(zone_id, cell_type)].append((i, cell['node'], cell['capacity']))

    # Normalize residential capacity to probabilities for home selection
    res_probs = zone_capacity[0] / zone_capacity[0].sum()

    # Pre-allocate arrays
    home_zones = np.zeros(num_agents, dtype=np.uint16)
    dest_zones = np.zeros(num_agents, dtype=np.uint16)
    home_nodes = np.zeros(num_agents, dtype=np.uint32)
    dest_nodes = np.zeros(num_agents, dtype=np.uint32)
    departure_times = np.zeros(num_agents, dtype=np.uint16)
    return_times = np.zeros(num_agents, dtype=np.uint16)
    trip_type_ids = np.zeros(num_agents, dtype=np.uint8)

    # Sample trip types for all agents first
    print("Sampling trip types...")
    trip_types = [sample_trip_type(rng) for _ in range(num_agents)]

    # Count trip types
    type_counts = {}
    for tt in trip_types:
        type_counts[tt] = type_counts.get(tt, 0) + 1

    print("\nTrip type distribution:")
    for tt, count in sorted(type_counts.items(), key=lambda x: -x[1])[:10]:
        pct = count / num_agents * 100
        print(f"  {tt}: {count} ({pct:.1f}%)")
    print(f"  ... and {len(type_counts) - 10} more types\n")

    # Sample home zones based on residential capacity
    print("Assigning home zones...")
    home_zones = rng.choice(num_zones, size=num_agents, p=res_probs).astype(np.uint16)

    # Assign destinations based on trip type
    print("Assigning destinations based on trip types...")
    for i in tqdm(range(num_agents)):
        trip_type = trip_types[i]
        trip_info = TRIP_TYPES[trip_type]

        # For through-traffic with base_type, use base type's ID for coloring
        # Set bit 7 (0x80) as through-traffic flag
        base_type = trip_info.get('base_type')
        is_through = trip_info.get('is_through_traffic', False)

        if base_type and base_type in TRIP_TYPE_IDS:
            base_id = TRIP_TYPE_IDS[base_type]
        else:
            base_id = TRIP_TYPE_IDS[trip_type]

        # Encode: bit 7 = through-traffic flag, bits 0-6 = trip type ID
        trip_type_ids[i] = base_id | (0x80 if is_through else 0)

        origin_type = trip_info['origin']
        dest_type = trip_info['dest']

        # Handle external origins (through-traffic entering the map)
        if origin_type in EXTERNAL_DEST_CODES:
            # External origin: get boundary node directly
            if boundary_entries and origin_type in boundary_entries:
                entry_node = get_entry_node(origin_type, boundary_entries, rng)
                if entry_node is not None:
                    home_nodes[i] = entry_node
                    # Assign to nearest zone for zone tracking
                    if entry_node < len(node_to_zone):
                        home_zones[i] = node_to_zone[entry_node]
                    else:
                        home_zones[i] = 0  # fallback
                else:
                    # Fallback to random residential zone
                    home_zones[i] = rng.choice(num_zones, p=res_probs)
            else:
                # No boundary entries, fallback
                home_zones[i] = rng.choice(num_zones, p=res_probs)

        elif origin_type != DEST_RESIDENTIAL:
            # Other non-residential origins (e.g., emergency_response, airport_arrival)
            origin_cell_type = DEST_TO_CELL_TYPE.get(origin_type, 0)
            if origin_type == DEST_AIRPORT:
                home_zones[i] = airport_zone
            else:
                origin_probs = zone_capacity.get(origin_cell_type, zone_capacity[0])
                origin_probs = origin_probs / origin_probs.sum()
                home_zones[i] = rng.choice(num_zones, p=origin_probs)

        # Handle external destinations (through-traffic leaving the map)
        if dest_type in EXTERNAL_DEST_CODES:
            # External destination: will assign boundary node later
            # For now, use a dummy zone that we'll override with the node
            dest_zones[i] = 0  # placeholder
        else:
            # Get destination zone normally
            dest_zones[i] = get_destination_zone(
                trip_info, home_zones[i], zones, zone_capacity, airport_zone, rng
            )

        # Get trip times
        departure_times[i], return_times[i] = get_trip_times(trip_type, rng)

    # Sample specific home/dest nodes within zones
    print("Assigning home/dest nodes...")
    for i in tqdm(range(num_agents)):
        trip_type = trip_types[i]
        trip_info = TRIP_TYPES[trip_type]

        origin_type = trip_info['origin']
        dest_type = trip_info['dest']

        # Home node
        # Skip if already assigned (external origins)
        if home_nodes[i] == 0:
            hz = home_zones[i]
            origin_cell_type = DEST_TO_CELL_TYPE.get(origin_type, 0)
            if origin_cell_type is None:
                origin_cell_type = 0

            origin_cells = cells_by_zone_type.get((hz, origin_cell_type), [])
            if origin_cells:
                capacities = np.array([c[2] for c in origin_cells], dtype=np.float64)
                capacities /= capacities.sum()
                idx = rng.choice(len(origin_cells), p=capacities)
                home_nodes[i] = origin_cells[idx][1]
            else:
                home_nodes[i] = zones[hz]['node']

        # Destination node
        if dest_type in EXTERNAL_DEST_CODES:
            # External destination: use boundary node
            if boundary_entries and dest_type in boundary_entries:
                entry_node = get_entry_node(dest_type, boundary_entries, rng)
                if entry_node is not None:
                    dest_nodes[i] = entry_node
                    # Update dest_zone to match
                    if entry_node < len(node_to_zone):
                        dest_zones[i] = node_to_zone[entry_node]
                else:
                    # Fallback to zone representative
                    dz = dest_zones[i]
                    dest_nodes[i] = zones[dz]['node']
            else:
                # No boundary entries, use a far zone
                dz = dest_zones[i]
                dest_nodes[i] = zones[dz]['node']
        else:
            # Normal destination
            dz = dest_zones[i]
            dest_cell_type = DEST_TO_CELL_TYPE.get(dest_type, 1)
            if dest_cell_type is None:
                dest_cell_type = 1

            dest_cells = cells_by_zone_type.get((dz, dest_cell_type), [])
            if dest_cells:
                capacities = np.array([c[2] for c in dest_cells], dtype=np.float64)
                capacities /= capacities.sum()
                idx = rng.choice(len(dest_cells), p=capacities)
                dest_nodes[i] = dest_cells[idx][1]
            else:
                dest_nodes[i] = zones[dz]['node']

    return home_zones, dest_zones, home_nodes, dest_nodes, departure_times, return_times, trip_type_ids


def save_agents(home_zones, dest_zones, home_nodes, dest_nodes, departure_times, return_times, trip_type_ids, output_path):
    """Save agents to binary file.

    Format (version 4 - with trip types):
    - Header: magic (4), version (4), num_agents (4)
    - Agents: [home_zone (u16), dest_zone (u16), home_node (u32), dest_node (u32),
               departure (u16), return (u16), trip_type (u8)] * num_agents
    Total: 17 bytes per agent
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    num_agents = len(home_zones)

    with open(output_path, 'wb') as f:
        f.write(b'AGNT')
        f.write(struct.pack('<I', 4))  # version 4 = with trip types
        f.write(struct.pack('<I', num_agents))

        for i in range(num_agents):
            f.write(struct.pack('<HHIIHH',
                home_zones[i],
                dest_zones[i],
                home_nodes[i],
                dest_nodes[i],
                departure_times[i],
                return_times[i]
            ))
            f.write(struct.pack('<B', trip_type_ids[i]))

    print(f"Saved {num_agents} agents to {output_path}")
    print(f"File size: {output_path.stat().st_size / 1024 / 1024:.2f} MB")


def main():
    parser = argparse.ArgumentParser(description="Generate fast simulation agents with diverse trip types")
    parser.add_argument('--quick', action='store_true', help='Use quick dataset')
    parser.add_argument('--num-agents', type=int, default=100000, help='Number of agents')
    parser.add_argument('--seed', type=int, default=42, help='Random seed')
    parser.add_argument('--through-traffic-multiplier', type=float, default=1.0,
                        help='Multiplier for through-traffic (1.0 = normal, 2.0 = double)')
    args = parser.parse_args()

    suffix = "_quick" if args.quick else ""

    # Load zone info
    zones, node_to_zone = load_routes_info(quick=args.quick)
    if zones is None:
        return

    # Load cells for zone classification and node assignment
    cells = load_cells(quick=args.quick)

    # Load network for boundary entry identification
    network_path = PROCESSED_DIR / f"network{suffix}.bin"
    boundary_entries = None
    if network_path.exists():
        print(f"\nLoading network for through-traffic boundary identification...")
        try:
            nodes, edges = load_network_binary(network_path)
            boundary_entries = identify_highway_entries(nodes, edges)
            print_entry_summary(boundary_entries, nodes)
        except Exception as e:
            print(f"Warning: Could not load boundary entries: {e}")
            print("Through-traffic agents will use fallback zones.")
    else:
        print(f"Network file not found: {network_path}")
        print("Through-traffic agents will use fallback zones.")

    # Classify zones
    zone_capacity = classify_zones(zones, cells, node_to_zone)

    print(f"\nResidential zones: {(zone_capacity[0] > 0).sum()}")
    print(f"Commercial zones: {(zone_capacity[1] > 0).sum()}")
    print(f"Industrial zones: {(zone_capacity[2] > 0).sum()}")

    # Generate agents
    home_zones, dest_zones, home_nodes, dest_nodes, departure_times, return_times, trip_type_ids = generate_agents(
        args.num_agents, zones, cells, node_to_zone, zone_capacity,
        boundary_entries=boundary_entries, seed=args.seed
    )

    # Count through-traffic agents (bit 7 = 0x80 indicates through-traffic)
    through_traffic_count = sum(1 for tt_id in trip_type_ids if tt_id & 0x80)
    print(f"\nThrough-traffic agents: {through_traffic_count} ({through_traffic_count/args.num_agents*100:.1f}%)")

    # Save
    output_path = PROCESSED_DIR / f"agents_fast{suffix}.bin"
    save_agents(home_zones, dest_zones, home_nodes, dest_nodes, departure_times, return_times, trip_type_ids, output_path)


if __name__ == "__main__":
    main()
