// Type declarations for dynamically loaded WASM module
declare module '/wasm/traffic_simulation.js' {
  export interface SimulationStats {
    current_time: number;
    active_agents: number;
    total_agents: number;
    agents_at_home: number;
    agents_at_work: number;
    agents_traveling: number;
    avg_speed: number;
    avg_frustration: number;
    trips_completed: number;
  }

  export interface AgentDetails {
    id: number;
    status: string;
    home_lon: number;
    home_lat: number;
    work_lon: number;
    work_lat: number;
    current_lon: number;
    current_lat: number;
    progress: number;
    speed: number;
    frustration: number;
    departure_time: number;
    return_time: number;
  }

  export class Simulation {
    constructor();
    load_network(data: Uint8Array): boolean;
    load_cells(data: Uint8Array): boolean;
    load_agents(data: Uint8Array): boolean;
    tick(dt: number): void;
    get_visible_agents(minLon: number, maxLon: number, minLat: number, maxLat: number): Float32Array;
    get_agent_details(id: number): AgentDetails | null;
    get_stats(): SimulationStats;
    set_speed(multiplier: number): void;
    pause(): void;
    resume(): void;
    is_paused(): boolean;
    set_time(minutes: number): void;
    get_road_segments(): Float32Array;
    num_road_segments(): number;
    find_agent_at(lon: number, lat: number, radius: number): number;
  }

  export default function init(): Promise<void>;
}
