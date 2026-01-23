//! Fast traffic simulation with precomputed routes
//!
//! Key optimizations:
//! - No runtime pathfinding - routes precomputed by zone pair
//! - Minimal per-agent state: just (route_idx, edge_idx, progress)
//! - Event-driven departure scheduling
//! - Edge-based rendering (no spatial index needed)

mod network;
mod agents;
mod idm;
// mod spatial; // Not used in fast simulation

use wasm_bindgen::prelude::*;
use serde::{Serialize, Deserialize};
use std::io::{Cursor, Read};

#[cfg(feature = "console_error_panic_hook")]
pub fn set_panic_hook() {
    console_error_panic_hook::set_once();
}

#[wasm_bindgen]
extern "C" {
    #[wasm_bindgen(js_namespace = console)]
    fn log(s: &str);
}

macro_rules! console_log {
    ($($t:tt)*) => (log(&format_args!($($t)*).to_string()))
}

/// Simulation statistics
#[derive(Serialize, Deserialize)]
pub struct SimulationStats {
    pub current_time: f32,
    pub active_agents: u32,
    pub total_agents: u32,
    pub agents_at_home: u32,
    pub agents_at_work: u32,
    pub agents_traveling: u32,
    pub avg_speed: f32,
    pub avg_frustration: f32,
    pub trips_completed: u32,
}

/// Agent details for inspection
#[derive(Serialize, Deserialize)]
pub struct AgentDetails {
    pub id: u32,
    pub status: String,
    pub trip_type: String,
    pub home_lon: f32,
    pub home_lat: f32,
    pub work_lon: f32,
    pub work_lat: f32,
    pub current_lon: f32,
    pub current_lat: f32,
    pub progress: f32,
    pub speed: f32,
    pub frustration: f32,
    pub departure_time: u16,
    pub return_time: u16,
}

/// Convert trip type ID to human-readable name
fn trip_type_name(id: u8) -> &'static str {
    match id {
        0 => "Commute",
        1 => "Early Commute",
        2 => "Construction",
        3 => "Morning Shift",
        4 => "Evening Shift",
        5 => "Night Shift",
        6 => "Healthcare Appt",
        7 => "Healthcare Worker",
        8 => "Emergency",
        9 => "School Dropoff",
        10 => "School Pickup",
        11 => "Grocery",
        12 => "Errands",
        13 => "Morning Gym",
        14 => "Evening Gym",
        15 => "Park/Recreation",
        16 => "Dinner Out",
        17 => "Nightlife",
        18 => "Late Night Return",
        19 => "Airport Departure",
        20 => "Airport Arrival",
        21 => "Delivery",
        22 => "Food Delivery (Lunch)",
        23 => "Food Delivery (Dinner)",
        24 => "Police Patrol",
        25 => "Church",
        26 => "Social Visit",
        27 => "Coffee Run",
        28 => "Overnight Trucking",
        29 => "Red-Eye Arrival",
        30 => "Bar Worker",
        31 => "Night Nurse (Home)",
        32 => "Night Nurse (Work)",
        33 => "Late Night Uber",
        34 => "Early Baker",
        35 => "Newspaper Delivery",
        36 => "24hr Store",
        _ => "Unknown",
    }
}

/// Get destination name based on trip type
fn trip_destination(id: u8) -> &'static str {
    match id {
        0..=5 => "Work",
        6 => "Doctor",
        7 => "Hospital",
        8 => "Emergency",
        9 | 10 => "School",
        11 => "Grocery Store",
        12 => "Errands",
        13 | 14 => "Gym",
        15 => "Park",
        16 => "Restaurant",
        17 => "Bar/Club",
        18 => "Home",
        19 => "Airport",
        20 => "Home",
        21..=23 => "Delivery",
        24 => "Patrol",
        25 => "Church",
        26 => "Friend's Place",
        27 => "Coffee Shop",
        28 => "Warehouse",
        29 => "Home",
        30 => "Home",
        31 => "Home",
        32 => "Hospital",
        33 => "Home",
        34 => "Bakery",
        35 => "Route",
        36 => "Store",
        _ => "Destination",
    }
}

// ============ Network Data ============

struct Node {
    lon: f32,
    lat: f32,
}

struct Edge {
    from: u32,
    to: u32,
    length: f32,
    speed: f32,  // m/s
}

