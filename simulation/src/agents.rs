//! Agent state management and trip simulation

use std::io::{Cursor, Read};
use crate::network::Network;
use crate::idm::IdmModel;
use crate::AgentDetails;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AgentStatus {
    AtHome = 0,
    TravelingToWork = 1,
    AtWork = 2,
    TravelingHome = 3,
}

impl AgentStatus {
    pub fn as_str(&self) -> &'static str {
        match self {
            AgentStatus::AtHome => "At Home",
            AgentStatus::TravelingToWork => "Traveling to Work",
            AgentStatus::AtWork => "At Work",
            AgentStatus::TravelingHome => "Traveling Home",
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Cell {
    pub lon: f32,
    pub lat: f32,
    pub cell_type: u8,
    pub capacity: u16,
    pub network_node: u32,
}

/// Cold storage for agent static data
struct AgentData {
    home_cell: Vec<u32>,
    work_cell: Vec<u32>,
    departure_time: Vec<u16>,
    return_time: Vec<u16>,
    home_node: Vec<u32>,
    work_node: Vec<u32>,
}

/// Hot data for agents currently traveling
struct TravelingAgents {
    agent_ids: Vec<u32>,
    current_edge: Vec<u32>,
    progress: Vec<f32>,      // 0-1 progress along current edge
    speed: Vec<f32>,         // current speed in m/s
    route: Vec<Vec<u32>>,    // remaining edges in route
    route_index: Vec<usize>, // current position in route
}

pub struct AgentPool {
    cells: Vec<Cell>,
    data: AgentData,

    // Dynamic state
    status: Vec<AgentStatus>,
    frustration: Vec<f32>,

    // Active travelers
    traveling: TravelingAgents,

    // IDM car-following model
    idm: IdmModel,
}

impl AgentPool {
    pub fn new() -> Self {
        AgentPool {
            cells: Vec::new(),
            data: AgentData {
                home_cell: Vec::new(),
                work_cell: Vec::new(),
                departure_time: Vec::new(),
                return_time: Vec::new(),
                home_node: Vec::new(),
                work_node: Vec::new(),
            },
            status: Vec::new(),
            frustration: Vec::new(),
            traveling: TravelingAgents {
                agent_ids: Vec::new(),
                current_edge: Vec::new(),
                progress: Vec::new(),
                speed: Vec::new(),
                route: Vec::new(),
                route_index: Vec::new(),
            },
            idm: IdmModel::default(),
        }
    }

    pub fn load_cells(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);

        // Read header
        let mut magic = [0u8; 4];
        cursor.read_exact(&mut magic).map_err(|e| e.to_string())?;

        if &magic != b"CELL" {
            return Err(format!("Invalid cells magic: {:?}", magic));
        }

        let mut buf4 = [0u8; 4];
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let _version = u32::from_le_bytes(buf4);

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_cells = u32::from_le_bytes(buf4) as usize;

        // Read cells
        self.cells.clear();
        self.cells.reserve(num_cells);

        for _ in 0..num_cells {
            let mut buf = [0u8; 15];
            cursor.read_exact(&mut buf).map_err(|e| e.to_string())?;

            let lon = f32::from_le_bytes([buf[0], buf[1], buf[2], buf[3]]);
            let lat = f32::from_le_bytes([buf[4], buf[5], buf[6], buf[7]]);
            let cell_type = buf[8];
            let capacity = u16::from_le_bytes([buf[9], buf[10]]);
            let network_node = u32::from_le_bytes([buf[11], buf[12], buf[13], buf[14]]);

            self.cells.push(Cell {
                lon,
                lat,
                cell_type,
                capacity,
                network_node,
            });
        }

        Ok(())
    }

    pub fn load_from_binary(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);

        // Read header
        let mut magic = [0u8; 4];
        cursor.read_exact(&mut magic).map_err(|e| e.to_string())?;

        if &magic != b"AGNT" {
            return Err(format!("Invalid agents magic: {:?}", magic));
        }

        let mut buf4 = [0u8; 4];
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let _version = u32::from_le_bytes(buf4);

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_agents = u32::from_le_bytes(buf4) as usize;

        // Clear and reserve
        self.data.home_cell.clear();
        self.data.home_cell.reserve(num_agents);
        self.data.work_cell.clear();
        self.data.work_cell.reserve(num_agents);
        self.data.departure_time.clear();
        self.data.departure_time.reserve(num_agents);
        self.data.return_time.clear();
        self.data.return_time.reserve(num_agents);
        self.data.home_node.clear();
        self.data.home_node.reserve(num_agents);
        self.data.work_node.clear();
        self.data.work_node.reserve(num_agents);

        self.status.clear();
        self.status.resize(num_agents, AgentStatus::AtHome);
        self.frustration.clear();
        self.frustration.resize(num_agents, 0.0);

        // Read agents
        for _ in 0..num_agents {
            let mut buf = [0u8; 20];
            cursor.read_exact(&mut buf).map_err(|e| e.to_string())?;

            let home_cell = u32::from_le_bytes([buf[0], buf[1], buf[2], buf[3]]);
            let work_cell = u32::from_le_bytes([buf[4], buf[5], buf[6], buf[7]]);
            let departure = u16::from_le_bytes([buf[8], buf[9]]);
            let return_time = u16::from_le_bytes([buf[10], buf[11]]);
            let home_node = u32::from_le_bytes([buf[12], buf[13], buf[14], buf[15]]);
            let work_node = u32::from_le_bytes([buf[16], buf[17], buf[18], buf[19]]);

            self.data.home_cell.push(home_cell);
            self.data.work_cell.push(work_cell);
            self.data.departure_time.push(departure);
            self.data.return_time.push(return_time);
            self.data.home_node.push(home_node);
            self.data.work_node.push(work_node);
        }

        Ok(())
    }

