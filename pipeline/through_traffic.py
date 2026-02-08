#!/usr/bin/env python3
"""
Through-traffic module for identifying highway boundary nodes and generating
external commuter traffic.

This module identifies where major highways enter/exit the simulation boundary
by finding the extreme nodes (northernmost, southernmost, etc.) on highway edges.
"""

import struct
from pathlib import Path
from typing import Dict, List, Tuple, Optional, Set
import numpy as np
from dataclasses import dataclass
from collections import defaultdict

from trip_types import (
    DEST_EXTERNAL_I5_NORTH, DEST_EXTERNAL_I5_SOUTH,
    DEST_EXTERNAL_I84_EAST, DEST_EXTERNAL_I205_NORTH,
    DEST_EXTERNAL_I205_SOUTH, DEST_EXTERNAL_US26_WEST,
    DEST_EXTERNAL_US26_EAST
)


@dataclass
class BoundaryEntry:
    """Represents an entry/exit point at the simulation boundary."""
    name: str
    dest_code: int
    node_ids: List[int]  # Node IDs at this boundary
    direction: str       # 'north', 'south', 'east', 'west'
    highway_type: int    # 0 = interstate/highway


def load_network_binary(path: Path) -> Tuple[List[Tuple[float, float]], List[dict]]:
    """Load nodes and edges from binary network file."""
    nodes = []
    edges = []

    with open(path, 'rb') as f:
        magic = f.read(4)
        if magic != b'ROAD':
            raise ValueError(f"Invalid network magic: {magic}")

        version = struct.unpack('<I', f.read(4))[0]
        num_nodes = struct.unpack('<I', f.read(4))[0]
        num_edges = struct.unpack('<I', f.read(4))[0]

        # Read nodes
        for _ in range(num_nodes):
            lon, lat = struct.unpack('<ff', f.read(8))
            nodes.append((lon, lat))

        # Read edges
        for i in range(num_edges):
            data = f.read(16)
            from_node = struct.unpack('<I', data[0:4])[0]
            to_node = struct.unpack('<I', data[4:8])[0]
            length = struct.unpack('<f', data[8:12])[0]
            speed = data[12]
            lanes = data[13]
            flags = data[14]
            road_type = data[15]

            edges.append({
                'id': i,
                'from': from_node,
                'to': to_node,
                'length': length,
                'speed': speed,
                'lanes': lanes,
                'road_type': road_type,
            })

    return nodes, edges


def find_network_bounds(nodes: List[Tuple[float, float]]) -> Tuple[float, float, float, float]:
    """Find the bounding box of the network."""
    lons = [n[0] for n in nodes]
    lats = [n[1] for n in nodes]
    return min(lons), max(lons), min(lats), max(lats)


def find_highway_boundary_nodes(
    nodes: List[Tuple[float, float]],
    edges: List[dict],
    boundary_margin: float = 0.03  # ~3km from edge (increased for reliability)
) -> Dict[str, List[Tuple[int, float, float]]]:
    """
    Find highway nodes at the boundary of the network.

    Groups nodes by their approximate position to identify distinct highway corridors.

    Returns:
        Dict with 'north', 'south', 'east', 'west' keys, each containing
        list of (node_id, lon, lat) tuples.
    """
    min_lon, max_lon, min_lat, max_lat = find_network_bounds(nodes)

    print(f"  Looking for highway nodes within {boundary_margin} degrees of boundary...")

    # Find all nodes on highway edges
    highway_nodes = set()
    highway_node_edges = defaultdict(list)  # node_id -> list of edge indices

    for edge in edges:
        if edge['road_type'] == 0:  # Highway
            highway_nodes.add(edge['from'])
            highway_nodes.add(edge['to'])
            highway_node_edges[edge['from']].append(edge['id'])
            highway_node_edges[edge['to']].append(edge['id'])

    print(f"  Found {len(highway_nodes)} highway nodes total")

    # Categorize boundary nodes by direction
    boundary_nodes = {
        'north': [],
        'south': [],
        'east': [],
        'west': []
    }

    for node_id in highway_nodes:
        if node_id >= len(nodes):
            continue
        lon, lat = nodes[node_id]

        # Check if near boundary
        if lat >= max_lat - boundary_margin:
            boundary_nodes['north'].append((node_id, lon, lat))
        if lat <= min_lat + boundary_margin:
            boundary_nodes['south'].append((node_id, lon, lat))
        if lon >= max_lon - boundary_margin:
            boundary_nodes['east'].append((node_id, lon, lat))
        if lon <= min_lon + boundary_margin:
            boundary_nodes['west'].append((node_id, lon, lat))

    print(f"  Boundary nodes found: north={len(boundary_nodes['north'])}, "
          f"south={len(boundary_nodes['south'])}, "
          f"east={len(boundary_nodes['east'])}, "
          f"west={len(boundary_nodes['west'])}")

    return boundary_nodes


