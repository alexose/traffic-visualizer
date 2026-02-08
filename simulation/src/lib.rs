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

// ============ Parking Data ============

/// A parked vehicle with position for rendering
struct ParkedVehicle {
    agent_idx: u32,
    lon: f32,
    lat: f32,
    edge_id: u32,
    edge_offset: f32,  // Position along edge (0-1)
    side_offset: f32,  // Offset perpendicular to road (-1 to 1)
}

/// Simple pseudo-random number generator for parking distribution
fn simple_hash(seed: u32) -> f32 {
    // Simple hash to get pseudo-random 0-1 value
    let x = seed.wrapping_mul(1103515245).wrapping_add(12345);
    ((x >> 16) & 0x7FFF) as f32 / 32767.0
}

/// An agent cruising for parking
struct Cruiser {
    agent_idx: u32,
    target_zone: u16,
    cruise_start_time: f32,
    cruise_route: Vec<u32>,  // Edges to traverse while cruising
    route_idx: usize,
    edge_progress: f32,
    lane: u8,                // which lane the cruiser is in
}

/// Parking state for the entire simulation
struct ParkingState {
    // Per-zone parking capacity
    street_capacity: Vec<u16>,     // Street parking spots per zone
    offstreet_capacity: Vec<u16>,  // Garage/lot spots per zone
    metered_capacity: Vec<u16>,    // Metered spots per zone

    // Per-zone parking occupancy
    street_occupied: Vec<u16>,     // Currently parked on street
    offstreet_occupied: Vec<u16>,  // Currently in garages

    // Parked vehicles (for rendering)
    parked_vehicles: Vec<ParkedVehicle>,

    // Cruising agents
    cruisers: Vec<Cruiser>,
    total_cruise_time: f32,  // Accumulated cruise time for statistics
    cruises_completed: u32,  // Number of completed cruises (found parking)
}

impl ParkingState {
    fn new() -> Self {
        ParkingState {
            street_capacity: Vec::new(),
            offstreet_capacity: Vec::new(),
            metered_capacity: Vec::new(),
            street_occupied: Vec::new(),
            offstreet_occupied: Vec::new(),
            parked_vehicles: Vec::new(),
            cruisers: Vec::new(),
            total_cruise_time: 0.0,
            cruises_completed: 0,
        }
    }

    fn load(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);
        let mut buf4 = [0u8; 4];

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        if &buf4 != b"PARK" {
            return Err("Invalid parking magic".to_string());
        }

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let _version = u32::from_le_bytes(buf4);

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_zones = u32::from_le_bytes(buf4) as usize;

        // Clear existing data
        self.street_capacity.clear();
        self.street_capacity.reserve(num_zones);
        self.offstreet_capacity.clear();
        self.offstreet_capacity.reserve(num_zones);
        self.metered_capacity.clear();
        self.metered_capacity.reserve(num_zones);

        // Read per-zone data: [street: u16, offstreet: u16, metered: u16]
        for _ in 0..num_zones {
            let mut buf6 = [0u8; 6];
            cursor.read_exact(&mut buf6).map_err(|e| e.to_string())?;
            let street = u16::from_le_bytes([buf6[0], buf6[1]]);
            let offstreet = u16::from_le_bytes([buf6[2], buf6[3]]);
            let metered = u16::from_le_bytes([buf6[4], buf6[5]]);

            // If zone has no parking data, give it baseline residential capacity
            let street = if street == 0 && offstreet == 0 { 50 } else { street };

            self.street_capacity.push(street);
            self.offstreet_capacity.push(offstreet);
            self.metered_capacity.push(metered);
        }

        // Initialize occupancy arrays
        self.street_occupied = vec![0; num_zones];
        self.offstreet_occupied = vec![0; num_zones];

        Ok(())
    }

    /// Get total capacity for a zone
    fn total_capacity(&self, zone: usize) -> u16 {
        self.street_capacity.get(zone).copied().unwrap_or(0)
            + self.offstreet_capacity.get(zone).copied().unwrap_or(0)
    }

    /// Get total occupied for a zone
    fn total_occupied(&self, zone: usize) -> u16 {
        self.street_occupied.get(zone).copied().unwrap_or(0)
            + self.offstreet_occupied.get(zone).copied().unwrap_or(0)
    }

    /// Get street parking occupancy ratio for a zone (0.0 - 1.0)
    fn street_occupancy_ratio(&self, zone: usize) -> f32 {
        let capacity = self.street_capacity.get(zone).copied().unwrap_or(0);
        let occupied = self.street_occupied.get(zone).copied().unwrap_or(0);
        if capacity == 0 {
            return 0.0;
        }
        (occupied as f32) / (capacity as f32)
    }

    /// Try to find parking in a zone. Returns true if spot found.
    fn try_park(&mut self, zone: usize) -> bool {
        // Try off-street first (doesn't affect road capacity)
        let offstreet_cap = self.offstreet_capacity.get(zone).copied().unwrap_or(0);
        let offstreet_occ = self.offstreet_occupied.get(zone).copied().unwrap_or(0);

        if offstreet_occ < offstreet_cap {
            if let Some(occ) = self.offstreet_occupied.get_mut(zone) {
                *occ += 1;
            }
            return true;
        }

        // Try street parking
        let street_cap = self.street_capacity.get(zone).copied().unwrap_or(0);
        let street_occ = self.street_occupied.get(zone).copied().unwrap_or(0);

        if street_occ < street_cap {
            if let Some(occ) = self.street_occupied.get_mut(zone) {
                *occ += 1;
            }
            return true;
        }

        // If zone has no parking data at all, assume unlimited residential parking
        // (this handles zones outside the downtown parking data coverage)
        if offstreet_cap == 0 && street_cap == 0 {
            // Expand capacity dynamically for residential areas
            if zone < self.street_capacity.len() {
                self.street_capacity[zone] = 100;  // Give zone some capacity
            }
            if let Some(occ) = self.street_occupied.get_mut(zone) {
                *occ += 1;
            }
            return true;
        }

        false
    }

    /// Release a parking spot in a zone
    fn release_spot(&mut self, zone: usize) {
        // Release from street first (more likely for short trips)
        let street_occ = self.street_occupied.get(zone).copied().unwrap_or(0);
        if street_occ > 0 {
            if let Some(occ) = self.street_occupied.get_mut(zone) {
                *occ = occ.saturating_sub(1);
            }
            return;
        }

        // Release from off-street
        if let Some(occ) = self.offstreet_occupied.get_mut(zone) {
            *occ = occ.saturating_sub(1);
        }
    }

    /// Get aggregate statistics
    fn get_stats(&self) -> ParkingStats {
        let total_capacity: u32 = self.street_capacity.iter()
            .zip(self.offstreet_capacity.iter())
            .map(|(s, o)| (*s as u32) + (*o as u32))
            .sum();

        let parked_count: u32 = self.street_occupied.iter()
            .zip(self.offstreet_occupied.iter())
            .map(|(s, o)| (*s as u32) + (*o as u32))
            .sum();

        let avg_cruise_time = if self.cruises_completed > 0 {
            self.total_cruise_time / self.cruises_completed as f32
        } else {
            0.0
        };

        ParkingStats {
            total_capacity,
            parked_count,
            cruising_count: self.cruisers.len() as u32,
            avg_cruise_time,
        }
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
    speed: f32,      // free-flow speed (m/s)
    capacity: u16,   // vehicles per hour (derived from lanes + road_type)
    lanes: u8,
    road_type: u8,   // 0=highway, 1=arterial, 2=collector, 3=local
    is_bottleneck: bool, // True if this edge is a lane drop or merge point
}

/// Congestion state for all edges
struct CongestionState {
    occupancy: Vec<u16>,        // agents currently on each edge
    cached_speed: Vec<f32>,     // last computed congested speed
    last_update_time: f32,      // sim time of last bulk update

    // Flow constraint tracking (reset each tick)
    exits_this_tick: Vec<u16>,  // how many vehicles exited each edge this tick
    max_exits_per_tick: Vec<f32>, // precomputed max flow rate per edge
}

impl CongestionState {
    fn new(num_edges: usize) -> Self {
        CongestionState {
            occupancy: vec![0; num_edges],
            cached_speed: Vec::new(),
            last_update_time: -1.0,
            exits_this_tick: vec![0; num_edges],
            max_exits_per_tick: Vec::new(),
        }
    }

