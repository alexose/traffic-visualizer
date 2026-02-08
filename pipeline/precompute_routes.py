#!/usr/bin/env python3
"""
Pre-compute zones and zone-to-zone routes for fast simulation.

This eliminates runtime pathfinding by:
1. Dividing the map into ~200-400 zones (grid-based)
2. Computing shortest path tree from each zone centroid
3. Storing routes as edge ID sequences
4. Storing within-zone paths (predecessor edge for each node to reach centroid)

Output: routes.bin with zone definitions, zone-to-zone routes, and within-zone trees
"""

import argparse
import struct
from pathlib import Path
import numpy as np
from collections import defaultdict
from heapq import heappush, heappop
from tqdm import tqdm

DATA_DIR = Path(__file__).parent.parent / "data"
PROCESSED_DIR = DATA_DIR / "processed"

# Special value for "no predecessor" (node is centroid or unreachable)
NO_EDGE = 0xFFFFFFFF


def load_network(quick: bool = False):
    """Load network from binary file."""
    suffix = "_quick" if quick else ""
    network_path = PROCESSED_DIR / f"network{suffix}.bin"

    if not network_path.exists():
        print(f"Network file not found: {network_path}")
        return None, None

    nodes = []
    edges = []

    with open(network_path, 'rb') as f:
        magic = f.read(4)
        if magic != b'ROAD':
            raise ValueError(f"Invalid network magic: {magic}")

        version, num_nodes, num_edges = struct.unpack('<III', f.read(12))
        print(f"Loading network: {num_nodes} nodes, {num_edges} edges")

        # Read nodes
        for _ in range(num_nodes):
            lon, lat = struct.unpack('<ff', f.read(8))
            nodes.append((lon, lat))

        # Read edges
        for _ in range(num_edges):
            from_node, to_node, length = struct.unpack('<IIf', f.read(12))
            speed, lanes, flags, road_type = struct.unpack('<BBBB', f.read(4))
            edges.append({
                'from': from_node,
                'to': to_node,
                'length': length,
                'speed': speed,
                'road_type': road_type
            })

    return nodes, edges


def build_adjacency(nodes, edges):
    """Build adjacency lists for routing (forward and reverse)."""
    adj = defaultdict(list)
    adj_reverse = defaultdict(list)

    for i, edge in enumerate(edges):
        # Cost = travel time in seconds
        speed_ms = max(edge['speed'], 10) * 1000 / 3600  # km/h to m/s
        cost = edge['length'] / speed_ms
        adj[edge['from']].append((edge['to'], cost, i))
        adj_reverse[edge['to']].append((edge['from'], cost, i))

    return adj, adj_reverse