def find_extreme_highway_nodes_fallback(
    nodes: List[Tuple[float, float]],
    edges: List[dict]
) -> Dict[str, List[Tuple[int, float, float]]]:
    """
    Fallback: Find the most extreme highway nodes in each direction,
    regardless of how close they are to the boundary.

    This ensures we always find entry points even if the highway network
    doesn't extend all the way to the map edges.
    """
    # Collect all highway nodes
    highway_nodes = set()
    for edge in edges:
        if edge['road_type'] == 0:  # Highway
            highway_nodes.add(edge['from'])
            highway_nodes.add(edge['to'])

    if not highway_nodes:
        print("  WARNING: No highway edges found in network!")
        return {'north': [], 'south': [], 'east': [], 'west': []}

    # Get coordinates for all highway nodes
    hw_with_coords = [(n, nodes[n][0], nodes[n][1]) for n in highway_nodes if n < len(nodes)]

    if not hw_with_coords:
        return {'north': [], 'south': [], 'east': [], 'west': []}

    # Find nodes in each direction by taking top N most extreme
    num_nodes_per_direction = 10

    # North: highest latitude
    north_sorted = sorted(hw_with_coords, key=lambda x: x[2], reverse=True)
    north_nodes = north_sorted[:num_nodes_per_direction]

    # South: lowest latitude
    south_sorted = sorted(hw_with_coords, key=lambda x: x[2])
    south_nodes = south_sorted[:num_nodes_per_direction]

    # East: highest longitude
    east_sorted = sorted(hw_with_coords, key=lambda x: x[1], reverse=True)
    east_nodes = east_sorted[:num_nodes_per_direction]

    # West: lowest longitude
    west_sorted = sorted(hw_with_coords, key=lambda x: x[1])
    west_nodes = west_sorted[:num_nodes_per_direction]

    print(f"  Fallback found: north={len(north_nodes)}, south={len(south_nodes)}, "
          f"east={len(east_nodes)}, west={len(west_nodes)}")

    return {
        'north': north_nodes,
        'south': south_nodes,
        'east': east_nodes,
        'west': west_nodes
    }


def find_corridor_nodes(
    nodes: List[Tuple[float, float]],
    edges: List[dict],
    lon_min: float,
    lon_max: float,
    direction: str  # 'north' or 'south'
) -> List[Tuple[int, float, float]]:
    """
    Find highway nodes in a specific longitude corridor, returning the most
    extreme ones in the given direction.
    """
    # Find highway nodes in the corridor
    corridor_nodes = set()
    for edge in edges:
        if edge['road_type'] == 0:  # Highway
            for node_id in [edge['from'], edge['to']]:
                if node_id < len(nodes):
                    lon, lat = nodes[node_id]
                    if lon_min <= lon <= lon_max:
                        corridor_nodes.add(node_id)

    if not corridor_nodes:
        return []

    # Get coordinates
    with_coords = [(n, nodes[n][0], nodes[n][1]) for n in corridor_nodes]

    # Sort by latitude
    if direction == 'north':
        sorted_nodes = sorted(with_coords, key=lambda x: x[2], reverse=True)
    else:  # south
        sorted_nodes = sorted(with_coords, key=lambda x: x[2])

    return sorted_nodes[:10]