    fn initialize_speeds(&mut self, edges: &[Edge]) {
        self.occupancy.resize(edges.len(), 0);
        self.cached_speed = edges.iter().map(|e| e.speed).collect();
        self.exits_this_tick.resize(edges.len(), 0);

        // Precompute max flow rates (vehicles per second) for each edge
        //
        // Key insight: On highways, edge boundaries are arbitrary (just where OSM
        // ways were split at interchanges). Traffic should flow freely between
        // highway segments - the constraint is capacity (how many cars fit), not
        // an artificial flow limit at each boundary.
        //
        // For non-highway roads with actual intersections, flow limits model
        // signal timing and turning movements.
        //
        // We scale flow by edge length - longer edges should allow more throughput
        // since vehicles spend more time on them before reaching the "boundary".
        self.max_exits_per_tick = edges.iter().map(|e| {
            // Base flow rate per lane per second at an intersection
            let base_flow_per_lane = match e.road_type {
                0 => 2.0,   // Highway: very high - no real intersection
                1 => 0.4,   // Arterial: ~1440 veh/hr/lane (signal-controlled)
                2 => 0.3,   // Collector: ~1080 veh/hr/lane
                _ => 0.2,   // Local: ~720 veh/hr/lane
            };

            // Scale by edge length: longer edges = more throughput
            // A 1km highway segment should allow ~10x the flow of a 100m segment
            // since vehicles have 10x more "travel time" before hitting the boundary
            let length_factor = (e.length / 200.0).max(1.0).min(10.0);

            // For highways, also scale by lanes more aggressively
            // (highway lanes are "true" lanes, not turn lanes)
            let lane_factor = if e.road_type == 0 {
                e.lanes.max(1) as f32 * 1.5  // highways get bonus
            } else {
                e.lanes.max(1) as f32
            };

            base_flow_per_lane * lane_factor * length_factor
        }).collect();
    }

    /// Reset exit counts at start of each tick
    fn reset_exits(&mut self) {
        for count in &mut self.exits_this_tick {
            *count = 0;
        }
    }

    /// Check if a vehicle can exit this edge (flow constraint)
    /// Returns true if exit is allowed, false if must wait
    fn can_exit(&self, edge_id: usize, dt_seconds: f32) -> bool {
        if edge_id >= self.exits_this_tick.len() {
            return true;
        }

        let max_exits = self.max_exits_per_tick.get(edge_id).copied().unwrap_or(1.0) * dt_seconds;
        let current_exits = self.exits_this_tick[edge_id] as f32;

        current_exits < max_exits
    }

    /// Check if a highway-to-highway transition should skip flow limits
    /// These are arbitrary edge boundaries, not real intersections
    fn is_highway_continuation(from_type: u8, to_type: u8) -> bool {
        // Both edges are highways (type 0) - this is just a continuous road
        from_type == 0 && to_type == 0
    }

    /// Record that a vehicle exited this edge
    fn record_exit(&mut self, edge_id: usize) {
        if let Some(count) = self.exits_this_tick.get_mut(edge_id) {
            *count = count.saturating_add(1);
        }
    }

    /// Speed-density function - more aggressive than standard BPR
    /// Standard BPR (α=0.15, β=4) is too gentle for visualization
    /// This version creates noticeable slowdowns at lower densities
    fn congested_speed(free_flow: f32, occupancy: u16, capacity: u16) -> f32 {
        if capacity == 0 {
            return free_flow;
        }
        let ratio = (occupancy as f32) / (capacity as f32).max(1.0);

        // More aggressive formula:
        // - At 25% capacity: ~85% speed
        // - At 50% capacity: ~60% speed
        // - At 75% capacity: ~35% speed
        // - At 100% capacity: ~20% speed
        // - Above capacity: crawling
        let alpha = 2.0;  // Much higher than standard 0.15
        let beta = 2.0;   // Lower exponent = earlier slowdown

        let slowdown = 1.0 + alpha * ratio.powf(beta);
        (free_flow / slowdown).max(1.0)  // Minimum 1 m/s (crawling)
    }

    /// Update all edge speeds based on current occupancy
    fn update_all_speeds(&mut self, edges: &[Edge], current_time: f32) {
        self.last_update_time = current_time;
        for (i, edge) in edges.iter().enumerate() {
            self.cached_speed[i] = Self::congested_speed(
                edge.speed,
                self.occupancy[i],
                edge.capacity,
            );
        }
    }

    /// Get the current speed for an edge (uses cached value)
    fn get_speed(&self, edge_id: usize) -> f32 {
        self.cached_speed.get(edge_id).copied().unwrap_or(10.0)
    }

    /// Increment occupancy when agent enters edge
    fn enter_edge(&mut self, edge_id: usize) {
        if let Some(count) = self.occupancy.get_mut(edge_id) {
            *count = count.saturating_add(1);
        }
    }

    /// Decrement occupancy when agent exits edge
    fn exit_edge(&mut self, edge_id: usize) {
        if let Some(count) = self.occupancy.get_mut(edge_id) {
            *count = count.saturating_sub(1);
        }
    }
}

struct Network {
    nodes: Vec<Node>,
    edges: Vec<Edge>,
}

impl Network {
    fn new() -> Self {
        Network { nodes: Vec::new(), edges: Vec::new() }
    }

    /// Compute edge spatial capacity based on length and lanes
    /// This is the number of vehicles that can physically fit on the edge
    /// at "comfortable" flowing density (not jam density)
    fn compute_spatial_capacity(length: f32, lanes: u8, road_type: u8, is_bottleneck: bool) -> u16 {
        // Vehicle spacing at comfortable flow (meters per vehicle)
        // Using tighter spacing to make congestion more visible with our agent counts
        // Real-world spacing would be ~2 sec following distance, but we use less
        // to account for the simulation having fewer agents than real traffic
        let spacing = match road_type {
            0 => 25.0,  // Highway: tighter packing for visibility
            1 => 18.0,  // Arterial
            2 => 12.0,  // Collector
            _ => 8.0,   // Local: very tight - 2-3 cars can congest a short segment
        };

        // Capacity = (length / spacing) * lanes
        // Minimum capacity of 1 vehicle per lane
        let capacity_per_lane = (length / spacing).max(1.0);
        let base_capacity = capacity_per_lane * lanes.max(1) as f32;

        // Bottlenecks have reduced effective capacity due to queue formation
        // and merge friction. This creates natural congestion points.
        let bottleneck_factor = if is_bottleneck { 0.7 } else { 1.0 };

        let total = (base_capacity * bottleneck_factor) as u16;
        total.max(1)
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
            let lanes = buf16[13].max(1);  // Read lanes from byte 13
            let flags = buf16[14];          // Read flags from byte 14
            let road_type = buf16[15];      // Read road_type from byte 15
            let is_bottleneck = (flags & 0x02) != 0;  // Bit 1 = bottleneck flag
            let speed = speed_kmh.max(10.0) * 1000.0 / 3600.0; // km/h to m/s
            let capacity = Self::compute_spatial_capacity(length, lanes, road_type, is_bottleneck);
            self.edges.push(Edge { from, to, length, speed, capacity, lanes, road_type, is_bottleneck });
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

    /// Interpolate position along an edge with lane offset
    /// Returns (lon, lat, heading) with the position offset perpendicular to the road
    /// based on which lane the vehicle is in
    fn interpolate_with_lane(&self, edge_id: u32, progress: f32, lane: u8) -> Option<(f32, f32, f32)> {
        let edge = self.edges.get(edge_id as usize)?;
        let from = self.nodes.get(edge.from as usize)?;
        let to = self.nodes.get(edge.to as usize)?;

        let lon = from.lon + (to.lon - from.lon) * progress;
        let lat = from.lat + (to.lat - from.lat) * progress;
        let heading = (to.lat - from.lat).atan2(to.lon - from.lon);

        // Calculate perpendicular offset based on lane
        // Lane width in degrees (roughly 3.5 meters at Portland's latitude ~45°)
        // At 45° latitude, 1 degree longitude ≈ 78km, so 3.5m ≈ 0.000045°
        // For latitude, 1 degree ≈ 111km, so 3.5m ≈ 0.000032°
        let lane_width = 0.000035;

        let lanes = edge.lanes.max(1) as f32;
        // Center the lanes: if 3 lanes, offsets are -1, 0, +1 times lane_width
        // lane 0 is rightmost (in direction of travel), lane n-1 is leftmost
        let lane_offset = (lane as f32) - (lanes - 1.0) / 2.0;

        // Perpendicular direction (90° clockwise from heading for right-hand traffic)
        let perp_heading = heading - std::f32::consts::FRAC_PI_2;

        // Apply offset perpendicular to road direction
        let offset_lon = lane_offset * lane_width * perp_heading.cos();
        let offset_lat = lane_offset * lane_width * perp_heading.sin();

        Some((lon + offset_lon, lat + offset_lat, heading))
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
    zone_congestion: Vec<f32>,          // average congestion per zone
    edges_per_zone: Vec<Vec<u32>>,      // edges in each zone (for aggregation)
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
            zone_congestion: Vec::new(),
            edges_per_zone: Vec::new(),
            num_zones: 0,
        }
    }

