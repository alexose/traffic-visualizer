#!/usr/bin/env python3
"""
Debug network connectivity issues - check for breaks in highway corridors.
"""

import struct
from pathlib import Path
from collections import defaultdict
from heapq import heappush, heappop

DATA_DIR = Path(__file__).parent.parent / "data"
PROCESSED_DIR = DATA_DIR / "processed"


def load_network():
    """Load network from binary file."""
    network_path = PROCESSED_DIR / "network.bin"

    nodes = []
    edges = []

    with open(network_path, 'rb') as f:
        magic = f.read(4)
        version, num_nodes, num_edges = struct.unpack('<III', f.read(12))
        print(f"Network: {num_nodes} nodes, {num_edges} edges")

        for _ in range(num_nodes):
            lon, lat = struct.unpack('<ff', f.read(8))
            nodes.append((lon, lat))

        for i in range(num_edges):
            from_node, to_node, length = struct.unpack('<IIf', f.read(12))
            speed, lanes, flags, road_type = struct.unpack('<BBBB', f.read(4))
            edges.append({
                'id': i,
                'from': from_node,
                'to': to_node,
                'length': length,
                'speed': speed,
                'lanes': lanes,
                'road_type': road_type,
                'oneway': bool(flags & 1)
            })

    return nodes, edges


def build_adjacency(edges):
    """Build adjacency lists."""
    adj = defaultdict(list)
    for edge in edges:
        adj[edge['from']].append(edge)
    return adj


def find_highway_nodes(nodes, edges, road_type=0):
    """Find all nodes that are part of highways (road_type=0)."""
    highway_nodes = set()
    for edge in edges:
        if edge['road_type'] == road_type:
            highway_nodes.add(edge['from'])
            highway_nodes.add(edge['to'])
    return highway_nodes


def find_nodes_in_area(nodes, lon_min, lon_max, lat_min, lat_max):
    """Find nodes within a bounding box."""
    result = []
    for i, (lon, lat) in enumerate(nodes):
        if lon_min <= lon <= lon_max and lat_min <= lat <= lat_max:
            result.append(i)
    return result


def check_connectivity(adj, start_node, target_nodes, max_dist=10000):
    """Check if start_node can reach any of the target_nodes via highways."""
    dist = {start_node: 0}
    pq = [(0, start_node)]

    while pq:
        d, u = heappop(pq)
        if d > dist.get(u, float('inf')):
            continue
        if d > max_dist:
            break

        for edge in adj.get(u, []):
            v = edge['to']
            new_dist = d + edge['length']
            if new_dist < dist.get(v, float('inf')):
                dist[v] = new_dist
                heappush(pq, (new_dist, v))

    reachable = []
    for target in target_nodes:
        if target in dist:
            reachable.append((target, dist[target]))

    return reachable, dist