def cluster_boundary_nodes(boundary_nodes: List[Tuple[int, float, float]],
                           direction: str,
                           cluster_threshold: float = 0.02) -> List[List[int]]:
    """
    Cluster boundary nodes that are near each other into distinct corridors.

    For north/south boundaries, cluster by longitude.
    For east/west boundaries, cluster by latitude.
    """
    if not boundary_nodes:
        return []

    # Sort by the relevant coordinate
    if direction in ('north', 'south'):
        # Cluster by longitude
        sorted_nodes = sorted(boundary_nodes, key=lambda x: x[1])
        coord_idx = 1  # longitude
    else:
        # Cluster by latitude
        sorted_nodes = sorted(boundary_nodes, key=lambda x: x[2])
        coord_idx = 2  # latitude

    clusters = []
    current_cluster = [sorted_nodes[0]]

    for i in range(1, len(sorted_nodes)):
        prev_coord = sorted_nodes[i-1][coord_idx]
        curr_coord = sorted_nodes[i][coord_idx]

        if abs(curr_coord - prev_coord) < cluster_threshold:
            current_cluster.append(sorted_nodes[i])
        else:
            clusters.append(current_cluster)
            current_cluster = [sorted_nodes[i]]

    clusters.append(current_cluster)

    return clusters


def find_extreme_nodes(cluster: List[Tuple[int, float, float]],
                       direction: str,
                       nodes: List[Tuple[float, float]]) -> List[int]:
    """
    Find the most extreme node(s) in a cluster.

    For 'north' boundary, find the node with highest latitude.
    For 'south' boundary, find the node with lowest latitude.
    For 'east' boundary, find the node with highest longitude.
    For 'west' boundary, find the node with lowest longitude.
    """
    if not cluster:
        return []

    if direction == 'north':
        # Find northernmost (highest latitude)
        extreme = max(cluster, key=lambda x: x[2])
    elif direction == 'south':
        # Find southernmost (lowest latitude)
        extreme = min(cluster, key=lambda x: x[2])
    elif direction == 'east':
        # Find easternmost (highest longitude)
        extreme = max(cluster, key=lambda x: x[1])
    elif direction == 'west':
        # Find westernmost (lowest longitude)
        extreme = min(cluster, key=lambda x: x[1])
    else:
        return []

    # Return node ID and a few nearby nodes for variety
    node_id = extreme[0]

    # Also include nearby nodes in the cluster for routing variety
    nearby = [n[0] for n in cluster if n[0] != node_id][:3]

    return [node_id] + nearby