def create_zones(nodes, edges, grid_size=20):
    """Create zones using a grid overlay.

    For zones containing highway nodes, the representative node is chosen
    from highway nodes to ensure through-traffic stays on highways.
    """
    if not nodes:
        return [], [], {}

    # Build set of highway nodes (road_type=0)
    highway_nodes = set()
    for edge in edges:
        if edge['road_type'] == 0:
            highway_nodes.add(edge['from'])
            highway_nodes.add(edge['to'])
    print(f"  Found {len(highway_nodes)} highway nodes for zone centroid selection")

    lons = [n[0] for n in nodes]
    lats = [n[1] for n in nodes]

    min_lon, max_lon = min(lons), max(lons)
    min_lat, max_lat = min(lats), max(lats)

    # Add small padding
    lon_range = max_lon - min_lon
    lat_range = max_lat - min_lat

    cell_width = lon_range / grid_size
    cell_height = lat_range / grid_size

    # Assign each node to a zone
    node_to_zone = {}
    zone_nodes = defaultdict(list)

    for i, (lon, lat) in enumerate(nodes):
        zx = min(int((lon - min_lon) / cell_width), grid_size - 1)
        zy = min(int((lat - min_lat) / cell_height), grid_size - 1)
        zone_id = zy * grid_size + zx
        node_to_zone[i] = zone_id
        zone_nodes[zone_id].append(i)

    # Create zone info (centroid, representative node)
    zones = []
    zone_id_map = {}  # old_zone_id -> new_sequential_id
    highway_rep_count = 0

    for old_id in sorted(zone_nodes.keys()):
        if not zone_nodes[old_id]:
            continue

        new_id = len(zones)
        zone_id_map[old_id] = new_id

        # Find centroid
        zone_lons = [nodes[n][0] for n in zone_nodes[old_id]]
        zone_lats = [nodes[n][1] for n in zone_nodes[old_id]]
        centroid_lon = sum(zone_lons) / len(zone_lons)
        centroid_lat = sum(zone_lats) / len(zone_lats)

        # Check if zone has highway nodes
        zone_highway_nodes = [n for n in zone_nodes[old_id] if n in highway_nodes]

        if zone_highway_nodes:
            # Prefer highway node closest to centroid as representative
            best_node = None
            best_dist = float('inf')
            for n in zone_highway_nodes:
                d = (nodes[n][0] - centroid_lon)**2 + (nodes[n][1] - centroid_lat)**2
                if d < best_dist:
                    best_dist = d
                    best_node = n
            highway_rep_count += 1
        else:
            # No highway nodes, use any node closest to centroid
            best_node = None
            best_dist = float('inf')
            for n in zone_nodes[old_id]:
                d = (nodes[n][0] - centroid_lon)**2 + (nodes[n][1] - centroid_lat)**2
                if d < best_dist:
                    best_dist = d
                    best_node = n

        zones.append({
            'id': new_id,
            'centroid_lon': centroid_lon,
            'centroid_lat': centroid_lat,
            'representative_node': best_node,
            'node_count': len(zone_nodes[old_id]),
            'has_highway': len(zone_highway_nodes) > 0
        })

    # Remap node_to_zone with sequential IDs
    node_to_zone_sequential = {}
    for node_id, old_zone_id in node_to_zone.items():
        if old_zone_id in zone_id_map:
            node_to_zone_sequential[node_id] = zone_id_map[old_zone_id]

    print(f"Created {len(zones)} zones from {grid_size}x{grid_size} grid ({highway_rep_count} with highway centroids)")
    return zones, node_to_zone_sequential, zone_nodes


def dijkstra_from_zone(zone, adj, num_nodes):
    """Run Dijkstra from zone's representative node.

    Returns: dist, prev_node, prev_edge arrays
    """
    start = zone['representative_node']

    dist = [float('inf')] * num_nodes
    prev_node = [-1] * num_nodes
    prev_edge = [-1] * num_nodes

    dist[start] = 0
    pq = [(0, start)]

    while pq:
        d, u = heappop(pq)
        if d > dist[u]:
            continue

        for v, cost, edge_id in adj[u]:
            new_dist = d + cost
            if new_dist < dist[v]:
                dist[v] = new_dist
                prev_node[v] = u
                prev_edge[v] = edge_id
                heappush(pq, (new_dist, v))

    return dist, prev_node, prev_edge


def compute_within_zone_trees(zones, adj, adj_reverse, num_nodes, node_to_zone):
    """Compute predecessor edges for paths TO zone centroids.

    For each node, stores the edge to follow to get closer to its zone's centroid.
    This enables first-mile routing (home -> zone centroid).

    Returns: predecessor_to_centroid[node_id] = edge_id (or NO_EDGE if at centroid)
    """
    predecessor_to_centroid = [NO_EDGE] * num_nodes

    print("Computing within-zone shortest path trees...")

    for zone in tqdm(zones, desc="Within-zone trees"):
        centroid_node = zone['representative_node']

        # Run Dijkstra FROM centroid (forward edges)
        # This gives us paths FROM centroid TO all nodes
        # We need the reverse: paths TO centroid FROM all nodes
        # So we use reverse adjacency (follow edges backward)

        dist = [float('inf')] * num_nodes
        prev_edge = [NO_EDGE] * num_nodes

        dist[centroid_node] = 0
        pq = [(0, centroid_node)]

        while pq:
            d, u = heappop(pq)
            if d > dist[u]:
                continue

            # Use reverse adjacency - edges that END at u
            for v, cost, edge_id in adj_reverse[u]:
                new_dist = d + cost
                if new_dist < dist[v]:
                    dist[v] = new_dist
                    prev_edge[v] = edge_id  # Edge from v toward centroid
                    heappush(pq, (new_dist, v))

        # Store predecessor for nodes in this zone
        for node_id, zone_id in enumerate(node_to_zone):
            if zone_id == zone['id'] and prev_edge[node_id] != NO_EDGE:
                predecessor_to_centroid[node_id] = prev_edge[node_id]

    # Stats
    reachable = sum(1 for p in predecessor_to_centroid if p != NO_EDGE)
    print(f"Within-zone paths: {reachable}/{num_nodes} nodes can reach their centroid")

    return predecessor_to_centroid