def analyze_highway_corridor(nodes, edges, adj, corridor_name, lon_range, lat_range):
    """Analyze connectivity along a highway corridor."""
    print(f"\n{'='*60}")
    print(f"Analyzing {corridor_name}")
    print(f"  Lon: {lon_range[0]:.4f} to {lon_range[1]:.4f}")
    print(f"  Lat: {lat_range[0]:.4f} to {lat_range[1]:.4f}")

    # Find highway edges in this corridor
    corridor_edges = []
    for edge in edges:
        if edge['road_type'] != 0:  # Only highways
            continue
        from_lon, from_lat = nodes[edge['from']]
        to_lon, to_lat = nodes[edge['to']]

        # Check if edge is in corridor
        if (lon_range[0] <= from_lon <= lon_range[1] and
            lat_range[0] <= from_lat <= lat_range[1]):
            corridor_edges.append(edge)

    if not corridor_edges:
        print("  No highway edges found in corridor!")
        return

    print(f"  Found {len(corridor_edges)} highway edges")

    # Find northernmost and southernmost nodes
    corridor_nodes = set()
    for edge in corridor_edges:
        corridor_nodes.add(edge['from'])
        corridor_nodes.add(edge['to'])

    if not corridor_nodes:
        return

    # Sort by latitude
    sorted_nodes = sorted(corridor_nodes, key=lambda n: nodes[n][1])
    south_node = sorted_nodes[0]
    north_node = sorted_nodes[-1]

    print(f"  South end: node {south_node} at {nodes[south_node]}")
    print(f"  North end: node {north_node} at {nodes[north_node]}")

    # Check connectivity from south to north
    print(f"\n  Checking south->north connectivity...")
    reachable, dist = check_connectivity(adj, south_node, [north_node], max_dist=50000)

    if north_node in dist:
        print(f"  SUCCESS: Can reach north from south (distance: {dist[north_node]:.0f}m)")
    else:
        print(f"  FAILURE: Cannot reach north from south!")

        # Find the break point - where can we get to?
        reachable_nodes = [n for n in corridor_nodes if n in dist]
        if reachable_nodes:
            furthest = max(reachable_nodes, key=lambda n: nodes[n][1])
            print(f"  Furthest reachable: node {furthest} at lat {nodes[furthest][1]:.4f}")

            # What edges leave from the furthest point?
            outgoing = adj.get(furthest, [])
            print(f"  Outgoing edges from break point: {len(outgoing)}")
            for e in outgoing[:5]:
                to_pos = nodes[e['to']]
                print(f"    -> node {e['to']} at {to_pos}, road_type={e['road_type']}, len={e['length']:.0f}m")

    # Check reverse direction
    print(f"\n  Checking north->south connectivity...")
    reachable, dist = check_connectivity(adj, north_node, [south_node], max_dist=50000)

    if south_node in dist:
        print(f"  SUCCESS: Can reach south from north (distance: {dist[south_node]:.0f}m)")
    else:
        print(f"  FAILURE: Cannot reach south from north!")
        reachable_nodes = [n for n in corridor_nodes if n in dist]
        if reachable_nodes:
            furthest = min(reachable_nodes, key=lambda n: nodes[n][1])
            print(f"  Furthest reachable: node {furthest} at lat {nodes[furthest][1]:.4f}")


def find_disconnected_segments(nodes, edges, adj, road_type=0):
    """Find disconnected highway segments."""
    highway_nodes = find_highway_nodes(nodes, edges, road_type)
    print(f"\nTotal highway nodes: {len(highway_nodes)}")

    # Find connected components using BFS
    visited = set()
    components = []

    for start in highway_nodes:
        if start in visited:
            continue

        # BFS from this node
        component = set()
        queue = [start]

        while queue:
            node = queue.pop(0)
            if node in visited:
                continue
            visited.add(node)
            component.add(node)

            # Follow edges (only highways)
            for edge in adj.get(node, []):
                if edge['road_type'] == road_type and edge['to'] not in visited:
                    queue.append(edge['to'])

        if component:
            components.append(component)

    print(f"Found {len(components)} connected highway components")

    # Show largest components
    components.sort(key=len, reverse=True)
    for i, comp in enumerate(components[:5]):
        lats = [nodes[n][1] for n in comp]
        lons = [nodes[n][0] for n in comp]
        print(f"  Component {i+1}: {len(comp)} nodes, "
              f"lat [{min(lats):.4f}, {max(lats):.4f}], "
              f"lon [{min(lons):.4f}, {max(lons):.4f}]")

    return components


def main():
    print("Loading network...")
    nodes, edges = load_network()
    adj = build_adjacency(edges)

    # Find disconnected highway segments
    components = find_disconnected_segments(nodes, edges, adj)

    # Analyze specific corridors (I-5 runs roughly north-south)
    # I-5 longitude is around -122.67 to -122.68 in Portland
    analyze_highway_corridor(
        nodes, edges, adj,
        "I-5 Main Corridor",
        lon_range=(-122.72, -122.64),
        lat_range=(45.35, 45.65)
    )

    # I-205 corridor
    analyze_highway_corridor(
        nodes, edges, adj,
        "I-205 Corridor",
        lon_range=(-122.60, -122.50),
        lat_range=(45.35, 45.62)
    )

    # I-84 corridor (runs east-west)
    analyze_highway_corridor(
        nodes, edges, adj,
        "I-84 Corridor",
        lon_range=(-122.70, -122.18),
        lat_range=(45.50, 45.58)
    )


if __name__ == "__main__":
    main()
