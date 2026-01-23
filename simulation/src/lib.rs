mod network;
mod agents;
mod idm;
mod spatial;

use wasm_bindgen::prelude::*;
use serde::{Serialize, Deserialize};

// Re-export for WASM bindings
pub use network::Network;
pub use agents::{AgentPool, AgentStatus};
pub use spatial::SpatialIndex;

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

/// Simulation statistics returned to JS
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

/// Bounding box for viewport queries
#[derive(Clone, Copy)]
pub struct Rect {
    pub min_lon: f32,
    pub max_lon: f32,
    pub min_lat: f32,
    pub max_lat: f32,
}

/// Main simulation state
#[wasm_bindgen]
pub struct Simulation {
    network: Network,
    agents: AgentPool,
    spatial: SpatialIndex,

    // Simulation state
    current_time: f32,  // Minutes since midnight
    speed_multiplier: f32,
    paused: bool,
    trips_completed: u32,
}

#[wasm_bindgen]
impl Simulation {
    /// Create a new simulation instance
    #[wasm_bindgen(constructor)]
    pub fn new() -> Simulation {
        #[cfg(feature = "console_error_panic_hook")]
        set_panic_hook();

        console_log!("Simulation created");

        Simulation {
            network: Network::new(),
            agents: AgentPool::new(),
            spatial: SpatialIndex::new(-123.2, -122.2, 45.2, 45.7, 100),
            current_time: 0.0,
            speed_multiplier: 1.0,
            paused: false,
            trips_completed: 0,
        }
    }

    /// Load network data from binary buffer
    #[wasm_bindgen]
    pub fn load_network(&mut self, data: &[u8]) -> bool {
        match self.network.load_from_binary(data) {
            Ok(_) => {
                console_log!("Loaded network: {} nodes, {} edges",
                    self.network.num_nodes(), self.network.num_edges());
                true
            }
            Err(e) => {
                console_log!("Failed to load network: {}", e);
                false
            }
        }
    }

    /// Load cell data from binary buffer
    #[wasm_bindgen]
    pub fn load_cells(&mut self, data: &[u8]) -> bool {
        match self.agents.load_cells(data) {
            Ok(_) => {
                console_log!("Loaded {} cells", self.agents.num_cells());
                true
            }
            Err(e) => {
                console_log!("Failed to load cells: {}", e);
                false
            }
        }
    }

    /// Load agent data from binary buffer
    #[wasm_bindgen]
    pub fn load_agents(&mut self, data: &[u8]) -> bool {
        match self.agents.load_from_binary(data) {
            Ok(_) => {
                console_log!("Loaded {} agents", self.agents.num_agents());
                // Update spatial index bounds based on agents
                self.spatial = SpatialIndex::new(
                    self.network.bounds().0,
                    self.network.bounds().1,
                    self.network.bounds().2,
                    self.network.bounds().3,
                    100
                );
                true
            }
            Err(e) => {
                console_log!("Failed to load agents: {}", e);
                false
            }
        }
    }

    /// Advance simulation by dt seconds
    #[wasm_bindgen]
    pub fn tick(&mut self, dt: f32) {
        if self.paused {
            return;
        }

        // Convert dt (real seconds) to simulation minutes
        let sim_minutes = dt * self.speed_multiplier / 60.0 * 60.0; // 1 real second = 1 sim minute at 1x
        self.current_time += sim_minutes;

        // Wrap around at midnight
        if self.current_time >= 1440.0 {
            self.current_time -= 1440.0;
            self.trips_completed = 0;  // Reset daily counter
        }

        // Update agents
        let completed = self.agents.update(&self.network, self.current_time, sim_minutes);
        self.trips_completed += completed;

        // Update spatial index for active agents
        self.spatial.clear();
        for (id, pos) in self.agents.active_positions(&self.network) {
            self.spatial.insert(id, pos.0, pos.1);
        }
    }

    /// Get agents visible in the given viewport
    #[wasm_bindgen]
    pub fn get_visible_agents(&self, min_lon: f32, max_lon: f32, min_lat: f32, max_lat: f32) -> Vec<f32> {
        let rect = Rect { min_lon, max_lon, min_lat, max_lat };
        let agent_ids = self.spatial.query(&rect);

        // Return as flat array: [lon0, lat0, heading0, speed0, frustration0, lon1, lat1, ...]
        let mut result = Vec::with_capacity(agent_ids.len() * 5);

        for id in agent_ids {
            if let Some((lon, lat, heading, speed, frustration)) = self.agents.get_render_data(id, &self.network) {
                result.push(lon);
                result.push(lat);
                result.push(heading);
                result.push(speed);
                result.push(frustration);
            }
        }

        result
    }

    /// Get detailed info about a specific agent
    #[wasm_bindgen]
    pub fn get_agent_details(&self, id: u32) -> JsValue {
        if let Some(details) = self.agents.get_details(id, &self.network) {
            serde_wasm_bindgen::to_value(&details).unwrap_or(JsValue::NULL)
        } else {
            JsValue::NULL
        }
    }

    /// Get simulation statistics
    #[wasm_bindgen]
    pub fn get_stats(&self) -> JsValue {
        let (at_home, at_work, traveling) = self.agents.count_by_status();
        let (avg_speed, avg_frustration) = self.agents.average_metrics();

        let stats = SimulationStats {
            current_time: self.current_time,
            active_agents: traveling,
            total_agents: self.agents.num_agents() as u32,
            agents_at_home: at_home,
            agents_at_work: at_work,
            agents_traveling: traveling,
            avg_speed,
            avg_frustration,
            trips_completed: self.trips_completed,
        };

        serde_wasm_bindgen::to_value(&stats).unwrap_or(JsValue::NULL)
    }

    /// Set simulation speed multiplier
    #[wasm_bindgen]
    pub fn set_speed(&mut self, multiplier: f32) {
        self.speed_multiplier = multiplier.max(0.1).min(100.0);
    }

    /// Pause the simulation
    #[wasm_bindgen]
    pub fn pause(&mut self) {
        self.paused = true;
    }

    /// Resume the simulation
    #[wasm_bindgen]
    pub fn resume(&mut self) {
        self.paused = false;
    }

    /// Check if simulation is paused
    #[wasm_bindgen]
    pub fn is_paused(&self) -> bool {
        self.paused
    }

    /// Set simulation time (for scrubbing)
    #[wasm_bindgen]
    pub fn set_time(&mut self, minutes: f32) {
        self.current_time = minutes.max(0.0).min(1439.0);
    }

    /// Get network node positions for rendering roads
    #[wasm_bindgen]
    pub fn get_road_segments(&self) -> Vec<f32> {
        self.network.get_segments_for_render()
    }

    /// Get number of road segments
    #[wasm_bindgen]
    pub fn num_road_segments(&self) -> u32 {
        self.network.num_edges() as u32
    }

    /// Find agent at screen position
    #[wasm_bindgen]
    pub fn find_agent_at(&self, lon: f32, lat: f32, radius: f32) -> i32 {
        let rect = Rect {
            min_lon: lon - radius,
            max_lon: lon + radius,
            min_lat: lat - radius,
            max_lat: lat + radius,
        };

        let candidates = self.spatial.query(&rect);

        let mut best_id = -1i32;
        let mut best_dist = radius * radius;

        for id in candidates {
            if let Some((agent_lon, agent_lat, _, _, _)) = self.agents.get_render_data(id, &self.network) {
                let dx = agent_lon - lon;
                let dy = agent_lat - lat;
                let dist_sq = dx * dx + dy * dy;

                if dist_sq < best_dist {
                    best_dist = dist_sq;
                    best_id = id as i32;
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
