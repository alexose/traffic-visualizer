#!/usr/bin/env python3
"""
Detect lane drops and merge points in the road network.

Bottlenecks are identified where:
1. Lane drops: An edge has more lanes than its downstream edges
2. Merge points: Multiple high-capacity roads converge into fewer lanes
"""

from dataclasses import dataclass
from typing import List, Dict, Set, Tuple
from collections import defaultdict


@dataclass
class BottleneckInfo:
    edge_id: int
    bottleneck_type: str  # 'lane_drop', 'merge', 'both'
    severity: float       # 0-1, how significant the bottleneck is
    upstream_lanes: int   # lanes feeding into this point
    downstream_lanes: int # lanes available downstream


def build_adjacency(edges: List) -> Tuple[Dict[int, List[int]], Dict[int, List[int]]]:
    """
    Build adjacency maps for the graph.

    Returns:
        out_edges: node_id -> list of edge indices starting from this node
        in_edges: node_id -> list of edge indices ending at this node
    """
    out_edges = defaultdict(list)
    in_edges = defaultdict(list)

    for i, edge in enumerate(edges):
        out_edges[edge.from_node].append(i)
        in_edges[edge.to_node].append(i)

    return dict(out_edges), dict(in_edges)


def detect_lane_drops(edges: List, out_edges: Dict[int, List[int]]) -> List[BottleneckInfo]:
    """
    Find edges where lanes decrease downstream.

    A lane drop occurs when an edge has more lanes than any of its
    downstream continuation edges.
    """
    bottlenecks = []

    for i, edge in enumerate(edges):
        to_node = edge.to_node
        downstream_indices = out_edges.get(to_node, [])

        if not downstream_indices:
            continue

        # Get max lanes of downstream edges (same road type or higher capacity)
        downstream_edges = [edges[j] for j in downstream_indices]

        # Filter to edges that could be continuations (same or adjacent road type)
        continuation_edges = [
            e for e in downstream_edges
            if abs(e.road_type - edge.road_type) <= 1  # Similar road classification
        ]

        if not continuation_edges:
            continuation_edges = downstream_edges

        max_downstream_lanes = max(e.lanes for e in continuation_edges)

        # Detect lane drop
        if edge.lanes > max_downstream_lanes:
            lane_drop = edge.lanes - max_downstream_lanes
            severity = lane_drop / edge.lanes

            # Only report significant lane drops (lose at least 1 lane)
            if lane_drop >= 1 and severity >= 0.2:
                bottlenecks.append(BottleneckInfo(
                    edge_id=i,
                    bottleneck_type='lane_drop',
                    severity=severity,
                    upstream_lanes=edge.lanes,
                    downstream_lanes=max_downstream_lanes
                ))

    return bottlenecks


def detect_merge_points(edges: List, in_edges: Dict[int, List[int]],
                        out_edges: Dict[int, List[int]]) -> List[BottleneckInfo]:
    """
    Find nodes where multiple high-capacity roads merge into fewer lanes.

    A merge bottleneck occurs when total incoming lanes exceed total outgoing lanes.
    """
    bottlenecks = []
    processed_edges = set()

    # Look at each node
    all_nodes = set(in_edges.keys()) | set(out_edges.keys())

    for node in all_nodes:
        incoming_indices = in_edges.get(node, [])
        outgoing_indices = out_edges.get(node, [])

        if len(incoming_indices) < 2 or not outgoing_indices:
            continue

        incoming_edges = [edges[i] for i in incoming_indices]
        outgoing_edges = [edges[i] for i in outgoing_indices]

        # Only consider highway-type roads for merge detection (type 0 or 1)
        highway_incoming = [e for e in incoming_edges if e.road_type <= 1]
        if len(highway_incoming) < 2:
            continue

        total_incoming_lanes = sum(e.lanes for e in highway_incoming)
        total_outgoing_lanes = sum(e.lanes for e in outgoing_edges if e.road_type <= 1)

        if total_outgoing_lanes == 0:
            total_outgoing_lanes = sum(e.lanes for e in outgoing_edges)

        # Detect merge bottleneck
        if total_incoming_lanes > total_outgoing_lanes:
            lane_deficit = total_incoming_lanes - total_outgoing_lanes
            severity = lane_deficit / total_incoming_lanes

            # Mark all incoming edges as potential bottleneck contributors
            for i in incoming_indices:
                if edges[i].road_type <= 1 and i not in processed_edges:
                    bottlenecks.append(BottleneckInfo(
                        edge_id=i,
                        bottleneck_type='merge',
                        severity=severity,
                        upstream_lanes=total_incoming_lanes,
                        downstream_lanes=total_outgoing_lanes
                    ))
                    processed_edges.add(i)

    return bottlenecks


def detect_all_bottlenecks(edges: List) -> Dict[int, BottleneckInfo]:
    """
    Detect all bottlenecks in the network.

    Returns:
        Dictionary mapping edge_id to BottleneckInfo
    """
    out_edges, in_edges = build_adjacency(edges)

    lane_drops = detect_lane_drops(edges, out_edges)
    merge_points = detect_merge_points(edges, in_edges, out_edges)

    # Combine results, with higher severity taking precedence
    result = {}

    for b in lane_drops:
        result[b.edge_id] = b

    for b in merge_points:
        if b.edge_id in result:
            # Edge is both a lane drop and merge point
            existing = result[b.edge_id]
            combined_severity = max(existing.severity, b.severity)
            result[b.edge_id] = BottleneckInfo(
                edge_id=b.edge_id,
                bottleneck_type='both',
                severity=combined_severity,
                upstream_lanes=max(existing.upstream_lanes, b.upstream_lanes),
                downstream_lanes=min(existing.downstream_lanes, b.downstream_lanes)
            )
        else:
            result[b.edge_id] = b

    return result


def print_bottleneck_summary(edges: List, bottlenecks: Dict[int, BottleneckInfo]):
    """Print summary of detected bottlenecks."""
    if not bottlenecks:
        print("No bottlenecks detected")
        return

    lane_drops = [b for b in bottlenecks.values() if b.bottleneck_type == 'lane_drop']
    merges = [b for b in bottlenecks.values() if b.bottleneck_type == 'merge']
    both = [b for b in bottlenecks.values() if b.bottleneck_type == 'both']

    print(f"\nBottleneck Summary:")
    print(f"  Lane drops: {len(lane_drops)}")
    print(f"  Merge points: {len(merges)}")
    print(f"  Combined (both): {len(both)}")
    print(f"  Total bottleneck edges: {len(bottlenecks)}")

    # Show most severe bottlenecks
    severe = sorted(bottlenecks.values(), key=lambda b: b.severity, reverse=True)[:10]
    if severe:
        print(f"\nTop 10 most severe bottlenecks:")
        for b in severe:
            edge = edges[b.edge_id]
            print(f"  Edge {b.edge_id}: {b.bottleneck_type}, severity={b.severity:.2f}, "
                  f"lanes {b.upstream_lanes} -> {b.downstream_lanes}, "
                  f"road_type={edge.road_type}")
