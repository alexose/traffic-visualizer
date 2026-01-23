#!/usr/bin/env python3
"""
Generate synthetic demo data for development without requiring real data downloads.
Creates minimal binary files that can be loaded by the web application.
"""

import struct
import numpy as np
from pathlib import Path

DATA_DIR = Path(__file__).parent.parent / "data" / "processed"
WEB_DATA_DIR = Path(__file__).parent.parent / "web" / "public" / "data"


def generate_demo_network():
    """Generate a simple grid road network for Portland downtown area."""

    # Portland downtown bounds
    center_lon = -122.67
    center_lat = 45.52
    extent = 0.05  # ~5km

    # Generate grid
    grid_size = 20
    lons = np.linspace(center_lon - extent, center_lon + extent, grid_size)
    lats = np.linspace(center_lat - extent, center_lat + extent, grid_size)

    nodes = []
    for i, lat in enumerate(lats):
        for j, lon in enumerate(lons):
            nodes.append((lon, lat))

    edges = []

    def node_id(i, j):
        return i * grid_size + j

    # Horizontal edges
    for i in range(grid_size):
        for j in range(grid_size - 1):
            from_id = node_id(i, j)
            to_id = node_id(i, j + 1)

            # Road type based on position
            road_type = 3  # Local
            if i % 5 == 0:
                road_type = 1  # Arterial
            elif i % 10 == 0:
                road_type = 0  # Highway

            length = 250  # ~250m between nodes
            speed = [100, 60, 45, 35][road_type]
            lanes = [3, 2, 1, 1][road_type]

            # Forward
            edges.append((from_id, to_id, length, speed, lanes, False, road_type))
            # Backward
            edges.append((to_id, from_id, length, speed, lanes, False, road_type))

    # Vertical edges
    for i in range(grid_size - 1):
        for j in range(grid_size):
            from_id = node_id(i, j)
            to_id = node_id(i + 1, j)

            road_type = 3
            if j % 5 == 0:
                road_type = 1
            elif j % 10 == 0:
                road_type = 0

            length = 250
            speed = [100, 60, 45, 35][road_type]
            lanes = [3, 2, 1, 1][road_type]

            edges.append((from_id, to_id, length, speed, lanes, False, road_type))
            edges.append((to_id, from_id, length, speed, lanes, False, road_type))

    return nodes, edges


def write_network(nodes, edges, output_path):
    """Write network to binary file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, 'wb') as f:
        # Header
        f.write(b'ROAD')
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', len(nodes)))
        f.write(struct.pack('<I', len(edges)))

        # Nodes
        for lon, lat in nodes:
            f.write(struct.pack('<ff', lon, lat))

        # Edges
        for from_id, to_id, length, speed, lanes, oneway, road_type in edges:
            f.write(struct.pack('<IIf', from_id, to_id, length))
            flags = 1 if oneway else 0
            f.write(struct.pack('<BBBB', speed, lanes, flags, road_type))

    print(f"Network: {len(nodes)} nodes, {len(edges)} edges -> {output_path}")


def generate_demo_cells(nodes):
    """Generate cells (residential and commercial zones)."""

    np.random.seed(42)

    cells = []

    # Create cells near each node
    for i, (lon, lat) in enumerate(nodes):
        # Add some offset
        cell_lon = lon + np.random.uniform(-0.002, 0.002)
        cell_lat = lat + np.random.uniform(-0.002, 0.002)

        # Determine cell type based on position (downtown = commercial)
        dist_from_center = np.sqrt((lon + 122.67)**2 + (lat - 45.52)**2)

        if dist_from_center < 0.02:
            cell_type = 1  # Commercial (downtown)
            capacity = np.random.randint(50, 200)
        elif np.random.random() < 0.1:
            cell_type = 2  # Industrial
            capacity = np.random.randint(20, 100)
        else:
            cell_type = 0  # Residential
            capacity = np.random.randint(5, 30)

        network_node = i

        cells.append((cell_lon, cell_lat, cell_type, capacity, network_node))

    return cells


def write_cells(cells, output_path):
    """Write cells to binary file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, 'wb') as f:
        # Header
        f.write(b'CELL')
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', len(cells)))

        # Cells
        for lon, lat, cell_type, capacity, network_node in cells:
            f.write(struct.pack('<ff', lon, lat))
            f.write(struct.pack('<B', cell_type))
            f.write(struct.pack('<H', capacity))
            f.write(struct.pack('<I', network_node))

    print(f"Cells: {len(cells)} -> {output_path}")


def generate_demo_agents(cells, num_agents=5000):
    """Generate synthetic agents."""

    np.random.seed(42)

    # Separate cells by type
    residential = [(i, c) for i, c in enumerate(cells) if c[2] == 0]
    employment = [(i, c) for i, c in enumerate(cells) if c[2] in [1, 2]]

    if not residential:
        residential = list(enumerate(cells))
    if not employment:
        employment = list(enumerate(cells))

    # Weights by capacity
    res_weights = np.array([c[3] for _, c in residential], dtype=float)
    res_weights /= res_weights.sum()

    emp_weights = np.array([c[3] for _, c in employment], dtype=float)
    emp_weights /= emp_weights.sum()

    agents = []

    for _ in range(num_agents):
        # Sample home and work
        home_idx = np.random.choice(len(residential), p=res_weights)
        work_idx = np.random.choice(len(employment), p=emp_weights)

        home_cell_idx = residential[home_idx][0]
        work_cell_idx = employment[work_idx][0]

        home_cell = cells[home_cell_idx]
        work_cell = cells[work_cell_idx]

        home_node = home_cell[4]
        work_node = work_cell[4]

        # Departure time (6-10 AM, normally distributed around 8 AM)
        departure = int(np.clip(np.random.normal(480, 45), 360, 600))

        # Return time (4-8 PM, normally distributed around 5:30 PM)
        return_time = int(np.clip(np.random.normal(1050, 60), 960, 1200))

        agents.append((home_cell_idx, work_cell_idx, departure, return_time, home_node, work_node))

    return agents


def write_agents(agents, output_path):
    """Write agents to binary file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, 'wb') as f:
        # Header
        f.write(b'AGNT')
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', len(agents)))

        # Agents
        for home_cell, work_cell, departure, return_time, home_node, work_node in agents:
            f.write(struct.pack('<I', home_cell))
            f.write(struct.pack('<I', work_cell))
            f.write(struct.pack('<H', departure))
            f.write(struct.pack('<H', return_time))
            f.write(struct.pack('<I', home_node))
            f.write(struct.pack('<I', work_node))

    print(f"Agents: {len(agents)} -> {output_path}")


def main():
    print("Generating demo data for Portland Traffic Visualizer...")
    print()

    # Generate network
    nodes, edges = generate_demo_network()

    # Generate cells
    cells = generate_demo_cells(nodes)

    # Generate agents
    agents = generate_demo_agents(cells, num_agents=10000)

    # Write to both data/processed and web/public/data
    for output_dir in [DATA_DIR, WEB_DATA_DIR]:
        print(f"\nWriting to {output_dir}...")
        write_network(nodes, edges, output_dir / "network.bin")
        write_cells(cells, output_dir / "cells.bin")
        write_agents(agents, output_dir / "agents.bin")

    print("\nDemo data generation complete!")
    print("\nTo run the visualization:")
    print("  cd ~/traffic-visualizer/web")
    print("  npm install")
    print("  npm run dev")


if __name__ == "__main__":
    main()