def identify_highway_entries(
    nodes: List[Tuple[float, float]],
    edges: List[dict]
) -> Dict[int, BoundaryEntry]:
    """
    Identify highway entry/exit points by finding extreme highway nodes
    at each boundary.

    This approach finds the actual northernmost/southernmost highway nodes
    rather than using approximate lat/lon ranges.
    """
    min_lon, max_lon, min_lat, max_lat = find_network_bounds(nodes)

    # Define corridor longitude ranges for Portland interstates
    # I-5 curves west as it goes south towards Salem, so we use a wider range
    I5_LON_MIN, I5_LON_MAX = -122.90, -122.55      # I-5 (widens to capture southern curve)
    I205_LON_MIN, I205_LON_MAX = -122.60, -122.40  # I-205 through east Portland

    entries = {}

    # --- Direct corridor detection for I-5 and I-205 ---
    # This is more reliable than general boundary detection

    # I-5 North (Vancouver)
    i5_north = find_corridor_nodes(nodes, edges, I5_LON_MIN, I5_LON_MAX, 'north')
    if i5_north:
        node_ids = [n[0] for n in i5_north[:5]]
        entries[DEST_EXTERNAL_I5_NORTH] = BoundaryEntry(
            name="I-5 North (Vancouver)",
            dest_code=DEST_EXTERNAL_I5_NORTH,
            node_ids=node_ids,
            direction='north',
            highway_type=0
        )
        print(f"  I-5 North corridor: {len(node_ids)} nodes, northernmost at lat {i5_north[0][2]:.4f}")

    # I-5 South (Salem)
    i5_south = find_corridor_nodes(nodes, edges, I5_LON_MIN, I5_LON_MAX, 'south')
    if i5_south:
        node_ids = [n[0] for n in i5_south[:5]]
        entries[DEST_EXTERNAL_I5_SOUTH] = BoundaryEntry(
            name="I-5 South (Salem)",
            dest_code=DEST_EXTERNAL_I5_SOUTH,
            node_ids=node_ids,
            direction='south',
            highway_type=0
        )
        print(f"  I-5 South corridor: {len(node_ids)} nodes, southernmost at lat {i5_south[0][2]:.4f}")

    # I-205 North (Vancouver)
    i205_north = find_corridor_nodes(nodes, edges, I205_LON_MIN, I205_LON_MAX, 'north')
    if i205_north:
        node_ids = [n[0] for n in i205_north[:5]]
        entries[DEST_EXTERNAL_I205_NORTH] = BoundaryEntry(
            name="I-205 North (Vancouver)",
            dest_code=DEST_EXTERNAL_I205_NORTH,
            node_ids=node_ids,
            direction='north',
            highway_type=0
        )
        print(f"  I-205 North corridor: {len(node_ids)} nodes, northernmost at lat {i205_north[0][2]:.4f}")

    # I-205 South (Oregon City)
    i205_south = find_corridor_nodes(nodes, edges, I205_LON_MIN, I205_LON_MAX, 'south')
    if i205_south:
        node_ids = [n[0] for n in i205_south[:5]]
        entries[DEST_EXTERNAL_I205_SOUTH] = BoundaryEntry(
            name="I-205 South (Oregon City)",
            dest_code=DEST_EXTERNAL_I205_SOUTH,
            node_ids=node_ids,
            direction='south',
            highway_type=0
        )
        print(f"  I-205 South corridor: {len(node_ids)} nodes, southernmost at lat {i205_south[0][2]:.4f}")

    # --- General boundary detection for other highways (I-84, US-26) ---
    # Find all highway boundary nodes
    boundary_nodes = find_highway_boundary_nodes(nodes, edges)

    # If no boundary nodes found with default margin, try finding the most extreme highway nodes
    if not any(boundary_nodes.values()):
        print("  No boundary nodes found with margin, using extreme highway nodes instead...")
        boundary_nodes = find_extreme_highway_nodes_fallback(nodes, edges)

    # Process eastern boundary (I-84 East, US-26 East)
    # (I-5 and I-205 already handled above via corridor detection)
    if boundary_nodes['east']:
        east_clusters = cluster_boundary_nodes(boundary_nodes['east'], 'east')

        # Sort clusters by latitude (south to north)
        east_clusters.sort(key=lambda c: sum(n[2] for n in c) / len(c))

        for i, cluster in enumerate(east_clusters):
            avg_lat = sum(n[2] for n in cluster) / len(cluster)
            extreme_nodes = find_extreme_nodes(cluster, 'east', nodes)

            if not extreme_nodes:
                continue

            # I-84 is more northern (along Columbia), US-26 is southern
            if avg_lat > 45.5:
                dest_code = DEST_EXTERNAL_I84_EAST
                name = "I-84 East (Gorge)"
            else:
                dest_code = DEST_EXTERNAL_US26_EAST
                name = "US-26 East (Mt Hood)"

            if dest_code not in entries:
                entries[dest_code] = BoundaryEntry(
                    name=name,
                    dest_code=dest_code,
                    node_ids=extreme_nodes,
                    direction='east',
                    highway_type=0
                )
            else:
                entries[dest_code].node_ids.extend(extreme_nodes)

    # Process western boundary (US-26 West)
    if boundary_nodes['west']:
        west_clusters = cluster_boundary_nodes(boundary_nodes['west'], 'west')

        for cluster in west_clusters:
            extreme_nodes = find_extreme_nodes(cluster, 'west', nodes)

            if not extreme_nodes:
                continue

            entries[DEST_EXTERNAL_US26_WEST] = BoundaryEntry(
                name="US-26 West (Coast)",
                dest_code=DEST_EXTERNAL_US26_WEST,
                node_ids=extreme_nodes,
                direction='west',
                highway_type=0
            )

    return entries


def get_entry_node(dest_code: int, entries: Dict[int, BoundaryEntry], rng=None) -> Optional[int]:
    """Get a random node ID for a given external destination code."""
    if rng is None:
        rng = np.random.default_rng()

    if dest_code not in entries:
        return None

    entry = entries[dest_code]
    if not entry.node_ids:
        return None

    return rng.choice(entry.node_ids)


