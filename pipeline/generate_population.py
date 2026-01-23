#!/usr/bin/env python3
"""
Generate synthetic population with home/work locations and daily activity plans.
"""

import argparse
import struct
from pathlib import Path
import numpy as np
import pandas as pd
from dataclasses import dataclass
from typing import List, Tuple
from tqdm import tqdm

DATA_DIR = Path(__file__).parent.parent / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"


@dataclass
class Cell:
    lon: float
    lat: float
    cell_type: int  # 0=residential, 1=commercial, 2=industrial
    capacity: int
    network_node: int


def load_cells(quick: bool = False) -> List[Cell]:
    """Load cell data from binary file."""
    suffix = "_quick" if quick else ""
    cells_path = PROCESSED_DIR / f"cells{suffix}.bin"

    if not cells_path.exists():
        print(f"Cells file not found: {cells_path}")
        print("Run parse_parcels.py first")
        return None

    cells = []
    with open(cells_path, 'rb') as f:
        magic = f.read(4)
        if magic != b'CELL':
            raise ValueError(f"Invalid cells file magic: {magic}")

        version, num_cells = struct.unpack('<II', f.read(8))

        for _ in tqdm(range(num_cells), desc="Loading cells"):
            lon, lat = struct.unpack('<ff', f.read(8))
            cell_type = struct.unpack('<B', f.read(1))[0]
            capacity = struct.unpack('<H', f.read(2))[0]
            network_node = struct.unpack('<I', f.read(4))[0]

            cells.append(Cell(lon, lat, cell_type, capacity, network_node))

    return cells


def load_od_flows() -> pd.DataFrame:
    """Load origin-destination flow data."""
    od_path = RAW_DIR / "lehd" / "od_flows.csv"

    if not od_path.exists():
        print(f"OD flows not found: {od_path}")
        print("Run fetch_lehd.py first")
        return None

    return pd.read_csv(od_path)


