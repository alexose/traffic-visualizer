#!/usr/bin/env python3
"""
Parse OSM road network into graph structure and export as binary.
"""

import argparse
import struct
from pathlib import Path
from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional, Set
import numpy as np
from tqdm import tqdm

from detect_bottlenecks import detect_all_bottlenecks, print_bottleneck_summary

try:
    import osmium
except ImportError:
    print("Please install osmium: pip install osmium")
    raise

DATA_DIR = Path(__file__).parent.parent / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"


@dataclass
class Node:
    id: int
    lon: float
    lat: float


@dataclass
class Edge:
    id: int
    from_node: int
    to_node: int
    length: float  # meters
    speed_limit: int  # km/h
    lanes: int
    oneway: bool
    road_type: int  # 0=highway, 1=arterial, 2=collector, 3=local
    is_bottleneck: bool = False  # True if this edge is a lane drop or merge point


# Road type classification
ROAD_TYPES = {
    'motorway': 0, 'motorway_link': 0, 'trunk': 0, 'trunk_link': 0,
    'primary': 1, 'primary_link': 1, 'secondary': 1, 'secondary_link': 1,
    'tertiary': 2, 'tertiary_link': 2,
    'residential': 3, 'living_street': 3, 'unclassified': 3, 'service': 3
}

# Default speed limits by road type (km/h)
DEFAULT_SPEEDS = {0: 100, 1: 60, 2: 45, 3: 40}

# Default lanes by road type (old simple mapping, kept for fallback)
DEFAULT_LANES = {0: 2, 1: 2, 2: 1, 3: 1}

# Better default lanes by highway classification (total lanes, both directions)
# These are realistic defaults based on typical road configurations
DEFAULT_LANES_BY_CLASS = {
    'motorway': 4,       # Major interstate highways typically 4+ lanes per direction
    'motorway_link': 2,  # On/off ramps
    'trunk': 3,          # Major highways (US routes)
    'trunk_link': 1,     # Trunk ramps
    'primary': 2,        # Primary arterials
    'primary_link': 1,   # Primary turns
    'secondary': 2,      # Secondary arterials
    'secondary_link': 1, # Secondary turns
    'tertiary': 2,       # Collector roads
    'tertiary_link': 1,  # Tertiary turns
    'residential': 1,    # Residential streets
    'living_street': 1,  # Shared space streets
    'unclassified': 1,   # Minor roads
    'service': 1,        # Service roads, driveways
}

# Name-based lane count overrides for known high-capacity roads
# These override the defaults for roads with specific names/refs
KNOWN_LANE_COUNTS = {
    # Oregon Interstates (per direction)
    'I-5': 4,
    'I 5': 4,
    'Interstate 5': 4,
    'I-84': 3,
    'I 84': 3,
    'Interstate 84': 3,
    'I-205': 3,
    'I 205': 3,
    'Interstate 205': 3,
    'I-405': 2,
    'I 405': 2,
    'Interstate 405': 2,
    # US Routes
    'US 26': 3,
    'US-26': 3,
    'US 30': 2,
    'US-30': 2,
    # State highways with known high capacity
    'OR 217': 2,
    'OR-217': 2,
    'OR 99E': 2,
    'OR-99E': 2,
    'OR 99W': 2,
    'OR-99W': 2,
}