    /// Build edge-to-zone mapping for zone congestion aggregation
    fn build_zone_edge_mapping(&mut self, edges: &[Edge]) {
        self.edges_per_zone = vec![Vec::new(); self.num_zones];
        self.zone_congestion = vec![0.0; self.num_zones];

        // Map each edge to a zone based on its 'from' node
        for (edge_id, edge) in edges.iter().enumerate() {
            let from_node = edge.from as usize;
            if from_node < self.node_to_zone.len() {
                let zone = self.node_to_zone[from_node] as usize;
                if zone < self.num_zones {
                    self.edges_per_zone[zone].push(edge_id as u32);
                }
            }
        }
    }

    /// Update zone congestion based on current edge occupancy
    fn update_zone_congestion(&mut self, occupancy: &[u16], edges: &[Edge]) {
        for zone_id in 0..self.num_zones {
            let zone_edges = &self.edges_per_zone[zone_id];
            if zone_edges.is_empty() {
                self.zone_congestion[zone_id] = 0.0;
                continue;
            }

            let mut total_ratio = 0.0;
            for &edge_id in zone_edges {
                if let (Some(occ), Some(edge)) = (
                    occupancy.get(edge_id as usize),
                    edges.get(edge_id as usize)
                ) {
                    let ratio = (*occ as f32) / (edge.capacity as f32).max(1.0);
                    total_ratio += ratio;
                }
            }

            self.zone_congestion[zone_id] = total_ratio / zone_edges.len() as f32;
        }
    }

    /// Get congestion level for a zone
    fn get_zone_congestion(&self, zone_id: u16) -> f32 {
        self.zone_congestion.get(zone_id as usize).copied().unwrap_or(0.0)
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
        self.get_first_mile_internal(start_node, edges, false)
    }