    pub fn num_agents(&self) -> usize {
        self.data.home_cell.len()
    }

    pub fn num_cells(&self) -> usize {
        self.cells.len()
    }

    /// Update all agents for one simulation step
    pub fn update(&mut self, network: &Network, current_time: f32, dt_minutes: f32) -> u32 {
        let mut trips_completed = 0u32;

        // Check for departures
        let current_minutes = current_time as u16;

        for agent_id in 0..self.num_agents() {
            match self.status[agent_id] {
                AgentStatus::AtHome => {
                    // Check if should depart for work
                    let dep_time = self.data.departure_time[agent_id];
                    if current_minutes >= dep_time && current_minutes < dep_time + 5 {
                        self.start_trip(agent_id as u32, network, true);
                    }
                }
                AgentStatus::AtWork => {
                    // Check if should depart for home
                    let ret_time = self.data.return_time[agent_id];
                    if current_minutes >= ret_time && current_minutes < ret_time + 5 {
                        self.start_trip(agent_id as u32, network, false);
                    }
                }
                _ => {}
            }
        }

        // Update traveling agents
        let dt_seconds = dt_minutes * 60.0;
        let mut completed_indices = Vec::new();

        for i in 0..self.traveling.agent_ids.len() {
            let agent_id = self.traveling.agent_ids[i];

            // Get current edge
            let edge_id = self.traveling.current_edge[i];
            if let Some(edge) = network.get_edge(edge_id) {
                // Calculate target speed (IDM)
                let desired_speed = (edge.speed_limit as f32) * 1000.0 / 3600.0; // km/h to m/s
                let current_speed = self.traveling.speed[i];

                // Simple acceleration toward desired speed
                let accel = self.idm.calculate_acceleration(
                    current_speed,
                    desired_speed,
                    100.0, // gap to leader (simplified)
                    0.0,   // relative speed
                );

                let new_speed = (current_speed + accel * dt_seconds).max(0.0).min(desired_speed);
                self.traveling.speed[i] = new_speed;

                // Update position
                let distance = new_speed * dt_seconds;
                let progress_delta = distance / edge.length;
                self.traveling.progress[i] += progress_delta;

                // Check for edge completion
                if self.traveling.progress[i] >= 1.0 {
                    self.traveling.route_index[i] += 1;

                    if self.traveling.route_index[i] >= self.traveling.route[i].len() {
                        // Trip complete
                        completed_indices.push(i);
                        trips_completed += 1;
                    } else {
                        // Move to next edge
                        let next_edge = self.traveling.route[i][self.traveling.route_index[i]];
                        self.traveling.current_edge[i] = next_edge;
                        self.traveling.progress[i] = 0.0;
                    }
                }

                // Update frustration based on delay
                let free_flow_speed = desired_speed;
                if new_speed < free_flow_speed * 0.5 {
                    self.frustration[agent_id as usize] += dt_seconds * 0.01;
                }
            }
        }

        // Remove completed trips (in reverse order to preserve indices)
        for &i in completed_indices.iter().rev() {
            let agent_id = self.traveling.agent_ids[i];

            // Update status
            match self.status[agent_id as usize] {
                AgentStatus::TravelingToWork => {
                    self.status[agent_id as usize] = AgentStatus::AtWork;
                }
                AgentStatus::TravelingHome => {
                    self.status[agent_id as usize] = AgentStatus::AtHome;
                    // Decay frustration at home
                    self.frustration[agent_id as usize] *= 0.9;
                }
                _ => {}
            }

            // Remove from traveling list
            self.traveling.agent_ids.swap_remove(i);
            self.traveling.current_edge.swap_remove(i);
            self.traveling.progress.swap_remove(i);
            self.traveling.speed.swap_remove(i);
            self.traveling.route.swap_remove(i);
            self.traveling.route_index.swap_remove(i);
        }

        trips_completed
    }