class RoadHandler(osmium.SimpleHandler):
    """Extract road network from OSM."""

    def __init__(self):
        super().__init__()
        self.nodes: Dict[int, Tuple[float, float]] = {}
        self.ways: List[dict] = []

    def node(self, n):
        self.nodes[n.id] = (n.location.lon, n.location.lat)

    def way(self, w):
        tags = dict(w.tags)
        highway = tags.get('highway')

        if highway not in ROAD_TYPES:
            return

        # Comprehensive one-way detection
        oneway_tag = tags.get('oneway', '').lower()
        junction = tags.get('junction', '').lower()

        # Explicit one-way tags
        is_oneway = oneway_tag in ('yes', 'true', '1')

        # Reverse one-way (oneway=-1 means travel opposite to node order)
        is_reverse_oneway = oneway_tag == '-1'

        # Implicit one-way: motorways and motorway_links
        if highway in ('motorway', 'motorway_link'):
            # Motorways are one-way unless explicitly marked otherwise
            if oneway_tag not in ('no', 'false', '0'):
                is_oneway = True

        # Roundabouts are implicitly one-way
        if junction == 'roundabout':
            is_oneway = True

        self.ways.append({
            'id': w.id,
            'nodes': [n.ref for n in w.nodes],
            'highway': highway,
            'oneway': is_oneway,
            'reverse_oneway': is_reverse_oneway,  # Nodes need to be reversed
            'maxspeed': self._parse_speed(tags.get('maxspeed')),
            'lanes': self._parse_lanes(tags.get('lanes')),
            # Phase 2: Directional lane data
            'lanes_forward': self._parse_lanes(tags.get('lanes:forward')),
            'lanes_backward': self._parse_lanes(tags.get('lanes:backward')),
            # For name-based overrides
            'name': tags.get('name', ''),
            'ref': tags.get('ref', ''),
        })

    def _parse_speed(self, speed_str: Optional[str]) -> Optional[int]:
        if not speed_str:
            return None
        try:
            if 'mph' in speed_str:
                return int(float(speed_str.replace('mph', '').strip()) * 1.609)
            return int(speed_str)
        except ValueError:
            return None

    def _parse_lanes(self, lanes_str: Optional[str]) -> Optional[int]:
        if not lanes_str:
            return None
        try:
            return int(lanes_str)
        except ValueError:
            return None


def get_lane_count_for_way(way: dict) -> Tuple[int, int]:
    """
    Determine lane counts for forward and backward directions.

    Returns: (forward_lanes, backward_lanes)
    For one-way roads, backward_lanes will be 0.
    """
    highway = way['highway']
    oneway = way['oneway']
    name = way.get('name', '')
    ref = way.get('ref', '')

    # Check for directional lane data first (most accurate)
    lanes_forward = way.get('lanes_forward')
    lanes_backward = way.get('lanes_backward')
    total_lanes = way.get('lanes')

    # Check for name-based override
    override_lanes = None
    for pattern, lane_count in KNOWN_LANE_COUNTS.items():
        if pattern in name or pattern in ref:
            override_lanes = lane_count
            break

    # If we have explicit directional data, use it
    if lanes_forward is not None:
        fwd = lanes_forward
    elif override_lanes is not None:
        fwd = override_lanes
    elif total_lanes is not None:
        # Split total lanes between directions
        if oneway:
            fwd = total_lanes
        else:
            # For two-way roads, give slightly more to forward (odd lanes go forward)
            fwd = (total_lanes + 1) // 2
    else:
        # Use highway class defaults
        default = DEFAULT_LANES_BY_CLASS.get(highway, 1)
        if oneway:
            fwd = default
        else:
            fwd = (default + 1) // 2

    # Backward lanes (only for two-way roads)
    if oneway:
        bwd = 0
    elif lanes_backward is not None:
        bwd = lanes_backward
    elif override_lanes is not None:
        bwd = override_lanes
    elif total_lanes is not None:
        bwd = total_lanes // 2
    else:
        default = DEFAULT_LANES_BY_CLASS.get(highway, 1)
        bwd = default // 2

    # Ensure at least 1 lane in each active direction
    fwd = max(1, fwd)
    if not oneway:
        bwd = max(1, bwd)

    return (fwd, bwd)