struct Network {
    nodes: Vec<Node>,
    edges: Vec<Edge>,
}

impl Network {
    fn new() -> Self {
        Network { nodes: Vec::new(), edges: Vec::new() }
    }

    fn load(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);
        let mut buf4 = [0u8; 4];

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        if &buf4 != b"ROAD" {
            return Err("Invalid network magic".to_string());
        }

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?; // version
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_nodes = u32::from_le_bytes(buf4) as usize;
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_edges = u32::from_le_bytes(buf4) as usize;

        self.nodes.clear();
        self.nodes.reserve(num_nodes);
        for _ in 0..num_nodes {
            let mut buf8 = [0u8; 8];
            cursor.read_exact(&mut buf8).map_err(|e| e.to_string())?;
            let lon = f32::from_le_bytes([buf8[0], buf8[1], buf8[2], buf8[3]]);
            let lat = f32::from_le_bytes([buf8[4], buf8[5], buf8[6], buf8[7]]);
            self.nodes.push(Node { lon, lat });
        }

        self.edges.clear();
        self.edges.reserve(num_edges);
        for _ in 0..num_edges {
            let mut buf16 = [0u8; 16];
            cursor.read_exact(&mut buf16).map_err(|e| e.to_string())?;
            let from = u32::from_le_bytes([buf16[0], buf16[1], buf16[2], buf16[3]]);
            let to = u32::from_le_bytes([buf16[4], buf16[5], buf16[6], buf16[7]]);
            let length = f32::from_le_bytes([buf16[8], buf16[9], buf16[10], buf16[11]]);
            let speed_kmh = buf16[12] as f32;
            let speed = speed_kmh.max(10.0) * 1000.0 / 3600.0; // km/h to m/s
            self.edges.push(Edge { from, to, length, speed });
        }

        Ok(())
    }

    fn interpolate(&self, edge_id: u32, progress: f32) -> Option<(f32, f32, f32)> {
        let edge = self.edges.get(edge_id as usize)?;
        let from = self.nodes.get(edge.from as usize)?;
        let to = self.nodes.get(edge.to as usize)?;

        let lon = from.lon + (to.lon - from.lon) * progress;
        let lat = from.lat + (to.lat - from.lat) * progress;
        // atan2(dy, dx) gives angle from east (positive x-axis), matching quad orientation
        let heading = (to.lat - from.lat).atan2(to.lon - from.lon);

        Some((lon, lat, heading))
    }

    fn get_segments_for_render(&self) -> Vec<f32> {
        let mut result = Vec::with_capacity(self.edges.len() * 5);
        for edge in &self.edges {
            if let (Some(from), Some(to)) = (
                self.nodes.get(edge.from as usize),
                self.nodes.get(edge.to as usize)
            ) {
                result.push(from.lon);
                result.push(from.lat);
                result.push(to.lon);
                result.push(to.lat);
                result.push(1.0); // road type placeholder
            }
        }
        result
    }
}

// ============ Routes Data ============

struct Zone {
    lon: f32,
    lat: f32,
}

const NO_EDGE: u32 = 0xFFFFFFFF;

struct Routes {
    zones: Vec<Zone>,
    node_to_zone: Vec<u16>,
    predecessor_to_centroid: Vec<u32>,  // first-mile: edge toward zone centroid
    successor_from_centroid: Vec<u32>,  // last-mile: edge from centroid direction
    route_index: Vec<(u32, u16)>,       // (offset, length) for each zone pair
    route_data: Vec<u32>,               // flat array of edge IDs
    num_zones: usize,
}

impl Routes {
    fn new() -> Self {
        Routes {
            zones: Vec::new(),
            node_to_zone: Vec::new(),
            predecessor_to_centroid: Vec::new(),
            successor_from_centroid: Vec::new(),
            route_index: Vec::new(),
            route_data: Vec::new(),
            num_zones: 0,
        }
    }

    fn load(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);
        let mut buf4 = [0u8; 4];

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        if &buf4 != b"ROUT" {
            return Err("Invalid routes magic".to_string());
        }

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let version = u32::from_le_bytes(buf4);

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_zones = u32::from_le_bytes(buf4) as usize;
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_routes = u32::from_le_bytes(buf4) as usize;
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_nodes = u32::from_le_bytes(buf4) as usize;

        self.num_zones = num_zones;