    fn start_trip(&mut self, agent_id: u32, network: &Network, to_work: bool) {
        let idx = agent_id as usize;

        let (source, target, new_status) = if to_work {
            (
                self.data.home_node[idx],
                self.data.work_node[idx],
                AgentStatus::TravelingToWork,
            )
        } else {
            (
                self.data.work_node[idx],
                self.data.home_node[idx],
                AgentStatus::TravelingHome,
            )
        };

        // Find route
        if let Some(route) = network.find_path(source, target) {
            if !route.is_empty() {
                self.status[idx] = new_status;

                self.traveling.agent_ids.push(agent_id);
                self.traveling.current_edge.push(route[0]);
                self.traveling.progress.push(0.0);
                self.traveling.speed.push(0.0);
                self.traveling.route.push(route);
                self.traveling.route_index.push(0);
            }
        }
    }

    /// Get positions of all active (traveling) agents - interpolated along road edges
    pub fn active_positions(&self, network: &Network) -> Vec<(u32, (f32, f32))> {
        let mut result = Vec::with_capacity(self.traveling.agent_ids.len());

        for (i, &agent_id) in self.traveling.agent_ids.iter().enumerate() {
            let edge_id = self.traveling.current_edge[i];
            let progress = self.traveling.progress[i];

            // Interpolate position along the current road edge
            if let Some((lon, lat, _heading)) = network.interpolate_edge(edge_id, progress) {
                result.push((agent_id, (lon, lat)));
            }
        }

        result
    }

    /// Get render data for an agent - interpolated along road edges
    pub fn get_render_data(&self, agent_id: u32, network: &Network) -> Option<(f32, f32, f32, f32, f32)> {
        let idx = agent_id as usize;
        if idx >= self.num_agents() {
            return None;
        }

        // Find in traveling list
        for (i, &id) in self.traveling.agent_ids.iter().enumerate() {
            if id == agent_id {
                let edge_id = self.traveling.current_edge[i];
                let progress = self.traveling.progress[i];

                // Interpolate position along the current road edge
                if let Some((lon, lat, heading)) = network.interpolate_edge(edge_id, progress) {
                    let speed = self.traveling.speed[i];
                    let frustration = self.frustration[idx];
                    return Some((lon, lat, heading, speed, frustration));
                }
            }
        }

        // Not traveling
        None
    }

    /// Get detailed info about an agent
    pub fn get_details(&self, agent_id: u32, network: &Network) -> Option<AgentDetails> {
        let idx = agent_id as usize;
        if idx >= self.num_agents() {
            return None;
        }

        let home_cell = self.cells.get(self.data.home_cell[idx] as usize)?;
        let work_cell = self.cells.get(self.data.work_cell[idx] as usize)?;

        // Get current position
        let (current_lon, current_lat, speed) = if let Some((lon, lat, _, spd, _)) = self.get_render_data(agent_id, network) {
            (lon, lat, spd)
        } else {
            // At home or work
            let cell = if self.status[idx] == AgentStatus::AtWork { work_cell } else { home_cell };
            (cell.lon, cell.lat, 0.0)
        };

        // Calculate progress if traveling
        let progress = self.traveling.agent_ids.iter()
            .position(|&id| id == agent_id)
            .map(|i| {
                let route_len = self.traveling.route[i].len();
                let current_idx = self.traveling.route_index[i];
                let edge_progress = self.traveling.progress[i];
                if route_len > 0 {
                    (current_idx as f32 + edge_progress) / route_len as f32
                } else {
                    0.0
                }
            })
            .unwrap_or(0.0);

        Some(AgentDetails {
            id: agent_id,
            status: self.status[idx].as_str().to_string(),
            trip_type: "Unknown".to_string(),
            home_lon: home_cell.lon,
            home_lat: home_cell.lat,
            work_lon: work_cell.lon,
            work_lat: work_cell.lat,
            current_lon,
            current_lat,
            progress,
            speed,
            frustration: self.frustration[idx],
            departure_time: self.data.departure_time[idx],
            return_time: self.data.return_time[idx],
        })
    }

    /// Count agents by status
    pub fn count_by_status(&self) -> (u32, u32, u32) {
        let mut at_home = 0u32;
        let mut at_work = 0u32;
        let mut traveling = 0u32;

        for &status in &self.status {
            match status {
                AgentStatus::AtHome => at_home += 1,
                AgentStatus::AtWork => at_work += 1,
                AgentStatus::TravelingToWork | AgentStatus::TravelingHome => traveling += 1,
            }
        }

        (at_home, at_work, traveling)
    }

    /// Calculate average metrics for traveling agents
    pub fn average_metrics(&self) -> (f32, f32) {
        if self.traveling.agent_ids.is_empty() {
            return (0.0, 0.0);
        }

        let avg_speed = self.traveling.speed.iter().sum::<f32>()
            / self.traveling.speed.len() as f32;

        let avg_frustration: f32 = self.traveling.agent_ids.iter()
            .map(|&id| self.frustration[id as usize])
            .sum::<f32>() / self.traveling.agent_ids.len() as f32;

        (avg_speed, avg_frustration)
    }
}

impl Default for AgentPool {
    fn default() -> Self {
        Self::new()
    }
}