def generate_agents(cells: List[Cell], num_agents: int, seed: int = 42) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Generate synthetic agent population.

    Returns:
        home_cells: array of home cell indices
        work_cells: array of work cell indices
        departure_times: array of departure times (minutes from midnight)
        return_times: array of return times (minutes from midnight)
    """
    np.random.seed(seed)

    # Separate cells by type
    residential = [i for i, c in enumerate(cells) if c.cell_type == 0]
    employment = [i for i, c in enumerate(cells) if c.cell_type in [1, 2]]

    if not residential:
        print("Warning: No residential cells found!")
        residential = list(range(len(cells)))

    if not employment:
        print("Warning: No employment cells found!")
        employment = list(range(len(cells)))

    print(f"Residential cells: {len(residential)}")
    print(f"Employment cells: {len(employment)}")

    # Weight cells by capacity
    res_weights = np.array([cells[i].capacity for i in residential], dtype=np.float64)
    res_weights /= res_weights.sum()

    emp_weights = np.array([cells[i].capacity for i in employment], dtype=np.float64)
    emp_weights /= emp_weights.sum()

    print(f"Generating {num_agents} agents...")

    # Sample home cells
    home_indices = np.random.choice(residential, size=num_agents, p=res_weights)
    home_cells = np.array(home_indices, dtype=np.uint32)

    # Sample work cells with distance decay
    # For simplicity, we use direct sampling with employment weights
    # A more sophisticated approach would use the LEHD OD flows
    work_indices = np.random.choice(employment, size=num_agents, p=emp_weights)
    work_cells = np.array(work_indices, dtype=np.uint32)

    # Generate departure times with different trip types
    departure_times = np.zeros(num_agents)
    return_times = np.zeros(num_agents)

    # Assign trip types
    trip_type = np.random.choice(
        ['commute', 'early_shift', 'late_night', 'midday', 'evening'],
        size=num_agents,
        p=[0.70, 0.08, 0.07, 0.10, 0.05]  # probabilities
    )

    for i in range(num_agents):
        if trip_type[i] == 'commute':
            # Regular commuters: 6-9 AM departure, 4-7 PM return
            departure_times[i] = np.random.normal(480, 45)  # 8 AM
            return_times[i] = np.random.normal(1050, 60)    # 5:30 PM
        elif trip_type[i] == 'early_shift':
            # Early workers (airport, hospitals, warehouses): 4-6 AM
            departure_times[i] = np.random.normal(300, 30)  # 5 AM
            return_times[i] = np.random.normal(840, 45)     # 2 PM
        elif trip_type[i] == 'late_night':
            # Late night (bars, entertainment, Taco Bell): 9 PM - 2 AM
            departure_times[i] = np.random.normal(1320, 60) # 10 PM
            return_times[i] = np.random.normal(120, 60)     # 2 AM (next day, wrapped)
        elif trip_type[i] == 'midday':
            # Midday errands: 10 AM - 2 PM
            departure_times[i] = np.random.normal(720, 60)  # Noon
            return_times[i] = np.random.normal(900, 60)     # 3 PM
        else:  # evening
            # Evening activities: 6-9 PM
            departure_times[i] = np.random.normal(1140, 45) # 7 PM
            return_times[i] = np.random.normal(1350, 45)    # 10:30 PM

    # Clip to valid range (0-1439 minutes)
    departure_times = np.clip(departure_times, 0, 1439).astype(np.uint16)
    return_times = np.clip(return_times, 0, 1439).astype(np.uint16)

    return home_cells, work_cells, departure_times, return_times


def apply_od_flows(home_cells: np.ndarray, work_cells: np.ndarray,
                   cells: List[Cell], od_flows: pd.DataFrame) -> np.ndarray:
    """Adjust work cell assignments based on LEHD OD flows."""

    # This is a simplified approach - for full implementation,
    # we would need to match cells to block groups and use the flow matrix

    # For now, we apply some spatial correlation
    # Agents are more likely to work close to home

    print("Applying spatial correlation to work locations...")

    # Build cell position array
    cell_positions = np.array([[c.lon, c.lat] for c in cells])

    # Employment cells
    employment = [i for i, c in enumerate(cells) if c.cell_type in [1, 2]]
    emp_positions = cell_positions[employment]
    emp_weights = np.array([cells[i].capacity for i in employment], dtype=np.float64)

    new_work_cells = np.zeros_like(work_cells)

    for i in tqdm(range(len(home_cells)), desc="Assigning work locations"):
        home_pos = cell_positions[home_cells[i]]

        # Distance to all employment cells
        distances = np.sqrt(np.sum((emp_positions - home_pos) ** 2, axis=1))

        # Decay function: weight by 1/distance^1.5, combined with capacity
        distance_weights = 1.0 / (distances + 0.01) ** 1.5
        combined_weights = emp_weights * distance_weights
        combined_weights /= combined_weights.sum()

        # Sample work cell
        work_idx = np.random.choice(len(employment), p=combined_weights)
        new_work_cells[i] = employment[work_idx]

    return new_work_cells


def export_agents_binary(home_cells: np.ndarray, work_cells: np.ndarray,
                         departure_times: np.ndarray, return_times: np.ndarray,
                         cells: List[Cell], output: Path):
    """Export agents as compact binary file.

    Format:
    - Header: magic (4 bytes), version (4 bytes), num_agents (4 bytes)
    - Agents: [home_cell: u32, work_cell: u32, departure: u16, return: u16,
               home_node: u32, work_node: u32] * num_agents
    """
    output.parent.mkdir(parents=True, exist_ok=True)

    num_agents = len(home_cells)

    with open(output, 'wb') as f:
        # Header
        f.write(b'AGNT')
        f.write(struct.pack('<I', 1))  # version
        f.write(struct.pack('<I', num_agents))

        # Agents
        for i in tqdm(range(num_agents), desc="Writing agents"):
            f.write(struct.pack('<I', home_cells[i]))
            f.write(struct.pack('<I', work_cells[i]))
            f.write(struct.pack('<H', departure_times[i]))
            f.write(struct.pack('<H', return_times[i]))
            f.write(struct.pack('<I', cells[home_cells[i]].network_node))
            f.write(struct.pack('<I', cells[work_cells[i]].network_node))

    print(f"Exported {num_agents} agents to {output}")
    print(f"File size: {output.stat().st_size / 1024 / 1024:.2f} MB")


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic population")
    parser.add_argument('--quick', action='store_true', help='Use quick (small) dataset')
    parser.add_argument('--num-agents', type=int, default=None,
                        help='Number of agents (default: based on cell capacity)')
    parser.add_argument('--seed', type=int, default=42, help='Random seed')
    args = parser.parse_args()

    suffix = "_quick" if args.quick else ""

    # Load cells
    cells = load_cells(quick=args.quick)
    if cells is None:
        return

    # Determine number of agents
    if args.num_agents:
        num_agents = args.num_agents
    else:
        # Based on residential capacity
        residential_capacity = sum(c.capacity for c in cells if c.cell_type == 0)
        # Assume 1.5 workers per household
        num_agents = int(residential_capacity * 1.5)
        if args.quick:
            num_agents = min(num_agents, 50000)
        else:
            num_agents = min(num_agents, 2000000)

    print(f"Generating {num_agents} agents...")

    # Generate base agents
    home_cells, work_cells, departure_times, return_times = generate_agents(
        cells, num_agents, seed=args.seed
    )

    # Try to load and apply OD flows
    od_flows = load_od_flows()
    if od_flows is not None:
        work_cells = apply_od_flows(home_cells, work_cells, cells, od_flows)

    # Export
    output_path = PROCESSED_DIR / f"agents{suffix}.bin"
    export_agents_binary(home_cells, work_cells, departure_times, return_times, cells, output_path)

    # Print statistics
    print("\nAgent statistics:")
    print(f"  Average departure time: {departure_times.mean():.0f} minutes ({departure_times.mean()/60:.1f} hours)")
    print(f"  Average return time: {return_times.mean():.0f} minutes ({return_times.mean()/60:.1f} hours)")


if __name__ == "__main__":
    main()