        // Read zones
        self.zones.clear();
        self.zones.reserve(num_zones);
        for _ in 0..num_zones {
            let mut buf12 = [0u8; 12];
            cursor.read_exact(&mut buf12).map_err(|e| e.to_string())?;
            let lon = f32::from_le_bytes([buf12[0], buf12[1], buf12[2], buf12[3]]);
            let lat = f32::from_le_bytes([buf12[4], buf12[5], buf12[6], buf12[7]]);
            self.zones.push(Zone { lon, lat });
        }

        // Read node-to-zone
        self.node_to_zone.clear();
        self.node_to_zone.reserve(num_nodes);
        for _ in 0..num_nodes {
            let mut buf2 = [0u8; 2];
            cursor.read_exact(&mut buf2).map_err(|e| e.to_string())?;
            self.node_to_zone.push(u16::from_le_bytes(buf2));
        }

        // Version 2+: read first/last mile data
        if version >= 2 {
            // Predecessor to centroid (first-mile)
            self.predecessor_to_centroid.clear();
            self.predecessor_to_centroid.reserve(num_nodes);
            for _ in 0..num_nodes {
                cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
                self.predecessor_to_centroid.push(u32::from_le_bytes(buf4));
            }

            // Successor from centroid (last-mile)
            self.successor_from_centroid.clear();
            self.successor_from_centroid.reserve(num_nodes);
            for _ in 0..num_nodes {
                cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
                self.successor_from_centroid.push(u32::from_le_bytes(buf4));
            }
        }

        // Read route index
        self.route_index.clear();
        self.route_index.reserve(num_routes);
        for _ in 0..num_routes {
            let mut buf6 = [0u8; 6];
            cursor.read_exact(&mut buf6).map_err(|e| e.to_string())?;
            let offset = u32::from_le_bytes([buf6[0], buf6[1], buf6[2], buf6[3]]);
            let length = u16::from_le_bytes([buf6[4], buf6[5]]);
            self.route_index.push((offset, length));
        }

        // Read route data
        let remaining = data.len() - cursor.position() as usize;
        let num_edges = remaining / 4;
        self.route_data.clear();
        self.route_data.reserve(num_edges);
        for _ in 0..num_edges {
            cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
            self.route_data.push(u32::from_le_bytes(buf4));
        }

        Ok(())
    }

    fn get_zone_route(&self, from_zone: u16, to_zone: u16) -> &[u32] {
        let idx = (from_zone as usize) * self.num_zones + (to_zone as usize);
        if idx >= self.route_index.len() {
            return &[];
        }
        let (offset, length) = self.route_index[idx];
        let start = offset as usize;
        let end = start + length as usize;
        if end > self.route_data.len() {
            return &[];
        }
        &self.route_data[start..end]
    }

    /// Build first-mile path from a node to its zone centroid
    fn get_first_mile(&self, start_node: u32, edges: &[Edge]) -> Vec<u32> {
        let mut path = Vec::new();
        let mut current = start_node as usize;

        // Follow predecessor edges toward centroid (max 1000 to prevent infinite loops)
        for _ in 0..1000 {
            if current >= self.predecessor_to_centroid.len() {
                break;
            }
            let edge_id = self.predecessor_to_centroid[current];
            if edge_id == NO_EDGE {
                break; // Reached centroid or no path
            }
            path.push(edge_id);
            // Move to the next node (edge.to for predecessor means we go toward centroid)
            if let Some(edge) = edges.get(edge_id as usize) {
                current = edge.to as usize;
            } else {
                break;
            }
        }
        path
    }

    /// Build last-mile path from zone centroid to destination node
    fn get_last_mile(&self, end_node: u32, edges: &[Edge]) -> Vec<u32> {
        // We need to reconstruct path from centroid to end_node
        // successor_from_centroid[node] = edge that leads TO this node from centroid direction
        // So we trace backward from end_node and reverse
        let mut path = Vec::new();
        let mut current = end_node as usize;

        for _ in 0..1000 {
            if current >= self.successor_from_centroid.len() {
                break;
            }
            let edge_id = self.successor_from_centroid[current];
            if edge_id == NO_EDGE {
                break; // Reached centroid or no path
            }
            path.push(edge_id);
            // Move backward (edge.from is where we came from)
            if let Some(edge) = edges.get(edge_id as usize) {
                current = edge.from as usize;
            } else {
                break;
            }
        }
        path.reverse(); // Reverse to get centroid -> end_node order
        path
    }

    /// Build complete route: first_mile + zone_route + last_mile
    fn build_full_route(&self, home_node: u32, work_node: u32, home_zone: u16, work_zone: u16, edges: &[Edge]) -> Vec<u32> {
        let mut full_route = Vec::new();

        // First mile: home_node -> home_zone centroid
        let first_mile = self.get_first_mile(home_node, edges);
        full_route.extend_from_slice(&first_mile);

        // Zone-to-zone route
        let zone_route = self.get_zone_route(home_zone, work_zone);
        full_route.extend_from_slice(zone_route);

        // Last mile: work_zone centroid -> work_node
        let last_mile = self.get_last_mile(work_node, edges);
        full_route.extend_from_slice(&last_mile);

        full_route
    }
}