    /// Build first-mile path, optionally stopping when hitting non-highway edges
    fn get_first_mile_internal(&self, start_node: u32, edges: &[Edge], highway_only: bool) -> Vec<u32> {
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

            // For highway-only mode, stop if this edge is not a highway
            if highway_only {
                if let Some(edge) = edges.get(edge_id as usize) {
                    if edge.road_type != 0 {
                        break; // Not a highway, stop here
                    }
                }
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
        self.get_last_mile_internal(end_node, edges, false)
    }

    /// Build last-mile path, optionally only using highway edges
    fn get_last_mile_internal(&self, end_node: u32, edges: &[Edge], highway_only: bool) -> Vec<u32> {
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

            // For highway-only mode, stop if this edge is not a highway
            if highway_only {
                if let Some(edge) = edges.get(edge_id as usize) {
                    if edge.road_type != 0 {
                        break; // Not a highway, stop here
                    }
                }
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
        self.build_full_route_internal(home_node, work_node, home_zone, work_zone, edges, false)
    }

    /// Build complete route for through-traffic
    /// Uses full first-mile to reach zone centroid, then zone route (mostly highway)
    /// Skips last-mile since through-traffic exits at highway boundary
    fn build_through_traffic_route(&self, home_node: u32, _work_node: u32, home_zone: u16, work_zone: u16, edges: &[Edge]) -> Vec<u32> {
        let mut full_route = Vec::new();

        // First mile: home_node -> home_zone centroid (full path, not highway-only)
        // This connects the entry point to where the zone route starts
        let first_mile = self.get_first_mile_internal(home_node, edges, false);
        full_route.extend_from_slice(&first_mile);

        // Zone-to-zone route (98% highway)
        let zone_route = self.get_zone_route(home_zone, work_zone);
        full_route.extend_from_slice(zone_route);

        // Skip last-mile for through-traffic - they'll end at dest zone centroid
        // which should be on a highway

        full_route
    }

    /// Build complete route with optional highway-only mode for first/last mile
    fn build_full_route_internal(&self, home_node: u32, work_node: u32, home_zone: u16, work_zone: u16, edges: &[Edge], highway_only: bool) -> Vec<u32> {
        let mut full_route = Vec::new();

        // First mile: home_node -> home_zone centroid
        let first_mile = self.get_first_mile_internal(home_node, edges, highway_only);
        full_route.extend_from_slice(&first_mile);

        // Zone-to-zone route
        let zone_route = self.get_zone_route(home_zone, work_zone);
        full_route.extend_from_slice(zone_route);

        // Last mile: work_zone centroid -> work_node
        let last_mile = self.get_last_mile_internal(work_node, edges, highway_only);
        full_route.extend_from_slice(&last_mile);

        full_route
    }
}

// ============ Corridor Routes (Highway-to-Highway) ============

/// Entry point on the highway network boundary
struct CorridorEntry {
    node_id: u32,
    corridor_code: u8,  // Destination code (which highway)
    direction: u8,      // 0=north, 1=south, 2=east, 3=west
}

/// Pre-computed direct routes between highway entry/exit points
struct Corridors {
    entries: Vec<CorridorEntry>,
    node_to_entry_idx: std::collections::HashMap<u32, usize>,
    route_index: Vec<(u32, u16)>,  // (offset, length) for each entry pair
    route_data: Vec<u32>,          // flat array of edge IDs
    num_entries: usize,
}

impl Corridors {
    fn new() -> Self {
        Corridors {
            entries: Vec::new(),
            node_to_entry_idx: std::collections::HashMap::new(),
            route_index: Vec::new(),
            route_data: Vec::new(),
            num_entries: 0,
        }
    }

    fn load(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);
        let mut buf4 = [0u8; 4];

        // Header: magic
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        if &buf4 != b"CORR" {
            return Err("Invalid corridors magic".to_string());
        }

        // Version
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let _version = u32::from_le_bytes(buf4);

        // num_entries
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_entries = u32::from_le_bytes(buf4) as usize;

        // num_routes
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_routes = u32::from_le_bytes(buf4) as usize;

        // num_corridor_codes
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_corridor_codes = u32::from_le_bytes(buf4) as usize;

        // Skip corridor codes (we don't need them for routing)
        for _ in 0..num_corridor_codes {
            cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        }

        self.num_entries = num_entries;

        // Read entries: [node_id (u32), corridor_code (u8), direction (u8), pad (u16)]
        self.entries.clear();
        self.entries.reserve(num_entries);
        self.node_to_entry_idx.clear();

        for i in 0..num_entries {
            let mut buf8 = [0u8; 8];
            cursor.read_exact(&mut buf8).map_err(|e| e.to_string())?;
            let node_id = u32::from_le_bytes([buf8[0], buf8[1], buf8[2], buf8[3]]);
            let corridor_code = buf8[4];
            let direction = buf8[5];

            self.entries.push(CorridorEntry {
                node_id,
                corridor_code,
                direction,
            });
            self.node_to_entry_idx.insert(node_id, i);
        }

        // Read route index: [offset (u32), length (u16), pad (u16)]
        self.route_index.clear();
        self.route_index.reserve(num_routes);

        for _ in 0..num_routes {
            let mut buf8 = [0u8; 8];
            cursor.read_exact(&mut buf8).map_err(|e| e.to_string())?;
            let offset = u32::from_le_bytes([buf8[0], buf8[1], buf8[2], buf8[3]]);
            let length = u16::from_le_bytes([buf8[4], buf8[5]]);
            self.route_index.push((offset, length));
        }

        // Read route data (remaining bytes)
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

    /// Get corridor route between two entry points by node ID
    fn get_route(&self, from_node: u32, to_node: u32) -> &[u32] {
        let from_idx = match self.node_to_entry_idx.get(&from_node) {
            Some(&idx) => idx,
            None => return &[],
        };
        let to_idx = match self.node_to_entry_idx.get(&to_node) {
            Some(&idx) => idx,
            None => return &[],
        };

        let route_idx = from_idx * self.num_entries + to_idx;
        if route_idx >= self.route_index.len() {
            return &[];
        }

        let (offset, length) = self.route_index[route_idx];
        let start = offset as usize;
        let end = start + length as usize;

        if end > self.route_data.len() {
            return &[];
        }

        &self.route_data[start..end]
    }

    /// Check if a node is a corridor entry point
    fn is_entry_point(&self, node_id: u32) -> bool {
        self.node_to_entry_idx.contains_key(&node_id)
    }

    /// Find the nearest entry point to a given node (by node ID proximity)
    /// Returns None if no entry points exist
    fn find_nearest_entry(&self, node_id: u32) -> Option<u32> {
        // Direct match
        if self.node_to_entry_idx.contains_key(&node_id) {
            return Some(node_id);
        }

        // No sophisticated search needed - through-traffic agents
        // should already have entry points as their home/work nodes
        None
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
    current_zone: u16,    // current zone (for rerouting decisions)
    last_reroute_zone: u16, // last zone where we considered rerouting
    lane: u8,             // which lane the vehicle is in (0 to lanes-1)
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

/// Congestion statistics
#[derive(Serialize, Deserialize)]
pub struct CongestionStats {
    pub avg_congestion: f32,      // Average volume/capacity ratio
    pub congested_edges: u32,     // Edges > 80% capacity
    pub gridlocked_edges: u32,    // Edges > 100% capacity
    pub max_congestion: f32,      // Highest v/c ratio
    pub max_occupancy: u16,       // Most vehicles on any single edge
    pub active_edges: u32,        // Edges with at least one vehicle
    pub queued_vehicles: u32,     // Vehicles waiting at edge exits
}

/// Parking statistics
#[derive(Serialize, Deserialize)]
pub struct ParkingStats {
    pub total_capacity: u32,      // Total parking spots
    pub parked_count: u32,        // Currently parked vehicles
    pub cruising_count: u32,      // Agents searching for parking
    pub avg_cruise_time: f32,     // Average time spent cruising (minutes)
}

#[wasm_bindgen]
pub struct Simulation {
    network: Network,
    routes: Routes,
    corridors: Corridors,  // Highway-to-highway routes for through-traffic
    agents: AgentData,
    travelers: TravelState,
    congestion: CongestionState,
    parking: ParkingState,

    current_time: f32,
    speed_multiplier: f32,
    paused: bool,
    trips_completed: u32,

    // Node adjacency for downstream pressure
    in_edges: Vec<Vec<u32>>,   // in_edges[node] = edges pointing TO this node
    out_edges: Vec<Vec<u32>>,  // out_edges[node] = edges starting FROM this node
}

#[wasm_bindgen]
impl Simulation {
    #[wasm_bindgen(constructor)]
    pub fn new() -> Simulation {
        #[cfg(feature = "console_error_panic_hook")]
        set_panic_hook();

        console_log!("Fast simulation with congestion modeling created");

        Simulation {
            network: Network::new(),
            routes: Routes::new(),
            corridors: Corridors::new(),
            agents: AgentData::new(),
            travelers: TravelState { travelers: Vec::new() },
            congestion: CongestionState::new(0),
            parking: ParkingState::new(),
            current_time: 270.0,  // Start at 4:30 AM
            speed_multiplier: 1.0,
            paused: false,
            trips_completed: 0,
            in_edges: Vec::new(),
            out_edges: Vec::new(),
        }
    }

    #[wasm_bindgen]
    pub fn load_network(&mut self, data: &[u8]) -> bool {
        match self.network.load(data) {
            Ok(_) => {
                console_log!("Loaded {} nodes, {} edges", self.network.nodes.len(), self.network.edges.len());

                // Initialize congestion state
                self.congestion = CongestionState::new(self.network.edges.len());
                self.congestion.initialize_speeds(&self.network.edges);

                // Build node adjacency lists for downstream pressure
                self.build_adjacency();

                console_log!("Congestion state initialized for {} edges", self.network.edges.len());
                true
            }
            Err(e) => {
                console_log!("Network load error: {}", e);
                false
            }
        }
    }

    /// Build adjacency lists for nodes (for downstream pressure calculation)
    fn build_adjacency(&mut self) {
        let num_nodes = self.network.nodes.len();
        self.in_edges = vec![Vec::new(); num_nodes];
        self.out_edges = vec![Vec::new(); num_nodes];

        for (edge_id, edge) in self.network.edges.iter().enumerate() {
            let from = edge.from as usize;
            let to = edge.to as usize;
            if from < num_nodes {
                self.out_edges[from].push(edge_id as u32);
            }
            if to < num_nodes {
                self.in_edges[to].push(edge_id as u32);
            }
        }
    }

    #[wasm_bindgen]
    pub fn load_routes(&mut self, data: &[u8]) -> bool {
        match self.routes.load(data) {
            Ok(_) => {
                console_log!("Loaded {} zones, {} route edges", self.routes.zones.len(), self.routes.route_data.len());

                // Build zone-edge mapping if network is already loaded
                if !self.network.edges.is_empty() {
                    self.routes.build_zone_edge_mapping(&self.network.edges);
                    console_log!("Built zone-edge mapping for {} zones", self.routes.num_zones);
                }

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
    pub fn load_parking(&mut self, data: &[u8]) -> bool {
        match self.parking.load(data) {
            Ok(_) => {
                let total: u32 = self.parking.street_capacity.iter()
                    .zip(self.parking.offstreet_capacity.iter())
                    .map(|(s, o)| (*s as u32) + (*o as u32))
                    .sum();
                console_log!("Loaded parking data: {} total spots across {} zones",
                    total, self.parking.street_capacity.len());
                true
            }
            Err(e) => {
                console_log!("Parking load error: {}", e);
                false
            }
        }
    }

    #[wasm_bindgen]
    pub fn load_corridors(&mut self, data: &[u8]) -> bool {
        match self.corridors.load(data) {
            Ok(_) => {
                console_log!("Loaded {} corridor entry points, {} route edges",
                    self.corridors.entries.len(), self.corridors.route_data.len());
                true
            }
            Err(e) => {
                console_log!("Corridors load error: {}", e);
                false
            }
        }
    }

    /// Get corridor entry points for visualization
    /// Returns [lon, lat, corridor_code, direction, ...] for each entry point
    #[wasm_bindgen]
    pub fn get_corridor_entries(&self) -> Vec<f32> {
        let mut result = Vec::new();

        for entry in &self.corridors.entries {
            if let Some(node) = self.network.nodes.get(entry.node_id as usize) {
                result.push(node.lon);
                result.push(node.lat);
                result.push(entry.corridor_code as f32);
                result.push(entry.direction as f32);
            }
        }

        result
    }

    /// Get all edges used in corridor routes for visualization
    /// Returns [from_lon, from_lat, to_lon, to_lat, ...] for each unique corridor edge
    #[wasm_bindgen]
    pub fn get_corridor_edges(&self) -> Vec<f32> {
        // Collect unique edge IDs from all corridor routes
        let mut edge_set = std::collections::HashSet::new();
        for &edge_id in &self.corridors.route_data {
            edge_set.insert(edge_id);
        }

        let mut result = Vec::new();
        for edge_id in edge_set {
            if let Some(edge) = self.network.edges.get(edge_id as usize) {
                if let (Some(from_node), Some(to_node)) = (
                    self.network.nodes.get(edge.from as usize),
                    self.network.nodes.get(edge.to as usize)
                ) {
                    result.push(from_node.lon);
                    result.push(from_node.lat);
                    result.push(to_node.lon);
                    result.push(to_node.lat);
                }
            }
        }

        result
    }

    /// Get number of corridor entry points
    #[wasm_bindgen]
    pub fn num_corridor_entries(&self) -> usize {
        self.corridors.entries.len()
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

        // Periodic bulk update of congested speeds (every sim-minute)
        // This is O(edges) but only runs once per sim-minute
        if self.current_time - self.congestion.last_update_time >= 1.0 || self.congestion.last_update_time < 0.0 {
            self.update_congested_speeds();
        }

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

        // Update travelers with flow constraints
        let dt_seconds = sim_minutes * 60.0;
        let mut completed = Vec::new();
        let mut edge_transitions: Vec<(usize, u32, u32)> = Vec::new(); // (traveler_idx, old_edge, new_edge)

        // Reset exit counts for this tick
        self.congestion.reset_exits();

        for (ti, traveler) in self.travelers.travelers.iter_mut().enumerate() {
            if let Some(edge) = self.network.edges.get(traveler.edge_id as usize) {
                // Use congested speed instead of free-flow speed
                let speed = self.congestion.get_speed(traveler.edge_id as usize);
                traveler.progress += dt_seconds * speed / edge.length;

                // Want to exit edge?
                if traveler.progress >= 1.0 {
                    let old_edge_id = traveler.edge_id;

                    // Check if next edge exists and get its type
                    let next_edge_type = if traveler.route_idx + 1 < traveler.route.len() {
                        let next_id = traveler.route[traveler.route_idx + 1];
                        self.network.edges.get(next_id as usize).map(|e| e.road_type)
                    } else {
                        None
                    };

                    // Check flow constraint - can we exit?
                    // Skip flow check for highway-to-highway transitions (not real intersections)
                    let can_exit = if let Some(next_type) = next_edge_type {
                        if CongestionState::is_highway_continuation(edge.road_type, next_type) {
                            // Highway continuation - always allow (no intersection)
                            true
                        } else {
                            self.congestion.can_exit(old_edge_id as usize, dt_seconds)
                        }
                    } else {
                        // Trip ending - always allow
                        true
                    };

                    if can_exit {
                        // Exit allowed
                        self.congestion.record_exit(old_edge_id as usize);
                        traveler.route_idx += 1;

                        if traveler.route_idx >= traveler.route.len() {
                            // Trip complete
                            completed.push((ti, old_edge_id));
                        } else {
                            // Move to next edge
                            let new_edge_id = traveler.route[traveler.route_idx];
                            edge_transitions.push((ti, old_edge_id, new_edge_id));
                            traveler.edge_id = new_edge_id;
                            traveler.progress = 0.0;

                            // Reassign lane for new edge - clamp to available lanes
                            if let Some(new_edge) = self.network.edges.get(new_edge_id as usize) {
                                let new_lanes = new_edge.lanes.max(1);
                                if traveler.lane >= new_lanes {
                                    // Lane doesn't exist, pick one based on agent_id
                                    traveler.lane = (traveler.agent_id as u8) % new_lanes;
                                }
                            }
                        }
                    } else {
                        // Flow constrained - must wait in queue
                        // Cap progress at 1.0 (vehicle waiting at end of edge)
                        traveler.progress = 1.0;
                    }
                }
            }
        }

        // Update edge occupancy for transitions (O(1) per transition)
        for (ti, old_edge, new_edge) in &edge_transitions {
            self.congestion.exit_edge(*old_edge as usize);
            self.congestion.enter_edge(*new_edge as usize);

            // Check for rerouting opportunity at zone boundaries
            // Only check periodically to save CPU (every 5th transition per agent)
            if *ti % 5 == 0 {
                self.check_reroute(*ti);
            }
        }

        // Remove completed (reverse order)
        for &(ti, last_edge_id) in completed.iter().rev() {
            let traveler = &self.travelers.travelers[ti];
            let agent_idx = traveler.agent_id as usize;
            let to_work = traveler.to_work;

            // Get destination zone
            let dest_zone = if to_work {
                self.agents.work_zone[agent_idx] as usize
            } else {
                self.agents.home_zone[agent_idx] as usize
            };

            // Exit the last edge
            self.congestion.exit_edge(last_edge_id as usize);

            // Check if this is through-traffic (ending on a highway)
            // Through-traffic agents don't park - they just exit the map
            let is_through_traffic = self.network.edges
                .get(last_edge_id as usize)
                .map(|e| e.road_type == 0)  // Highway
                .unwrap_or(false);

            if is_through_traffic {
                // Through-traffic: just complete the trip, no parking needed
                self.agents.status[agent_idx] = if to_work {
                    Status::AtWork
                } else {
                    Status::AtHome
                };
                self.travelers.travelers.swap_remove(ti);
                self.trips_completed += 1;
                continue;
            }

            // Try to find parking (for non-through-traffic)
            if self.parking.try_park(dest_zone) {
                // Successfully parked
                self.agents.status[agent_idx] = if to_work {
                    Status::AtWork
                } else {
                    Status::AtHome
                };

                // Add to parked vehicles for rendering - distribute along nearby edges
                self.add_parked_vehicle(traveler.agent_id, last_edge_id, dest_zone as u16);

                self.travelers.travelers.swap_remove(ti);
                self.trips_completed += 1;
            } else {
                // No parking available - start cruising
                let target_zone = dest_zone as u16;
                let cruise_route = self.generate_cruise_route(last_edge_id, target_zone);

                if cruise_route.is_empty() {
                    // Fallback: just park anyway (edge case)
                    self.agents.status[agent_idx] = if to_work {
                        Status::AtWork
                    } else {
                        Status::AtHome
                    };
                    self.travelers.travelers.swap_remove(ti);
                    self.trips_completed += 1;
                } else {
                    // Start cruising
                    // Assign a lane for cruising based on first edge
                    let cruise_lane = if let Some(first_edge_id) = cruise_route.first() {
                        if let Some(edge) = self.network.edges.get(*first_edge_id as usize) {
                            (traveler.agent_id as u8) % edge.lanes.max(1)
                        } else {
                            0
                        }
                    } else {
                        0
                    };

                    let cruiser = Cruiser {
                        agent_idx: traveler.agent_id,
                        target_zone,
                        cruise_start_time: self.current_time,
                        cruise_route,
                        route_idx: 0,
                        edge_progress: 0.0,
                        lane: cruise_lane,
                    };
                    self.parking.cruisers.push(cruiser);
                    self.travelers.travelers.swap_remove(ti);
                }
            }
        }

        // Update cruisers
        self.update_cruisers(dt_seconds);
    }

    /// Update congested speeds for all edges (includes downstream pressure and parking impact)
    fn update_congested_speeds(&mut self) {
        self.congestion.last_update_time = self.current_time;

        for (i, edge) in self.network.edges.iter().enumerate() {
            // Get the zone for this edge
            let from_node = edge.from as usize;
            let zone = self.routes.node_to_zone.get(from_node).copied().unwrap_or(0) as usize;

            // Calculate parking impact on road capacity
            // Street parking reduces effective capacity when parking is full
            let parking_factor = self.calculate_parking_factor(zone, edge.road_type);

            // Calculate effective capacity (reduced by street parking)
            let effective_capacity = ((edge.capacity as f32) * parking_factor) as u16;

            // Base congested speed from BPR function with parking-adjusted capacity
            let base_speed = CongestionState::congested_speed(
                edge.speed,
                self.congestion.occupancy[i],
                effective_capacity.max(1),
            );

            // Apply downstream pressure factor
            let downstream_factor = self.downstream_pressure_factor(i);

            self.congestion.cached_speed[i] = base_speed * downstream_factor;
        }

        // Update zone congestion for rerouting decisions
        self.routes.update_zone_congestion(&self.congestion.occupancy, &self.network.edges);
    }

    /// Calculate parking impact factor on road capacity
    /// Returns 0.8-1.0 where 0.8 means 20% capacity reduction from full street parking
    fn calculate_parking_factor(&self, zone: usize, road_type: u8) -> f32 {
        // Only apply parking impact to non-highway roads
        if road_type == 0 {
            return 1.0; // Highways have no street parking
        }

        let street_occupancy = self.parking.street_occupancy_ratio(zone);

        // Maximum capacity reduction based on road type:
        // - Arterials (type 1): up to 15% reduction
        // - Collectors (type 2): up to 20% reduction
        // - Local (type 3): up to 25% reduction
        let max_reduction = match road_type {
            1 => 0.15,
            2 => 0.20,
            _ => 0.25,
        };

        // Reduction is proportional to street parking occupancy
        let reduction = max_reduction * street_occupancy;
        1.0 - reduction
    }

    /// Calculate downstream pressure factor for an edge
    /// Reduces speed when downstream edges are congested (spillback)
    fn downstream_pressure_factor(&self, edge_id: usize) -> f32 {
        let edge = match self.network.edges.get(edge_id) {
            Some(e) => e,
            None => return 1.0,
        };

        let to_node = edge.to as usize;
        if to_node >= self.out_edges.len() {
            return 1.0;
        }

        let outgoing = &self.out_edges[to_node];
        if outgoing.is_empty() {
            return 1.0; // Terminal node, no pressure
        }

        // Calculate average congestion of downstream edges
        let mut total_ratio = 0.0;
        let mut count = 0;

        for &out_edge_id in outgoing {
            if let Some(out_edge) = self.network.edges.get(out_edge_id as usize) {
                let occupancy = self.congestion.occupancy.get(out_edge_id as usize).copied().unwrap_or(0);
                let ratio = (occupancy as f32) / (out_edge.capacity as f32).max(1.0);
                total_ratio += ratio;
                count += 1;
            }
        }

        if count == 0 {
            return 1.0;
        }

        let avg_downstream_ratio = total_ratio / count as f32;

        // Reduce speed if downstream is congested
        // When downstream is at 100% capacity, reduce to 50% speed
        1.0 / (1.0 + avg_downstream_ratio)
    }

    /// Check if agent should reroute based on current congestion
    /// Returns true if rerouting was performed
    fn check_reroute(&mut self, traveler_idx: usize) -> bool {
        let traveler = &self.travelers.travelers[traveler_idx];

        // Get current edge's destination node zone
        let edge_id = traveler.edge_id as usize;
        let edge = match self.network.edges.get(edge_id) {
            Some(e) => e,
            None => return false,
        };

        let to_node = edge.to as usize;
        if to_node >= self.routes.node_to_zone.len() {
            return false;
        }

        let new_zone = self.routes.node_to_zone[to_node];

        // Only consider rerouting if we entered a new zone
        if new_zone == traveler.last_reroute_zone {
            return false;
        }

        // Check if current zone's congestion is high (>50%)
        let zone_congestion = self.routes.get_zone_congestion(new_zone);
        if zone_congestion < 0.5 {
            // Low congestion, no need to reroute
            // Just update zone tracking
            self.travelers.travelers[traveler_idx].current_zone = new_zone;
            self.travelers.travelers[traveler_idx].last_reroute_zone = new_zone;
            return false;
        }

        // High congestion - consider rerouting
        // For now, we'll use a simple probability-based reroute
        // In production, you'd compare alternative routes

        // 30% chance to reroute when zone congestion > 50%
        let should_reroute = (traveler.agent_id % 10) < 3;

        if !should_reroute {
            self.travelers.travelers[traveler_idx].current_zone = new_zone;
            self.travelers.travelers[traveler_idx].last_reroute_zone = new_zone;
            return false;
        }

        // Perform reroute: rebuild route from current position to destination
        let agent_idx = traveler.agent_id as usize;
        let (to_zone, to_node) = if traveler.to_work {
            (self.agents.work_zone[agent_idx], self.agents.work_node[agent_idx])
        } else {
            (self.agents.home_zone[agent_idx], self.agents.home_node[agent_idx])
        };

        // Get current node (destination of current edge)
        let current_node = edge.to;

        // Build new route from current position
        let new_route = self.routes.build_full_route(
            current_node, to_node, new_zone, to_zone, &self.network.edges
        );

        if new_route.is_empty() || new_route.len() >= traveler.route.len() - traveler.route_idx {
            // New route is not better, keep current
            self.travelers.travelers[traveler_idx].current_zone = new_zone;
            self.travelers.travelers[traveler_idx].last_reroute_zone = new_zone;
            return false;
        }

        // Apply the new route
        self.travelers.travelers[traveler_idx].route = new_route;
        self.travelers.travelers[traveler_idx].route_idx = 0;
        self.travelers.travelers[traveler_idx].current_zone = new_zone;
        self.travelers.travelers[traveler_idx].last_reroute_zone = new_zone;

        true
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

        // Release parking spot when departing
        self.parking.release_spot(from_zone as usize);

        // Remove from parked vehicles list
        self.parking.parked_vehicles.retain(|pv| pv.agent_idx != agent_id);

        // Check if this is through-traffic (bit 7 of trip_type is set)
        let is_through_traffic = (self.agents.trip_type[idx] & 0x80) != 0;

        // Build route: through-traffic uses pre-computed corridor routes (highway-to-highway)
        let route = if is_through_traffic {
            // Through-traffic: use direct corridor routes (highway entry to highway exit)
            // These are pre-computed routes that stay entirely on highways
            let corridor_route = self.corridors.get_route(from_node, to_node);
            if !corridor_route.is_empty() {
                corridor_route.to_vec()
            } else {
                // Fallback to zone-based routing if no corridor route
                self.routes.build_through_traffic_route(from_node, to_node, from_zone, to_zone, &self.network.edges)
            }
        } else {
            // Regular traffic: first_mile + zone_route + last_mile
            self.routes.build_full_route(from_node, to_node, from_zone, to_zone, &self.network.edges)
        };

        if route.is_empty() {
            return; // No route
        }

        // Register occupancy on first edge
        let first_edge = route[0];
        self.congestion.enter_edge(first_edge as usize);

        self.agents.status[idx] = if to_work { Status::ToWork } else { Status::ToHome };

        // Assign initial lane based on agent_id for variety
        // Use modulo of lanes available on first edge
        let initial_lane = if let Some(edge) = self.network.edges.get(first_edge as usize) {
            (agent_id as u8) % edge.lanes.max(1)
        } else {
            0
        };

        self.travelers.travelers.push(Traveler {
            agent_id,
            route: route.clone(),
            route_idx: 0,
            edge_id: first_edge,
            progress: 0.0,
            to_work,
            current_zone: from_zone,
            last_reroute_zone: from_zone,
            lane: initial_lane,
        });
    }

    /// Add a parked vehicle distributed along roads in the zone
    fn add_parked_vehicle(&mut self, agent_idx: u32, near_edge: u32, zone: u16) {
        // Use agent_idx as seed for pseudo-random distribution
        let hash1 = simple_hash(agent_idx);
        let hash2 = simple_hash(agent_idx.wrapping_mul(7));
        let hash3 = simple_hash(agent_idx.wrapping_mul(13));

        // Find edges in or near this zone to park on
        // IMPORTANT: Exclude highways (road_type 0) - no parking on highways!
        let mut candidate_edges: Vec<u32> = Vec::new();

        // Start with nearby edges from the arrival point
        if let Some(edge) = self.network.edges.get(near_edge as usize) {
            let node = edge.to as usize;
            if node < self.out_edges.len() {
                for &e in &self.out_edges[node] {
                    // Only add non-highway edges
                    if let Some(candidate) = self.network.edges.get(e as usize) {
                        if candidate.road_type != 0 {
                            candidate_edges.push(e);
                        }
                    }
                }
            }
            // Also add edges from the 'from' node
            let from_node = edge.from as usize;
            if from_node < self.out_edges.len() {
                for &e in &self.out_edges[from_node] {
                    // Only add non-highway edges
                    if let Some(candidate) = self.network.edges.get(e as usize) {
                        if candidate.road_type != 0 {
                            candidate_edges.push(e);
                        }
                    }
                }
            }
        }

        // Add the arrival edge itself (only if not a highway)
        if let Some(edge) = self.network.edges.get(near_edge as usize) {
            if edge.road_type != 0 {
                candidate_edges.push(near_edge);
            }
        }

        // Pick an edge based on hash
        let edge_id = if candidate_edges.is_empty() {
            // Fallback: if all nearby edges are highways, just don't show parked car
            // This shouldn't happen normally, but handles edge cases
            near_edge
        } else {
            let idx = (hash1 * candidate_edges.len() as f32) as usize;
            candidate_edges[idx.min(candidate_edges.len() - 1)]
        };

        // Skip adding parked vehicle if we're still on a highway (edge case)
        if let Some(edge) = self.network.edges.get(edge_id as usize) {
            if edge.road_type == 0 {
                return; // Don't park on highways
            }
        }

        // Random position along the edge (avoid very start/end)
        let edge_offset = 0.1 + hash2 * 0.8;

        // Small perpendicular offset to show cars parked on the side
        let side_offset = if hash3 > 0.5 { 0.00003 } else { -0.00003 };

        if let Some((base_lon, base_lat, heading)) = self.network.interpolate(edge_id, edge_offset) {
            // Offset perpendicular to road direction
            let perp_heading = heading + std::f32::consts::FRAC_PI_2;
            let lon = base_lon + side_offset * perp_heading.cos();
            let lat = base_lat + side_offset * perp_heading.sin();

            self.parking.parked_vehicles.push(ParkedVehicle {
                agent_idx,
                lon,
                lat,
                edge_id,
                edge_offset,
                side_offset,
            });
        }
    }

    /// Generate a cruise loop route around the target zone
    fn generate_cruise_route(&self, start_edge: u32, target_zone: u16) -> Vec<u32> {
        let mut route = Vec::new();

        // Get the end node of the start edge
        let current_node = match self.network.edges.get(start_edge as usize) {
            Some(e) => e.to,
            None => return route,
        };

        // Simple approach: follow outgoing edges, preferring those in the same zone
        // Generate a short loop of ~5-10 edges
        let mut visited = std::collections::HashSet::new();
        let mut node = current_node as usize;
        visited.insert(node);

        for _ in 0..10 {
            if node >= self.out_edges.len() {
                break;
            }

            let outgoing = &self.out_edges[node];
            if outgoing.is_empty() {
                break;
            }

            // Find an edge in or near target zone
            let mut best_edge: Option<u32> = None;
            let mut best_score = f32::MAX;

            for &edge_id in outgoing {
                if let Some(edge) = self.network.edges.get(edge_id as usize) {
                    let to_node = edge.to as usize;
                    if visited.contains(&to_node) {
                        continue;
                    }

                    // Score: prefer edges in same zone, shorter edges
                    let edge_zone = self.routes.node_to_zone.get(to_node)
                        .copied()
                        .unwrap_or(0);
                    let zone_penalty = if edge_zone == target_zone { 0.0 } else { 1.0 };
                    let length_score = edge.length / 100.0;
                    let score = zone_penalty + length_score;

                    if best_edge.is_none() || score < best_score {
                        best_edge = Some(edge_id);
                        best_score = score;
                    }
                }
            }

            if let Some(edge_id) = best_edge {
                route.push(edge_id);
                if let Some(edge) = self.network.edges.get(edge_id as usize) {
                    node = edge.to as usize;
                    visited.insert(node);
                }
            } else {
                break;
            }
        }

        route
    }

    /// Update all cruising agents
    fn update_cruisers(&mut self, dt_seconds: f32) {
        // Take cruisers out to avoid borrow conflicts
        let cruisers = std::mem::take(&mut self.parking.cruisers);

        let mut parked_cruisers = Vec::new();
        let mut continue_cruising = Vec::new();

        for cruiser in cruisers {
            let target_zone = cruiser.target_zone as usize;

            // Check for parking every few edges (represented by checking periodically)
            let check_parking = cruiser.route_idx % 3 == 0 || cruiser.route_idx >= cruiser.cruise_route.len();
            let found_parking = if check_parking {
                self.parking.try_park(target_zone)
            } else {
                false
            };

            if found_parking {
                // Found a spot!
                parked_cruisers.push(cruiser);
                continue;
            }

            // Still cruising
            let mut c = cruiser;

            // Progress along current edge
            if c.route_idx < c.cruise_route.len() {
                let edge_id = c.cruise_route[c.route_idx];
                if let Some(edge) = self.network.edges.get(edge_id as usize) {
                    let speed = self.congestion.get_speed(edge_id as usize);
                    c.edge_progress += dt_seconds * speed / edge.length;

                    if c.edge_progress >= 1.0 {
                        // Move to next edge
                        self.congestion.exit_edge(edge_id as usize);
                        c.route_idx += 1;
                        c.edge_progress = 0.0;

                        if c.route_idx < c.cruise_route.len() {
                            let next_edge = c.cruise_route[c.route_idx];
                            self.congestion.enter_edge(next_edge as usize);

                            // Update lane for new edge
                            if let Some(new_edge) = self.network.edges.get(next_edge as usize) {
                                let new_lanes = new_edge.lanes.max(1);
                                if c.lane >= new_lanes {
                                    c.lane = (c.agent_idx as u8) % new_lanes;
                                }
                            }
                        }
                    }
                }
            }

            // If finished cruise route, generate a new one
            if c.route_idx >= c.cruise_route.len() {
                // Get last edge to continue from
                let last_edge = c.cruise_route.last().copied().unwrap_or(0);
                let new_route = self.generate_cruise_route(last_edge, c.target_zone);

                if new_route.is_empty() {
                    // Give up and park anyway after cruising too long
                    let cruise_time = self.current_time - c.cruise_start_time;
                    if cruise_time > 10.0 {
                        // Force park after 10 minutes of cruising
                        parked_cruisers.push(c);
                        continue;
                    }
                } else {
                    c.cruise_route = new_route;
                    c.route_idx = 0;
                    c.edge_progress = 0.0;

                    // Enter first edge of new route
                    let first_edge = c.cruise_route[0];
                    self.congestion.enter_edge(first_edge as usize);

                    // Assign lane for new route
                    if let Some(edge) = self.network.edges.get(first_edge as usize) {
                        c.lane = (c.agent_idx as u8) % edge.lanes.max(1);
                    }
                }
            }

            continue_cruising.push(c);
        }

        // Handle parked cruisers
        for cruiser in parked_cruisers {
            let agent_idx = cruiser.agent_idx as usize;
            let cruise_time = self.current_time - cruiser.cruise_start_time;

            // Update statistics
            self.parking.total_cruise_time += cruise_time;
            self.parking.cruises_completed += 1;

            // Set agent status
            let to_work = self.agents.status[agent_idx] == Status::ToWork;
            self.agents.status[agent_idx] = if to_work {
                Status::AtWork
            } else {
                Status::AtHome
            };

            // Add to parked vehicles
            if let Some(edge_id) = cruiser.cruise_route.last().copied() {
                self.add_parked_vehicle(cruiser.agent_idx, edge_id, cruiser.target_zone);
            }

            self.trips_completed += 1;
        }

        // Put back continuing cruisers
        self.parking.cruisers = continue_cruising;
    }

    #[wasm_bindgen]
    pub fn get_visible_agents(&self, min_lon: f32, max_lon: f32, min_lat: f32, max_lat: f32) -> Vec<f32> {
        // Returns 6 floats per agent: [lon, lat, heading, speed, frustration, trip_type]
        let mut result = Vec::with_capacity(self.travelers.travelers.len() * 6);

        for traveler in &self.travelers.travelers {
            // Use lane-aware interpolation to offset vehicles side-by-side
            if let Some((lon, lat, heading)) = self.network.interpolate_with_lane(
                traveler.edge_id, traveler.progress, traveler.lane
            ) {
                // Bounds check
                if lon >= min_lon && lon <= max_lon && lat >= min_lat && lat <= max_lat {
                    let edge = &self.network.edges[traveler.edge_id as usize];

                    // Use actual congested speed
                    let current_speed = self.congestion.get_speed(traveler.edge_id as usize);

                    // Calculate frustration based on delay ratio and queue status
                    let delay_ratio = edge.speed / current_speed.max(0.1);
                    let is_queued = traveler.progress >= 0.99; // Stuck at end of edge
                    let frustration = if is_queued {
                        // Extra frustration for being stuck in queue
                        (0.5 + (delay_ratio - 1.0) * 0.3).min(1.0)
                    } else if delay_ratio > 1.5 {
                        ((delay_ratio - 1.0) * 0.5).min(1.0)
                    } else {
                        0.0
                    };

                    let trip_type = self.agents.trip_type.get(traveler.agent_id as usize)
                        .copied()
                        .unwrap_or(0) as f32;
                    result.push(lon);
                    result.push(lat);
                    result.push(heading);
                    result.push(current_speed);
                    result.push(frustration);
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

        // Calculate actual congested speeds and frustration
        let (avg_speed, avg_frustration) = if traveling > 0 {
            let mut total_speed = 0.0;
            let mut total_frustration = 0.0;

            for t in &self.travelers.travelers {
                let edge_id = t.edge_id as usize;
                let current_speed = self.congestion.get_speed(edge_id);
                total_speed += current_speed;

                // Calculate frustration based on delay
                if let Some(edge) = self.network.edges.get(edge_id) {
                    let delay_ratio = edge.speed / current_speed.max(0.1);
                    if delay_ratio > 1.5 {
                        total_frustration += ((delay_ratio - 1.0) * 0.5).min(1.0);
                    }
                }
            }

            (total_speed / traveling as f32, total_frustration / traveling as f32)
        } else {
            (0.0, 0.0)
        };

        let stats = SimulationStats {
            current_time: self.current_time,
            active_agents: traveling,
            total_agents: self.agents.len() as u32,
            agents_at_home: at_home,
            agents_at_work: at_work,
            agents_traveling: traveling,
            avg_speed,
            avg_frustration,
            trips_completed: self.trips_completed,
        };

        serde_wasm_bindgen::to_value(&stats).unwrap_or(JsValue::NULL)
    }

    /// Get congestion statistics
    #[wasm_bindgen]
    pub fn get_congestion_stats(&self) -> JsValue {
        let mut total_ratio = 0.0;
        let mut congested = 0u32;
        let mut gridlocked = 0u32;
        let mut max_ratio = 0.0f32;
        let mut max_occupancy = 0u16;
        let mut active_edges = 0u32;

        for (i, edge) in self.network.edges.iter().enumerate() {
            let occupancy = self.congestion.occupancy[i];
            if occupancy > 0 {
                active_edges += 1;
                max_occupancy = max_occupancy.max(occupancy);
                let ratio = (occupancy as f32) / (edge.capacity as f32).max(1.0);
                total_ratio += ratio;
                max_ratio = max_ratio.max(ratio);

                if ratio > 0.8 {
                    congested += 1;
                }
                if ratio > 1.0 {
                    gridlocked += 1;
                }
            }
        }

        // Count vehicles stuck in queue (progress >= 0.99)
        let queued_vehicles = self.travelers.travelers.iter()
            .filter(|t| t.progress >= 0.99)
            .count() as u32;

        let avg_congestion = if active_edges > 0 {
            total_ratio / active_edges as f32
        } else {
            0.0
        };

        let stats = CongestionStats {
            avg_congestion,
            congested_edges: congested,
            gridlocked_edges: gridlocked,
            max_congestion: max_ratio,
            max_occupancy,
            active_edges,
            queued_vehicles,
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
        let mut frustration = 0.0;

        for traveler in &self.travelers.travelers {
            if traveler.agent_id == id {
                if let Some((lon, lat, _)) = self.network.interpolate(traveler.edge_id, traveler.progress) {
                    current_lon = lon;
                    current_lat = lat;
                }
                let edge_id = traveler.edge_id as usize;

                // Use actual congested speed
                speed = self.congestion.get_speed(edge_id);

                // Calculate frustration based on delay
                if let Some(edge) = self.network.edges.get(edge_id) {
                    let delay_ratio = edge.speed / speed.max(0.1);
                    if delay_ratio > 1.5 {
                        frustration = ((delay_ratio - 1.0) * 0.5).min(1.0);
                    }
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
            frustration,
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

    /// Get road segments with congestion data
    /// Format: [from_lon, from_lat, to_lon, to_lat, road_type, congestion_ratio, ...]
    #[wasm_bindgen]
    pub fn get_road_segments_with_congestion(&self) -> Vec<f32> {
        let mut result = Vec::with_capacity(self.network.edges.len() * 6);

        for (i, edge) in self.network.edges.iter().enumerate() {
            if let (Some(from), Some(to)) = (
                self.network.nodes.get(edge.from as usize),
                self.network.nodes.get(edge.to as usize)
            ) {
                let occupancy = self.congestion.occupancy.get(i).copied().unwrap_or(0);
                let congestion_ratio = (occupancy as f32) / (edge.capacity as f32).max(1.0);

                result.push(from.lon);
                result.push(from.lat);
                result.push(to.lon);
                result.push(to.lat);
                result.push(edge.road_type as f32);
                result.push(congestion_ratio);
            }
        }

        result
    }

    /// Get road segments with full data for visualization modes
    /// Format: [from_lon, from_lat, to_lon, to_lat, road_type, congestion_ratio, lanes, is_bottleneck, ...]
    #[wasm_bindgen]
    pub fn get_road_segments_full(&self) -> Vec<f32> {
        let mut result = Vec::with_capacity(self.network.edges.len() * 8);

        for (i, edge) in self.network.edges.iter().enumerate() {
            if let (Some(from), Some(to)) = (
                self.network.nodes.get(edge.from as usize),
                self.network.nodes.get(edge.to as usize)
            ) {
                let occupancy = self.congestion.occupancy.get(i).copied().unwrap_or(0);
                let congestion_ratio = (occupancy as f32) / (edge.capacity as f32).max(1.0);

                result.push(from.lon);
                result.push(from.lat);
                result.push(to.lon);
                result.push(to.lat);
                result.push(edge.road_type as f32);
                result.push(congestion_ratio);
                result.push(edge.lanes as f32);
                result.push(if edge.is_bottleneck { 1.0 } else { 0.0 });
            }
        }

        result
    }

    #[wasm_bindgen]
    pub fn num_road_segments(&self) -> u32 {
        self.network.edges.len() as u32
    }

    /// Get parking statistics
    #[wasm_bindgen]
    pub fn get_parking_stats(&self) -> JsValue {
        let stats = self.parking.get_stats();
        serde_wasm_bindgen::to_value(&stats).unwrap_or(JsValue::NULL)
    }

    /// Get parked vehicles for rendering
    /// Format: [lon, lat, lon, lat, ...]
    #[wasm_bindgen]
    pub fn get_parked_vehicles(&self, min_lon: f32, max_lon: f32, min_lat: f32, max_lat: f32) -> Vec<f32> {
        let mut result = Vec::with_capacity(self.parking.parked_vehicles.len() * 2);

        for pv in &self.parking.parked_vehicles {
            // Bounds check
            if pv.lon >= min_lon && pv.lon <= max_lon && pv.lat >= min_lat && pv.lat <= max_lat {
                result.push(pv.lon);
                result.push(pv.lat);
            }
        }

        result
    }

    /// Get cruising agents for rendering
    /// Format: [lon, lat, heading, speed, frustration, trip_type, ...]
    #[wasm_bindgen]
    pub fn get_cruising_agents(&self, min_lon: f32, max_lon: f32, min_lat: f32, max_lat: f32) -> Vec<f32> {
        let mut result = Vec::with_capacity(self.parking.cruisers.len() * 6);

        for cruiser in &self.parking.cruisers {
            if cruiser.route_idx >= cruiser.cruise_route.len() {
                continue;
            }

            let edge_id = cruiser.cruise_route[cruiser.route_idx];
            // Use lane-aware interpolation for side-by-side positioning
            if let Some((lon, lat, heading)) = self.network.interpolate_with_lane(
                edge_id, cruiser.edge_progress, cruiser.lane
            ) {
                // Bounds check
                if lon >= min_lon && lon <= max_lon && lat >= min_lat && lat <= max_lat {
                    let speed = self.congestion.get_speed(edge_id as usize);

                    // Calculate frustration based on cruise time
                    let cruise_time = self.current_time - cruiser.cruise_start_time;
                    let frustration = (cruise_time / 10.0).min(1.0); // Max frustration at 10 min

                    // Use trip type 37 to indicate cruising (will render as orange)
                    let trip_type = 37.0;

                    result.push(lon);
                    result.push(lat);
                    result.push(heading);
                    result.push(speed);
                    result.push(frustration);
                    result.push(trip_type);
                }
            }
        }

        result
    }

    /// Get parking zone occupancy data for overlay
    /// Format: [zone_lon, zone_lat, occupancy_ratio, ...] for all zones
    #[wasm_bindgen]
    pub fn get_parking_zone_data(&self) -> Vec<f32> {
        let num_zones = self.routes.zones.len();
        let mut result = Vec::with_capacity(num_zones * 3);

        for (i, zone) in self.routes.zones.iter().enumerate() {
            let capacity = self.parking.total_capacity(i);
            let occupied = self.parking.total_occupied(i);

            let occupancy_ratio = if capacity > 0 {
                (occupied as f32) / (capacity as f32)
            } else {
                0.0
            };

            result.push(zone.lon);
            result.push(zone.lat);
            result.push(occupancy_ratio);
        }

        result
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

        // Also check cruising agents
        for cruiser in &self.parking.cruisers {
            if cruiser.route_idx >= cruiser.cruise_route.len() {
                continue;
            }
            let edge_id = cruiser.cruise_route[cruiser.route_idx];
            if let Some((agent_lon, agent_lat, _)) = self.network.interpolate(edge_id, cruiser.edge_progress) {
                let dx = agent_lon - lon;
                let dy = agent_lat - lat;
                let dist_sq = dx * dx + dy * dy;

                if dist_sq < best_dist {
                    best_dist = dist_sq;
                    best_id = cruiser.agent_idx as i32;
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
