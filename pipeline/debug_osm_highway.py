#!/usr/bin/env python3
"""
Debug OSM highway data to understand connectivity issues.
"""

import osmium
from collections import defaultdict
from pathlib import Path

DATA_DIR = Path(__file__).parent.parent / "data"
RAW_DIR = DATA_DIR / "raw"


class HighwayDebugHandler(osmium.SimpleHandler):
    """Extract highway info for debugging."""

    def __init__(self, lat_min, lat_max, lon_min, lon_max):
        super().__init__()
        self.lat_min = lat_min
        self.lat_max = lat_max
        self.lon_min = lon_min
        self.lon_max = lon_max
        self.nodes = {}
        self.ways = []
        self.way_nodes = defaultdict(list)  # node_id -> list of way_ids

    def node(self, n):
        if (self.lon_min <= n.location.lon <= self.lon_max and
            self.lat_min <= n.location.lat <= self.lat_max):
            self.nodes[n.id] = (n.location.lon, n.location.lat)

    def way(self, w):
        tags = dict(w.tags)
        highway = tags.get('highway')

        if highway not in ('motorway', 'motorway_link', 'trunk', 'trunk_link'):
            return

        # Check if way is in our area
        way_nodes = [n.ref for n in w.nodes]
        in_area = False
        for node_id in way_nodes:
            if node_id in self.nodes:
                in_area = True
                break

        if not in_area:
            return

        self.ways.append({
            'id': w.id,
            'nodes': way_nodes,
            'highway': highway,
            'name': tags.get('name', ''),
            'ref': tags.get('ref', ''),
            'oneway': tags.get('oneway', ''),
            'lanes': tags.get('lanes', ''),
        })

        for node_id in way_nodes:
            self.way_nodes[node_id].append(w.id)


def analyze_connectivity(handler):
    """Analyze how ways connect to each other."""

    print(f"\nFound {len(handler.ways)} highway ways in area")
    print(f"Found {len(handler.nodes)} nodes in area")

    # Find way endpoints
    endpoints = {}  # node_id -> list of (way_id, is_start)

    for way in handler.ways:
        start_node = way['nodes'][0]
        end_node = way['nodes'][-1]

        if start_node not in endpoints:
            endpoints[start_node] = []
        endpoints[start_node].append((way['id'], 'start'))

        if end_node not in endpoints:
            endpoints[end_node] = []
        endpoints[end_node].append((way['id'], 'end'))

    # Find disconnected endpoints (only one way uses this node)
    disconnected = []
    for node_id, ways in endpoints.items():
        if len(ways) == 1:
            way_id, pos = ways[0]
            way = next((w for w in handler.ways if w['id'] == way_id), None)
            if way and node_id in handler.nodes:
                disconnected.append({
                    'node_id': node_id,
                    'way_id': way_id,
                    'position': pos,
                    'way_ref': way['ref'],
                    'way_name': way['name'],
                    'coords': handler.nodes.get(node_id),
                })

    print(f"\nDisconnected highway endpoints: {len(disconnected)}")
    for d in disconnected[:20]:
        print(f"  Node {d['node_id']} ({d['position']} of way {d['way_id']})")
        print(f"    {d['way_ref']} / {d['way_name']}")
        if d['coords']:
            print(f"    Location: {d['coords']}")

    # Find nodes shared by multiple ways (intersections)
    shared = [(n, ways) for n, ways in endpoints.items() if len(ways) > 1]
    print(f"\nShared intersection nodes: {len(shared)}")

    # Show some ways for context
    print(f"\nSample ways:")
    for way in handler.ways[:15]:
        print(f"  Way {way['id']}: {way['ref']} ({way['highway']})")
        print(f"    Name: {way['name']}")
        print(f"    Nodes: {way['nodes'][0]} -> ... -> {way['nodes'][-1]} ({len(way['nodes'])} nodes)")
        print(f"    Oneway: {way['oneway']}")


def main():
    # Focus on the problem area from the screenshot
    # This appears to be around I-5 in the Tualatin/Wilsonville area
    # Based on the break point at lat 45.62, let's look at a wider area

    print("Analyzing I-5 corridor in OSM data...")
    print("Area: I-5 between Tualatin and Vancouver (lat 45.3 - 45.65)")

    handler = HighwayDebugHandler(
        lat_min=45.30,
        lat_max=45.65,
        lon_min=-122.75,
        lon_max=-122.60
    )

    input_file = RAW_DIR / "portland.osm.pbf"
    handler.apply_file(str(input_file), locations=True)

    analyze_connectivity(handler)

    # Also check the specific break point area
    print("\n" + "="*60)
    print("Checking specific break point area (lat 45.618-45.623)")

    handler2 = HighwayDebugHandler(
        lat_min=45.618,
        lat_max=45.623,
        lon_min=-122.68,
        lon_max=-122.67
    )
    handler2.apply_file(str(input_file), locations=True)

    analyze_connectivity(handler2)


if __name__ == "__main__":
    main()