// ============ Agents ============

#[derive(Clone, Copy, PartialEq, Eq)]
enum Status {
    AtHome,
    ToWork,
    AtWork,
    ToHome,
}

struct AgentData {
    home_zone: Vec<u16>,
    work_zone: Vec<u16>,  // now "dest_zone" conceptually
    home_node: Vec<u32>,
    work_node: Vec<u32>,  // now "dest_node" conceptually
    departure_time: Vec<u16>,
    return_time: Vec<u16>,
    trip_type: Vec<u8>,   // trip type ID (optional, for future use)
    status: Vec<Status>,
}

// Traveling agent state
struct Traveler {
    agent_id: u32,
    route: Vec<u32>,      // full route (first mile + zone route + last mile)
    route_idx: usize,     // current index in route
    edge_id: u32,         // current edge
    progress: f32,        // 0-1 along current edge
    to_work: bool,        // direction
}

struct TravelState {
    travelers: Vec<Traveler>,
}

impl AgentData {
    fn new() -> Self {
        AgentData {
            home_zone: Vec::new(),
            work_zone: Vec::new(),
            home_node: Vec::new(),
            work_node: Vec::new(),
            departure_time: Vec::new(),
            return_time: Vec::new(),
            trip_type: Vec::new(),
            status: Vec::new(),
        }
    }

    fn load(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);
        let mut buf4 = [0u8; 4];

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        if &buf4 != b"AGNT" {
            return Err("Invalid agents magic".to_string());
        }

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let version = u32::from_le_bytes(buf4);

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_agents = u32::from_le_bytes(buf4) as usize;

        self.home_zone.clear();
        self.home_zone.reserve(num_agents);
        self.work_zone.clear();
        self.work_zone.reserve(num_agents);
        self.home_node.clear();
        self.home_node.reserve(num_agents);
        self.work_node.clear();
        self.work_node.reserve(num_agents);
        self.departure_time.clear();
        self.departure_time.reserve(num_agents);
        self.return_time.clear();
        self.return_time.reserve(num_agents);
        self.trip_type.clear();
        self.trip_type.reserve(num_agents);
        self.status.clear();
        self.status.resize(num_agents, Status::AtHome);

