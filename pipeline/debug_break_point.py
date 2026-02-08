#!/usr/bin/env python3
"""
Debug the specific break point where northbound I-5 dead-ends.
"""

import struct
from pathlib import Path
from collections import defaultdict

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


def main():
    print("Loading network...")
    nodes, edges = load_network()

    # Build adjacency
    adj = defaultdict(list)
    reverse_adj = defaultdict(list)  # Edges that END at a node
    for edge in edges:
        adj[edge['from']].append(edge)
        reverse_adj[edge['to']].append(edge)

    # The break point node
    break_node = 124361
    break_pos = nodes[break_node]
    print(f"\nBreak node {break_node}: {break_pos}")

    # Check edges TO this node
    incoming = reverse_adj.get(break_node, [])
    print(f"\nIncoming edges ({len(incoming)}):")
    for e in incoming:
        from_pos = nodes[e['from']]
        print(f"  Edge {e['id']}: from node {e['from']} at {from_pos}")
        print(f"    road_type={e['road_type']}, speed={e['speed']}, oneway={e['oneway']}, len={e['length']:.0f}m")

    # Check edges FROM this node
    outgoing = adj.get(break_node, [])
    print(f"\nOutgoing edges ({len(outgoing)}):")
    for e in outgoing:
        to_pos = nodes[e['to']]
        print(f"  Edge {e['id']}: to node {e['to']} at {to_pos}")
        print(f"    road_type={e['road_type']}, speed={e['speed']}, oneway={e['oneway']}, len={e['length']:.0f}m")

    # Look for nearby highway nodes that SHOULD connect
    print(f"\n\nSearching for nearby highway nodes...")
    nearby_highway_nodes = []
    for edge in edges:
        if edge['road_type'] != 0:  # Only highways
            continue

        for node_id in [edge['from'], edge['to']]:
            pos = nodes[node_id]
            # Within ~500m
            if (abs(pos[0] - break_pos[0]) < 0.005 and
                abs(pos[1] - break_pos[1]) < 0.005):
                nearby_highway_nodes.append(node_id)

    nearby_highway_nodes = list(set(nearby_highway_nodes))
    print(f"Found {len(nearby_highway_nodes)} nearby highway nodes")

    # For each nearby node, show its connections
    for node_id in sorted(nearby_highway_nodes, key=lambda n: nodes[n][1]):
        pos = nodes[node_id]
        out_count = len([e for e in adj.get(node_id, []) if e['road_type'] == 0])
        in_count = len([e for e in reverse_adj.get(node_id, []) if e['road_type'] == 0])

        # Flag if this might be a dead-end
        flag = ""
        if out_count == 0:
            flag = " <-- NO OUTGOING HWY EDGES (dead-end)"
        elif in_count == 0:
            flag = " <-- NO INCOMING HWY EDGES (unreachable)"

        print(f"  Node {node_id} at lat {pos[1]:.5f}: {in_count} incoming, {out_count} outgoing{flag}")

    # Look at the nodes just north of break point
    print(f"\n\nNodes just north of break point (within 0.01 lat):")
    for i, (lon, lat) in enumerate(nodes):
        if (abs(lon - break_pos[0]) < 0.01 and
            break_pos[1] < lat < break_pos[1] + 0.01):
            # Check if this is a highway node
            is_hwy = any(e['road_type'] == 0 for e in adj.get(i, []))
            is_hwy = is_hwy or any(e['road_type'] == 0 for e in reverse_adj.get(i, []))
            if is_hwy:
                print(f"  Node {i} at {nodes[i]}")
                for e in adj.get(i, []):
                    if e['road_type'] == 0:
                        print(f"    -> {e['to']} (speed={e['speed']}, oneway={e['oneway']})")


if __name__ == "__main__":
    main()
