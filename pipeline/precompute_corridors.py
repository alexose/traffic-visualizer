#!/usr/bin/env python3
"""
Precompute direct highway corridor routes for through-traffic.

Through-traffic should stay on highways, not go through zone centroids.
This computes direct routes between all highway entry/exit point pairs.

Output: corridors.bin with:
- Entry/exit point definitions
- Direct routes between all pairs
"""

import struct
from pathlib import Path
from collections import defaultdict
from heapq import heappush, heappop
from tqdm import tqdm
import numpy as np

from through_traffic import load_network_binary, identify_highway_entries

DATA_DIR = Path(__file__).parent.parent / "data"
PROCESSED_DIR = DATA_DIR / "processed"


def build_adjacency(edges):
    """Build adjacency list for routing."""
    adj = defaultdict(list)
    for i, edge in enumerate(edges):
        speed_ms = max(edge['speed'], 10) * 1000 / 3600  # km/h to m/s
        cost = edge['length'] / speed_ms
        adj[edge['from']].append((edge['to'], cost, i))
    return adj


def dijkstra(adj, start, num_nodes):
    """Run Dijkstra from start node."""
    dist = [float('inf')] * num_nodes
    prev_edge = [-1] * num_nodes
    prev_node = [-1] * num_nodes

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
                prev_edge[v] = edge_id
                prev_node[v] = u
                heappush(pq, (new_dist, v))

    return dist, prev_edge, prev_node


def reconstruct_path(target, prev_edge, prev_node):
    """Reconstruct path as list of edge IDs."""
    path = []
    node = target
    while prev_edge[node] != -1:
        path.append(prev_edge[node])
        node = prev_node[node]
    path.reverse()
    return path


def compute_corridor_routes(nodes, edges, entry_points):
    """Compute routes between all entry/exit point pairs."""
    adj = build_adjacency(edges)
    num_nodes = len(nodes)

    # Flatten all entry nodes (entry_points is dict of name -> BoundaryEntry)
    all_entries = []
    for corridor_name, corridor_info in entry_points.items():
        for node_id in corridor_info.node_ids:
            all_entries.append({
                'node': node_id,
                'corridor': corridor_name,
                'direction': corridor_info.direction,
                'coords': nodes[node_id]
            })

    print(f"Computing routes between {len(all_entries)} entry/exit points...")

    # Compute routes between all pairs
    routes = {}

    for entry in tqdm(all_entries, desc="Computing corridor routes"):
        start = entry['node']
        dist, prev_edge, prev_node = dijkstra(adj, start, num_nodes)

        for target_entry in all_entries:
            target = target_entry['node']
            if start == target:
                continue

            if dist[target] == float('inf'):
                # No route
                routes[(start, target)] = []
            else:
                path = reconstruct_path(target, prev_edge, prev_node)
                routes[(start, target)] = path

    # Stats
    total = len(routes)
    empty = sum(1 for r in routes.values() if not r)
    avg_len = sum(len(r) for r in routes.values()) / max(1, total - empty)
    print(f"Computed {total} corridor routes, {empty} unreachable, avg length: {avg_len:.1f} edges")

    return all_entries, routes


def save_corridors_binary(entries, routes, output_path):
    """Save corridor routes to binary file.

    Format:
    - Header: magic (4), version (4), num_entries (4), num_routes (4)
    - Entries: [node_id (u32), corridor_id (u8), direction (u8), pad (u16)] * num_entries
    - Route index: [offset (u32), length (u16), pad (u16)] * (num_entries * num_entries)
    - Route data: [edge_id (u32)] * total_edges
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    num_entries = len(entries)

    # Build corridor ID mapping (corridor is the dest code integer)
    corridor_codes = list(set(e['corridor'] for e in entries))
    corridor_to_id = {code: i for i, code in enumerate(corridor_codes)}
    direction_to_id = {'north': 0, 'south': 1, 'east': 2, 'west': 3}

    # Build route index and data
    route_index = []
    route_data = []

    # Create node to index mapping
    node_to_idx = {e['node']: i for i, e in enumerate(entries)}

    for from_idx, from_entry in enumerate(entries):
        for to_idx, to_entry in enumerate(entries):
            from_node = from_entry['node']
            to_node = to_entry['node']
            route = routes.get((from_node, to_node), [])
            route_index.append((len(route_data), len(route)))
            route_data.extend(route)

    with open(output_path, 'wb') as f:
        # Header
        f.write(b'CORR')
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', num_entries))
        f.write(struct.pack('<I', len(route_index)))

        # Write corridor codes (destination codes like DEST_EXTERNAL_I5_NORTH)
        f.write(struct.pack('<I', len(corridor_codes)))
        for code in corridor_codes:
            f.write(struct.pack('<I', code))

        # Entries: node_id (u32), corridor_code (u8), direction (u8), pad (u16)
        for entry in entries:
            f.write(struct.pack('<I', entry['node']))
            # Store the corridor code directly (it's already small enough for u8)
            corridor_code = entry['corridor'] if entry['corridor'] < 256 else 0
            f.write(struct.pack('<B', corridor_code))
            f.write(struct.pack('<B', direction_to_id.get(entry['direction'], 0)))
            f.write(struct.pack('<H', 0))  # padding

        # Route index
        for offset, length in route_index:
            f.write(struct.pack('<I', offset))
            f.write(struct.pack('<H', length))
            f.write(struct.pack('<H', 0))  # padding

        # Route data
        for edge_id in route_data:
            f.write(struct.pack('<I', edge_id))

    print(f"Saved corridors to {output_path}")
    print(f"  Entries: {num_entries}")
    print(f"  Routes: {len(route_index)}")
    print(f"  Total route edges: {len(route_data)}")
    print(f"  File size: {output_path.stat().st_size / 1024:.1f} KB")


def main():
    print("Loading network...")
    network_path = PROCESSED_DIR / "network.bin"
    nodes, edges = load_network_binary(network_path)

    print("\nIdentifying highway entry/exit points...")
    entry_points = identify_highway_entries(nodes, edges)

    print("\nComputing corridor routes...")
    entries, routes = compute_corridor_routes(nodes, edges, entry_points)

    output_path = PROCESSED_DIR / "corridors.bin"
    save_corridors_binary(entries, routes, output_path)


if __name__ == "__main__":
    main()