        if version == 4 {
            // Version 4: with trip types (17 bytes per agent)
            for _ in 0..num_agents {
                let mut buf17 = [0u8; 17];
                cursor.read_exact(&mut buf17).map_err(|e| e.to_string())?;
                self.home_zone.push(u16::from_le_bytes([buf17[0], buf17[1]]));
                self.work_zone.push(u16::from_le_bytes([buf17[2], buf17[3]]));
                self.home_node.push(u32::from_le_bytes([buf17[4], buf17[5], buf17[6], buf17[7]]));
                self.work_node.push(u32::from_le_bytes([buf17[8], buf17[9], buf17[10], buf17[11]]));
                self.departure_time.push(u16::from_le_bytes([buf17[12], buf17[13]]));
                self.return_time.push(u16::from_le_bytes([buf17[14], buf17[15]]));
                self.trip_type.push(buf17[16]);
            }
        } else if version == 3 {
            // Version 3: with node IDs (16 bytes per agent)
            for _ in 0..num_agents {
                let mut buf16 = [0u8; 16];
                cursor.read_exact(&mut buf16).map_err(|e| e.to_string())?;
                self.home_zone.push(u16::from_le_bytes([buf16[0], buf16[1]]));
                self.work_zone.push(u16::from_le_bytes([buf16[2], buf16[3]]));
                self.home_node.push(u32::from_le_bytes([buf16[4], buf16[5], buf16[6], buf16[7]]));
                self.work_node.push(u32::from_le_bytes([buf16[8], buf16[9], buf16[10], buf16[11]]));
                self.departure_time.push(u16::from_le_bytes([buf16[12], buf16[13]]));
                self.return_time.push(u16::from_le_bytes([buf16[14], buf16[15]]));
                self.trip_type.push(0); // Default trip type
            }
        } else if version == 2 {
            // Version 2: zone-only (8 bytes per agent) - backwards compatibility
            for _ in 0..num_agents {
                let mut buf8 = [0u8; 8];
                cursor.read_exact(&mut buf8).map_err(|e| e.to_string())?;
                self.home_zone.push(u16::from_le_bytes([buf8[0], buf8[1]]));
                self.work_zone.push(u16::from_le_bytes([buf8[2], buf8[3]]));
                self.home_node.push(0); // No node info
                self.work_node.push(0);
                self.departure_time.push(u16::from_le_bytes([buf8[4], buf8[5]]));
                self.return_time.push(u16::from_le_bytes([buf8[6], buf8[7]]));
                self.trip_type.push(0); // Default trip type
            }
        } else {
            return Err(format!("Unsupported agents version: {}", version));
        }

        Ok(())
    }

    fn len(&self) -> usize {
        self.home_zone.len()
    }
}

// ============ Main Simulation ============

#[wasm_bindgen]
pub struct Simulation {
    network: Network,
    routes: Routes,
    agents: AgentData,
    travelers: TravelState,

    current_time: f32,
    speed_multiplier: f32,
    paused: bool,
    trips_completed: u32,
}

#[wasm_bindgen]
impl Simulation {
    #[wasm_bindgen(constructor)]
    pub fn new() -> Simulation {
        #[cfg(feature = "console_error_panic_hook")]
        set_panic_hook();

        console_log!("Fast simulation created");

        Simulation {
            network: Network::new(),
            routes: Routes::new(),
            agents: AgentData::new(),
            travelers: TravelState { travelers: Vec::new() },
            current_time: 270.0,  // Start at 4:30 AM
            speed_multiplier: 1.0,
            paused: false,
            trips_completed: 0,
        }
    }

    #[wasm_bindgen]
    pub fn load_network(&mut self, data: &[u8]) -> bool {
        match self.network.load(data) {
            Ok(_) => {
                console_log!("Loaded {} nodes, {} edges", self.network.nodes.len(), self.network.edges.len());
                true
            }
            Err(e) => {
                console_log!("Network load error: {}", e);
                false
            }
        }
    }

    #[wasm_bindgen]
    pub fn load_routes(&mut self, data: &[u8]) -> bool {
        match self.routes.load(data) {
            Ok(_) => {
                console_log!("Loaded {} zones, {} route edges", self.routes.zones.len(), self.routes.route_data.len());
                true
            }
            Err(e) => {
                console_log!("Routes load error: {}", e);
                false
            }
        }
    }

    #[wasm_bindgen]
    pub fn load_agents(&mut self, data: &[u8]) -> bool {
        match self.agents.load(data) {
            Ok(_) => {
                console_log!("Loaded {} agents", self.agents.len());
                true
            }
            Err(e) => {
                console_log!("Agents load error: {}", e);
                false
            }
        }
    }

    // Keep old API for compatibility
    #[wasm_bindgen]
    pub fn load_cells(&mut self, _data: &[u8]) -> bool {
        true // No-op, cells not needed in fast sim
    }