def compute_from_centroid_trees(zones, adj, num_nodes, node_to_zone):
    """Compute successor edges for paths FROM zone centroids.

    For each node, stores the edge that leads to it from the zone centroid direction.
    This enables last-mile routing (zone centroid -> work).

    Returns: successor_from_centroid[node_id] = edge_id (or NO_EDGE)
    """
    successor_from_centroid = [NO_EDGE] * num_nodes

    print("Computing from-centroid shortest path trees...")

    for zone in tqdm(zones, desc="From-centroid trees"):
        centroid_node = zone['representative_node']

        # Run Dijkstra FROM centroid using forward edges
        dist = [float('inf')] * num_nodes
        prev_edge = [NO_EDGE] * num_nodes

        dist[centroid_node] = 0
        pq = [(0, centroid_node)]

        while pq:
            d, u = heappop(pq)
            if d > dist[u]:
                continue

            for v, cost, edge_id in adj[u]:
                new_dist = d + cost
                if new_dist < dist[v]:
                    dist[v] = new_dist
                    prev_edge[v] = edge_id
                    heappush(pq, (new_dist, v))

        # Store for nodes in this zone
        for node_id, zone_id in enumerate(node_to_zone):
            if zone_id == zone['id'] and prev_edge[node_id] != NO_EDGE:
                successor_from_centroid[node_id] = prev_edge[node_id]

    reachable = sum(1 for p in successor_from_centroid if p != NO_EDGE)
    print(f"From-centroid paths: {reachable}/{num_nodes} nodes reachable from centroid")

    return successor_from_centroid


def reconstruct_path(target, prev_edge):
    """Reconstruct path as list of edge IDs."""
    path = []
    node = target
    while prev_edge[node] != -1:
        path.append(prev_edge[node])
        # Need to find the 'from' node of this edge
        # We stored prev_node for this
        node = -1  # This is wrong, we need prev_node too
        break
    path.reverse()
    return path


def compute_zone_routes(zones, adj, num_nodes, node_to_zone):
    """Compute routes between all zone pairs.

    Returns: dict mapping (from_zone, to_zone) -> list of edge IDs
    """
    routes = {}

    print(f"Computing shortest paths from {len(zones)} zones...")

    for from_zone in tqdm(zones, desc="Computing zone routes"):
        from_id = from_zone['id']
        start_node = from_zone['representative_node']

        # Run Dijkstra from this zone
        dist, prev_node, prev_edge = dijkstra_from_zone(from_zone, adj, num_nodes)

        # Extract paths to all other zone representatives
        for to_zone in zones:
            to_id = to_zone['id']
            if from_id == to_id:
                routes[(from_id, to_id)] = []
                continue

            target_node = to_zone['representative_node']

            if dist[target_node] == float('inf'):
                # No path exists
                routes[(from_id, to_id)] = []
                continue

            # Reconstruct path
            path = []
            node = target_node
            while prev_edge[node] != -1:
                path.append(prev_edge[node])
                node = prev_node[node]
            path.reverse()

            routes[(from_id, to_id)] = path

    # Stats
    total_routes = len(routes)
    empty_routes = sum(1 for r in routes.values() if not r)
    avg_length = sum(len(r) for r in routes.values()) / max(1, total_routes - empty_routes)

    print(f"Computed {total_routes} routes, {empty_routes} unreachable, avg length: {avg_length:.1f} edges")

    return routes