def haversine_distance(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Calculate distance in meters between two points."""
    R = 6371000  # Earth radius in meters

    lat1, lat2 = np.radians(lat1), np.radians(lat2)
    dlat = lat2 - lat1
    dlon = np.radians(lon2 - lon1)

    a = np.sin(dlat/2)**2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon/2)**2
    c = 2 * np.arcsin(np.sqrt(a))

    return R * c


def find_dead_ends_and_orphans(edges: List[Edge], num_nodes: int) -> Tuple[Set[int], Set[int]]:
    """
    Find dead-end nodes (have incoming but no outgoing edges on highways)
    and orphan start nodes (have outgoing but no incoming edges on highways).

    Returns: (dead_ends, orphan_starts)
    """
    incoming = set()
    outgoing = set()

    for edge in edges:
        if edge.road_type == 0:  # Only check highways
            incoming.add(edge.to_node)
            outgoing.add(edge.from_node)

    dead_ends = incoming - outgoing  # Have incoming but no outgoing
    orphan_starts = outgoing - incoming  # Have outgoing but no incoming

    return dead_ends, orphan_starts


def snap_dead_ends_to_orphans(nodes: List[Node], edges: List[Edge],
                               snap_distance: float = 50.0) -> List[Edge]:
    """
    Fix connectivity gaps by connecting dead-end nodes to nearby orphan start nodes.

    Instead of merging nodes, we add short connecting edges.
    This preserves the graph structure while fixing routing.

    Returns: list of additional edges to add
    """
    dead_ends, orphan_starts = find_dead_ends_and_orphans(edges, len(nodes))

    if not dead_ends or not orphan_starts:
        return []

    print(f"  Found {len(dead_ends)} highway dead-ends and {len(orphan_starts)} orphan starts")

    # Build spatial index for orphan starts
    cell_size = snap_distance / 111000  # degrees
    grid = {}
    for node_id in orphan_starts:
        lon, lat = nodes[node_id].lon, nodes[node_id].lat
        cx = int(lon / cell_size)
        cy = int(lat / cell_size)
        if (cx, cy) not in grid:
            grid[(cx, cy)] = []
        grid[(cx, cy)].append(node_id)

    # For each dead-end, find nearby orphan starts
    new_edges = []
    next_edge_id = max(e.id for e in edges) + 1

    for dead_end_id in dead_ends:
        dead_lon = nodes[dead_end_id].lon
        dead_lat = nodes[dead_end_id].lat
        cx = int(dead_lon / cell_size)
        cy = int(dead_lat / cell_size)

        best_match = None
        best_dist = snap_distance

        # Check neighboring cells
        for dx in [-1, 0, 1]:
            for dy in [-1, 0, 1]:
                cell = (cx + dx, cy + dy)
                if cell not in grid:
                    continue

                for orphan_id in grid[cell]:
                    orphan_lon = nodes[orphan_id].lon
                    orphan_lat = nodes[orphan_id].lat
                    dist = haversine_distance(dead_lon, dead_lat, orphan_lon, orphan_lat)

                    if dist < best_dist:
                        best_dist = dist
                        best_match = orphan_id

        if best_match is not None:
            # Add a connecting edge
            new_edges.append(Edge(
                id=next_edge_id,
                from_node=dead_end_id,
                to_node=best_match,
                length=best_dist,
                speed_limit=80,  # Highway speed
                lanes=2,
                oneway=True,
                road_type=0,  # Highway
                is_bottleneck=False
            ))
            next_edge_id += 1

    return new_edges


def build_graph(handler: RoadHandler) -> Tuple[List[Node], List[Edge]]:
    """Build graph from parsed OSM data."""

    # Find all nodes used by roads
    used_nodes = set()
    for way in handler.ways:
        used_nodes.update(way['nodes'])

    # Count node occurrences to find intersections
    node_counts = {}
    for way in handler.ways:
        for node_id in way['nodes']:
            node_counts[node_id] = node_counts.get(node_id, 0) + 1

    # Nodes at intersections or way endpoints are graph nodes
    graph_nodes = set()
    for way in handler.ways:
        graph_nodes.add(way['nodes'][0])
        graph_nodes.add(way['nodes'][-1])
        for node_id in way['nodes'][1:-1]:
            if node_counts.get(node_id, 0) > 1:
                graph_nodes.add(node_id)

    # Build node list with new IDs
    old_to_new = {}
    nodes = []
    for old_id in sorted(graph_nodes):
        if old_id in handler.nodes:
            new_id = len(nodes)
            old_to_new[old_id] = new_id
            lon, lat = handler.nodes[old_id]
            nodes.append(Node(new_id, lon, lat))


    # Build edges
    edges = []
    edge_id = 0

    for way in tqdm(handler.ways, desc="Building edges"):
        road_type = ROAD_TYPES[way['highway']]
        speed = way['maxspeed'] or DEFAULT_SPEEDS[road_type]
        oneway = way['oneway']
        reverse_oneway = way.get('reverse_oneway', False)

        # Get directional lane counts
        forward_lanes, backward_lanes = get_lane_count_for_way(way)

        # Split way at graph nodes
        segment_start = 0
        for i, node_id in enumerate(way['nodes']):
            if node_id in graph_nodes and i > segment_start:
                from_id = way['nodes'][segment_start]
                to_id = node_id

                if from_id not in old_to_new or to_id not in old_to_new:
                    segment_start = i
                    continue

                # Calculate segment length
                length = 0.0
                for j in range(segment_start, i):
                    n1 = way['nodes'][j]
                    n2 = way['nodes'][j + 1]
                    if n1 in handler.nodes and n2 in handler.nodes:
                        lon1, lat1 = handler.nodes[n1]
                        lon2, lat2 = handler.nodes[n2]
                        length += haversine_distance(lon1, lat1, lon2, lat2)

                # Handle reverse one-way (oneway=-1): swap direction
                if reverse_oneway:
                    # For oneway=-1, travel is opposite to node order
                    edges.append(Edge(
                        edge_id, old_to_new[to_id], old_to_new[from_id],
                        length, speed, forward_lanes, True, road_type  # Mark as one-way
                    ))
                    edge_id += 1
                else:
                    # Add forward edge with forward lane count
                    edges.append(Edge(
                        edge_id, old_to_new[from_id], old_to_new[to_id],
                        length, speed, forward_lanes, oneway, road_type
                    ))
                    edge_id += 1

                # Add reverse edge with backward lane count if not one-way
                # (skip for both regular oneway and reverse_oneway)
                if not oneway and not reverse_oneway:
                    edges.append(Edge(
                        edge_id, old_to_new[to_id], old_to_new[from_id],
                        length, speed, backward_lanes, False, road_type
                    ))
                    edge_id += 1

                segment_start = i

    # Fix highway connectivity gaps by adding edges between dead-ends and orphan starts
    print("Checking for highway connectivity gaps...")
    new_edges = snap_dead_ends_to_orphans(nodes, edges, snap_distance=50.0)
    if new_edges:
        print(f"  Added {len(new_edges)} edges to fix connectivity gaps")
        edges.extend(new_edges)

    return nodes, edges


def export_binary(nodes: List[Node], edges: List[Edge], output: Path):
    """Export network as compact binary file.

    Format:
    - Header: magic (4 bytes), version (4 bytes), num_nodes (4 bytes), num_edges (4 bytes)
    - Nodes: [lon: f32, lat: f32] * num_nodes
    - Edges: [from: u32, to: u32, length: f32, speed: u8, lanes: u8, flags: u8, road_type: u8] * num_edges

    Flags byte:
    - bit 0: oneway (1 = one-way road)
    - bit 1: is_bottleneck (1 = lane drop or merge point)
    """
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, 'wb') as f:
        # Header
        f.write(b'ROAD')  # magic
        f.write(struct.pack('<I', 2))  # version 2 (includes bottleneck flag)
        f.write(struct.pack('<I', len(nodes)))
        f.write(struct.pack('<I', len(edges)))

        # Nodes
        for node in tqdm(nodes, desc="Writing nodes"):
            f.write(struct.pack('<ff', node.lon, node.lat))

        # Edges
        for edge in tqdm(edges, desc="Writing edges"):
            flags = (1 if edge.oneway else 0) | (2 if edge.is_bottleneck else 0)
            f.write(struct.pack('<IIf', edge.from_node, edge.to_node, edge.length))
            f.write(struct.pack('<BBBB', edge.speed_limit, edge.lanes, flags, edge.road_type))

    print(f"Exported {len(nodes)} nodes, {len(edges)} edges to {output}")
    print(f"File size: {output.stat().st_size / 1024 / 1024:.2f} MB")


def main():
    parser = argparse.ArgumentParser(description="Parse OSM network")
    parser.add_argument('--quick', action='store_true', help='Use quick (small) dataset')
    args = parser.parse_args()

    suffix = "_quick" if args.quick else ""
    input_file = RAW_DIR / f"portland{suffix}.osm.pbf"
    output_file = PROCESSED_DIR / f"network{suffix}.bin"

    if not input_file.exists():
        print(f"Input file not found: {input_file}")
        print("Run fetch_osm.py first")
        return

    print(f"Parsing {input_file}...")
    handler = RoadHandler()
    handler.apply_file(str(input_file), locations=True)

    print(f"Found {len(handler.nodes)} nodes, {len(handler.ways)} ways")

    nodes, edges = build_graph(handler)
    print(f"Graph: {len(nodes)} nodes, {len(edges)} edges")

    # Detect bottlenecks (lane drops and merge points)
    print("Detecting bottlenecks...")
    bottlenecks = detect_all_bottlenecks(edges)
    print_bottleneck_summary(edges, bottlenecks)

    # Mark edges with bottleneck flag
    for edge_id, info in bottlenecks.items():
        edges[edge_id].is_bottleneck = True

    export_binary(nodes, edges, output_file)


if __name__ == "__main__":
    main()