    #[wasm_bindgen]
    pub fn tick(&mut self, dt: f32) {
        if self.paused {
            return;
        }

        // dt is in seconds from JavaScript, convert to minutes
        let sim_minutes = (dt / 60.0) * self.speed_multiplier;
        self.current_time += sim_minutes;

        if self.current_time >= 1440.0 {
            self.current_time -= 1440.0;
            self.trips_completed = 0;
        }

        let current_minutes = self.current_time as u16;

        // Check departures (only agents not traveling)
        for i in 0..self.agents.len() {
            match self.agents.status[i] {
                Status::AtHome => {
                    let dep = self.agents.departure_time[i];
                    if current_minutes >= dep && current_minutes < dep + 2 {
                        self.start_trip(i as u32, true);
                    }
                }
                Status::AtWork => {
                    let ret = self.agents.return_time[i];
                    if current_minutes >= ret && current_minutes < ret + 2 {
                        self.start_trip(i as u32, false);
                    }
                }
                _ => {}
            }
        }

        // Update travelers
        let dt_seconds = sim_minutes * 60.0;
        let mut completed = Vec::new();

        for (ti, traveler) in self.travelers.travelers.iter_mut().enumerate() {
            if let Some(edge) = self.network.edges.get(traveler.edge_id as usize) {
                // Simple movement: progress += dt * speed / length
                let speed = edge.speed;
                traveler.progress += dt_seconds * speed / edge.length;

                // Edge complete?
                if traveler.progress >= 1.0 {
                    traveler.route_idx += 1;

                    if traveler.route_idx >= traveler.route.len() {
                        // Trip complete
                        completed.push(ti);
                    } else {
                        // Next edge
                        traveler.edge_id = traveler.route[traveler.route_idx];
                        traveler.progress = 0.0;
                    }
                }
            }
        }

        // Remove completed (reverse order)
        for &ti in completed.iter().rev() {
            let traveler = &self.travelers.travelers[ti];
            let agent_idx = traveler.agent_id as usize;

            self.agents.status[agent_idx] = if traveler.to_work {
                Status::AtWork
            } else {
                Status::AtHome
            };

            self.travelers.travelers.swap_remove(ti);
            self.trips_completed += 1;
        }
    }

    fn start_trip(&mut self, agent_id: u32, to_work: bool) {
        let idx = agent_id as usize;

        let (from_zone, to_zone, from_node, to_node) = if to_work {
            (
                self.agents.home_zone[idx],
                self.agents.work_zone[idx],
                self.agents.home_node[idx],
                self.agents.work_node[idx],
            )
        } else {
            (
                self.agents.work_zone[idx],
                self.agents.home_zone[idx],
                self.agents.work_node[idx],
                self.agents.home_node[idx],
            )
        };

        // Build full route: first_mile + zone_route + last_mile
        let route = self.routes.build_full_route(from_node, to_node, from_zone, to_zone, &self.network.edges);

        if route.is_empty() {
            return; // No route
        }

        self.agents.status[idx] = if to_work { Status::ToWork } else { Status::ToHome };

        self.travelers.travelers.push(Traveler {
            agent_id,
            route: route.clone(),
            route_idx: 0,
            edge_id: route[0],
            progress: 0.0,
            to_work,
        });
    }

    #[wasm_bindgen]
    pub fn get_visible_agents(&self, min_lon: f32, max_lon: f32, min_lat: f32, max_lat: f32) -> Vec<f32> {
        // Returns 6 floats per agent: [lon, lat, heading, speed, frustration, trip_type]
        let mut result = Vec::with_capacity(self.travelers.travelers.len() * 6);

        for traveler in &self.travelers.travelers {
            if let Some((lon, lat, heading)) = self.network.interpolate(traveler.edge_id, traveler.progress) {
                // Bounds check
                if lon >= min_lon && lon <= max_lon && lat >= min_lat && lat <= max_lat {
                    let edge = &self.network.edges[traveler.edge_id as usize];
                    let trip_type = self.agents.trip_type.get(traveler.agent_id as usize)
                        .copied()
                        .unwrap_or(0) as f32;
                    result.push(lon);
                    result.push(lat);
                    result.push(heading);
                    result.push(edge.speed);
                    result.push(0.0); // frustration placeholder
                    result.push(trip_type);
                }
            }
        }

        result
    }

    #[wasm_bindgen]
    pub fn get_stats(&self) -> JsValue {
        let mut at_home = 0u32;
        let mut at_work = 0u32;
        for &status in &self.agents.status {
            match status {
                Status::AtHome => at_home += 1,
                Status::AtWork => at_work += 1,
                _ => {}
            }
        }

        let traveling = self.travelers.travelers.len() as u32;
        let avg_speed = if traveling > 0 {
            self.travelers.travelers.iter()
                .filter_map(|t| self.network.edges.get(t.edge_id as usize))
                .map(|e| e.speed)
                .sum::<f32>() / traveling as f32
        } else {
            0.0
        };

        let stats = SimulationStats {
            current_time: self.current_time,
            active_agents: traveling,
            total_agents: self.agents.len() as u32,
            agents_at_home: at_home,
            agents_at_work: at_work,
            agents_traveling: traveling,
            avg_speed,
            avg_frustration: 0.0,
            trips_completed: self.trips_completed,
        };

        serde_wasm_bindgen::to_value(&stats).unwrap_or(JsValue::NULL)
    }