def save_routes_binary(zones, node_to_zone, routes, edges, predecessor_to_centroid, successor_from_centroid, output_path):
    """Save precomputed routes to binary file.

    Format (version 2):
    - Header: magic (4), version (4), num_zones (4), num_routes (4), num_nodes (4)
    - Zones: [centroid_lon (f32), centroid_lat (f32), representative_node (u32)] * num_zones
    - Node-to-zone mapping: [zone_id (u16)] * num_nodes
    - Predecessor to centroid: [edge_id (u32)] * num_nodes  (for first-mile)
    - Successor from centroid: [edge_id (u32)] * num_nodes  (for last-mile)
    - Route index: [offset (u32), length (u16)] * num_routes
    - Route data: [edge_id (u32)] * total_edges_in_routes
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    num_zones = len(zones)
    num_nodes = len(predecessor_to_centroid)

    # Build route index and data
    route_index = []
    route_data = []

    for from_id in range(num_zones):
        for to_id in range(num_zones):
            route = routes.get((from_id, to_id), [])
            route_index.append((len(route_data), len(route)))
            route_data.extend(route)

    with open(output_path, 'wb') as f:
        # Header
        f.write(b'ROUT')
        f.write(struct.pack('<I', 2))  # version 2 with first/last mile
        f.write(struct.pack('<I', num_zones))
        f.write(struct.pack('<I', len(route_index)))
        f.write(struct.pack('<I', num_nodes))

        # Zones
        for zone in zones:
            f.write(struct.pack('<ff', zone['centroid_lon'], zone['centroid_lat']))
            f.write(struct.pack('<I', zone['representative_node']))

        # Node-to-zone mapping
        for node_id in range(num_nodes):
            zone_id = node_to_zone.get(node_id, 0)
            f.write(struct.pack('<H', zone_id))

        # Predecessor to centroid (first-mile)
        for edge_id in predecessor_to_centroid:
            f.write(struct.pack('<I', edge_id))

        # Successor from centroid (last-mile)
        for edge_id in successor_from_centroid:
            f.write(struct.pack('<I', edge_id))

        # Route index
        for offset, length in route_index:
            f.write(struct.pack('<IH', offset, length))

        # Route data
        for edge_id in route_data:
            f.write(struct.pack('<I', edge_id))

    print(f"Saved routes to {output_path}")
    print(f"  Zones: {num_zones}")
    print(f"  Nodes: {num_nodes}")
    print(f"  Routes: {len(route_index)}")
    print(f"  Total route edges: {len(route_data)}")
    print(f"  File size: {output_path.stat().st_size / 1024 / 1024:.2f} MB")


def main():
    parser = argparse.ArgumentParser(description="Pre-compute zone routes")
    parser.add_argument('--quick', action='store_true', help='Use quick dataset')
    parser.add_argument('--grid-size', type=int, default=15, help='Zone grid size (default: 15 = 225 zones)')
    args = parser.parse_args()

    suffix = "_quick" if args.quick else ""

    # Load network
    nodes, edges = load_network(quick=args.quick)
    if nodes is None:
        return

    # Build adjacency (forward and reverse)
    adj, adj_reverse = build_adjacency(nodes, edges)

    # Create zones
    zones, node_to_zone, zone_nodes = create_zones(nodes, edges, grid_size=args.grid_size)

    # Convert node_to_zone dict to list for the new functions
    num_nodes = len(nodes)
    node_to_zone_list = [node_to_zone.get(i, 0) for i in range(num_nodes)]

    # Compute zone-to-zone routes
    routes = compute_zone_routes(zones, adj, num_nodes, node_to_zone)

    # Compute within-zone trees for first/last mile routing
    predecessor_to_centroid = compute_within_zone_trees(zones, adj, adj_reverse, num_nodes, node_to_zone_list)
    successor_from_centroid = compute_from_centroid_trees(zones, adj, num_nodes, node_to_zone_list)

    # Save
    output_path = PROCESSED_DIR / f"routes{suffix}.bin"
    save_routes_binary(zones, node_to_zone, routes, edges, predecessor_to_centroid, successor_from_centroid, output_path)


if __name__ == "__main__":
    main()