def print_entry_summary(entries: Dict[int, BoundaryEntry], nodes: List[Tuple[float, float]]):
    """Print summary of identified boundary entries."""
    print("\nBoundary Entry Points:")
    print("=" * 70)

    for dest_code, entry in sorted(entries.items()):
        if entry.node_ids:
            # Get coordinates of entry nodes
            coords = [(nodes[n][0], nodes[n][1]) for n in entry.node_ids if n < len(nodes)]
            if coords:
                avg_lon = sum(c[0] for c in coords) / len(coords)
                avg_lat = sum(c[1] for c in coords) / len(coords)

                # Find the most extreme node
                if entry.direction == 'north':
                    extreme = max(coords, key=lambda c: c[1])
                elif entry.direction == 'south':
                    extreme = min(coords, key=lambda c: c[1])
                elif entry.direction == 'east':
                    extreme = max(coords, key=lambda c: c[0])
                else:  # west
                    extreme = min(coords, key=lambda c: c[0])

                print(f"  {entry.name:30s} ({entry.direction:5s})")
                print(f"    Nodes: {len(entry.node_ids):3d}, extreme: ({extreme[0]:.4f}, {extreme[1]:.4f})")
        else:
            print(f"  {entry.name:30s}: NO NODES FOUND")

    print("=" * 70)


def main():
    """Test boundary identification on the network."""
    data_dir = Path(__file__).parent.parent / "data"
    network_path = data_dir / "processed" / "network.bin"

    if not network_path.exists():
        print(f"Network file not found: {network_path}")
        print("Run parse_network.py first")
        return

    print(f"Loading network from {network_path}...")
    nodes, edges = load_network_binary(network_path)
    print(f"Loaded {len(nodes)} nodes, {len(edges)} edges")

    # Count edges by road type
    road_type_counts = defaultdict(int)
    for e in edges:
        road_type_counts[e['road_type']] += 1

    print(f"\nEdges by road type:")
    for rt, count in sorted(road_type_counts.items()):
        type_name = {0: 'highway', 1: 'arterial', 2: 'collector', 3: 'local'}.get(rt, f'type_{rt}')
        print(f"  {type_name} (type {rt}): {count}")

    highway_edges = [e for e in edges if e['road_type'] == 0]
    print(f"\nTotal highway edges: {len(highway_edges)}")

    # Find bounds
    min_lon, max_lon, min_lat, max_lat = find_network_bounds(nodes)
    print(f"\nNetwork bounds:")
    print(f"  Longitude: {min_lon:.4f} to {max_lon:.4f}")
    print(f"  Latitude:  {min_lat:.4f} to {max_lat:.4f}")

    # Find extreme highway nodes (regardless of boundary margin)
    highway_nodes = set()
    for edge in edges:
        if edge['road_type'] == 0:
            highway_nodes.add(edge['from'])
            highway_nodes.add(edge['to'])

    if highway_nodes:
        hw_lats = [nodes[n][1] for n in highway_nodes if n < len(nodes)]
        hw_lons = [nodes[n][0] for n in highway_nodes if n < len(nodes)]
        print(f"\nHighway node extent:")
        print(f"  Longitude: {min(hw_lons):.4f} to {max(hw_lons):.4f}")
        print(f"  Latitude:  {min(hw_lats):.4f} to {max(hw_lats):.4f}")

        # Show northernmost highway nodes
        hw_with_coords = [(n, nodes[n][0], nodes[n][1]) for n in highway_nodes if n < len(nodes)]
        hw_with_coords.sort(key=lambda x: x[2], reverse=True)  # Sort by lat descending
        print(f"\nNorthernmost highway nodes:")
        for node_id, lon, lat in hw_with_coords[:5]:
            print(f"  Node {node_id}: ({lon:.5f}, {lat:.5f})")

        # Show southernmost
        hw_with_coords.sort(key=lambda x: x[2])  # Sort by lat ascending
        print(f"\nSouthernmost highway nodes:")
        for node_id, lon, lat in hw_with_coords[:5]:
            print(f"  Node {node_id}: ({lon:.5f}, {lat:.5f})")

    # Identify entries
    print("\n--- Identifying boundary entries ---")
    entries = identify_highway_entries(nodes, edges)
    print_entry_summary(entries, nodes)

    # Print actual node coordinates for verification
    if entries:
        print("\nNode details:")
        for dest_code, entry in entries.items():
            print(f"\n{entry.name}:")
            for node_id in entry.node_ids[:5]:  # First 5 nodes
                if node_id < len(nodes):
                    lon, lat = nodes[node_id]
                    print(f"  Node {node_id}: ({lon:.5f}, {lat:.5f})")


if __name__ == "__main__":
    main()
