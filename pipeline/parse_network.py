#!/usr/bin/env python3
"""
Parse OSM road network into graph structure and export as binary.
"""

import argparse
import struct
from pathlib import Path
from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional
import numpy as np
from tqdm import tqdm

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


# Road type classification
ROAD_TYPES = {
    'motorway': 0, 'motorway_link': 0, 'trunk': 0, 'trunk_link': 0,
    'primary': 1, 'primary_link': 1, 'secondary': 1, 'secondary_link': 1,
    'tertiary': 2, 'tertiary_link': 2,
    'residential': 3, 'living_street': 3, 'unclassified': 3, 'service': 3
}

# Default speed limits by road type (km/h)
DEFAULT_SPEEDS = {0: 100, 1: 60, 2: 45, 3: 40}

# Default lanes by road type
DEFAULT_LANES = {0: 2, 1: 2, 2: 1, 3: 1}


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

        self.ways.append({
            'id': w.id,
            'nodes': [n.ref for n in w.nodes],
            'highway': highway,
            'oneway': tags.get('oneway') == 'yes',
            'maxspeed': self._parse_speed(tags.get('maxspeed')),
            'lanes': self._parse_lanes(tags.get('lanes'))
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


def haversine_distance(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Calculate distance in meters between two points."""
    R = 6371000  # Earth radius in meters

    lat1, lat2 = np.radians(lat1), np.radians(lat2)
    dlat = lat2 - lat1
    dlon = np.radians(lon2 - lon1)

    a = np.sin(dlat/2)**2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon/2)**2
    c = 2 * np.arcsin(np.sqrt(a))

    return R * c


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
        lanes = way['lanes'] or DEFAULT_LANES[road_type]
        oneway = way['oneway']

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

                # Add forward edge
                edges.append(Edge(
                    edge_id, old_to_new[from_id], old_to_new[to_id],
                    length, speed, lanes, oneway, road_type
                ))
                edge_id += 1

                # Add reverse edge if not oneway
                if not oneway:
                    edges.append(Edge(
                        edge_id, old_to_new[to_id], old_to_new[from_id],
                        length, speed, lanes, False, road_type
                    ))
                    edge_id += 1

                segment_start = i

    return nodes, edges


def export_binary(nodes: List[Node], edges: List[Edge], output: Path):
    """Export network as compact binary file.

    Format:
    - Header: magic (4 bytes), version (4 bytes), num_nodes (4 bytes), num_edges (4 bytes)
    - Nodes: [lon: f32, lat: f32] * num_nodes
    - Edges: [from: u32, to: u32, length: f32, speed: u8, lanes: u8, flags: u8, road_type: u8] * num_edges
    """
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, 'wb') as f:
        # Header
        f.write(b'ROAD')  # magic
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', len(nodes)))
        f.write(struct.pack('<I', len(edges)))

        # Nodes
        for node in tqdm(nodes, desc="Writing nodes"):
            f.write(struct.pack('<ff', node.lon, node.lat))

        # Edges
        for edge in tqdm(edges, desc="Writing edges"):
            flags = (1 if edge.oneway else 0)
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

    export_binary(nodes, edges, output_file)


if __name__ == "__main__":
    main()