    #[wasm_bindgen]
    pub fn get_agent_details(&self, id: u32) -> JsValue {
        let idx = id as usize;
        if idx >= self.agents.len() {
            return JsValue::NULL;
        }

        let home_zone = self.agents.home_zone[idx] as usize;
        let work_zone = self.agents.work_zone[idx] as usize;

        let (home_lon, home_lat) = self.routes.zones.get(home_zone)
            .map(|z| (z.lon, z.lat))
            .unwrap_or((0.0, 0.0));
        let (work_lon, work_lat) = self.routes.zones.get(work_zone)
            .map(|z| (z.lon, z.lat))
            .unwrap_or((0.0, 0.0));

        // Find if traveling
        let mut current_lon = home_lon;
        let mut current_lat = home_lat;
        let mut speed = 0.0;
        let mut progress = 0.0;

        for traveler in &self.travelers.travelers {
            if traveler.agent_id == id {
                if let Some((lon, lat, _)) = self.network.interpolate(traveler.edge_id, traveler.progress) {
                    current_lon = lon;
                    current_lat = lat;
                }
                if let Some(edge) = self.network.edges.get(traveler.edge_id as usize) {
                    speed = edge.speed;
                }

                if !traveler.route.is_empty() {
                    progress = (traveler.route_idx as f32 + traveler.progress) / traveler.route.len() as f32;
                }
                break;
            }
        }

        let trip_type_id = self.agents.trip_type.get(idx).copied().unwrap_or(0);
        let destination = trip_destination(trip_type_id);

        let status = match self.agents.status[idx] {
            Status::AtHome => "At Home".to_string(),
            Status::ToWork => format!("Traveling to {}", destination),
            Status::AtWork => format!("At {}", destination),
            Status::ToHome => "Traveling Home".to_string(),
        };

        let details = AgentDetails {
            id,
            status,
            trip_type: trip_type_name(trip_type_id).to_string(),
            home_lon,
            home_lat,
            work_lon,
            work_lat,
            current_lon,
            current_lat,
            progress,
            speed,
            frustration: 0.0,
            departure_time: self.agents.departure_time[idx],
            return_time: self.agents.return_time[idx],
        };

        serde_wasm_bindgen::to_value(&details).unwrap_or(JsValue::NULL)
    }

    #[wasm_bindgen]
    pub fn set_speed(&mut self, multiplier: f32) {
        self.speed_multiplier = multiplier.max(0.0).min(1000.0);
    }

    #[wasm_bindgen]
    pub fn pause(&mut self) {
        self.paused = true;
    }

    #[wasm_bindgen]
    pub fn resume(&mut self) {
        self.paused = false;
    }

    #[wasm_bindgen]
    pub fn is_paused(&self) -> bool {
        self.paused
    }

    #[wasm_bindgen]
    pub fn set_time(&mut self, minutes: f32) {
        self.current_time = minutes.max(0.0).min(1439.0);
    }

    #[wasm_bindgen]
    pub fn get_road_segments(&self) -> Vec<f32> {
        self.network.get_segments_for_render()
    }

    #[wasm_bindgen]
    pub fn num_road_segments(&self) -> u32 {
        self.network.edges.len() as u32
    }

    #[wasm_bindgen]
    pub fn find_agent_at(&self, lon: f32, lat: f32, radius: f32) -> i32 {
        let mut best_id = -1i32;
        let mut best_dist = radius * radius;

        for traveler in &self.travelers.travelers {
            if let Some((agent_lon, agent_lat, _)) = self.network.interpolate(traveler.edge_id, traveler.progress) {
                let dx = agent_lon - lon;
                let dy = agent_lat - lat;
                let dist_sq = dx * dx + dy * dy;

                if dist_sq < best_dist {
                    best_dist = dist_sq;
                    best_id = traveler.agent_id as i32;
                }
            }
        }

        best_id
    }
}

impl Default for Simulation {
    fn default() -> Self {
        Self::new()
    }
}
