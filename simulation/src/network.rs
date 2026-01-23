//! Road network data structures and routing

use std::io::{Cursor, Read};

#[derive(Clone, Copy, Debug)]
pub struct Node {
    pub lon: f32,
    pub lat: f32,
}

#[derive(Clone, Copy, Debug)]
pub struct Edge {
    pub from: u32,
    pub to: u32,
    pub length: f32,      // meters
    pub speed_limit: u8,  // km/h
    pub lanes: u8,
    pub oneway: bool,
    pub road_type: u8,    // 0=highway, 1=arterial, 2=collector, 3=local
}

impl Edge {
    /// Free-flow travel time in minutes
    pub fn free_flow_time(&self) -> f32 {
        // length (m) / speed (km/h) * 60 min/h / 1000 m/km
        (self.length / (self.speed_limit as f32)) * 0.06
    }

    /// Capacity in vehicles per hour per lane (simplified BPR)
    pub fn capacity_per_lane(&self) -> f32 {
        match self.road_type {
            0 => 2000.0,  // Highway
            1 => 1200.0,  // Arterial
            2 => 800.0,   // Collector
            _ => 400.0,   // Local
        }
    }
}

pub struct Network {
    nodes: Vec<Node>,
    edges: Vec<Edge>,

    // Adjacency lists
    out_edges: Vec<Vec<u32>>,  // out_edges[node_id] = list of edge indices

    // Precomputed bounds
    min_lon: f32,
    max_lon: f32,
    min_lat: f32,
    max_lat: f32,
}

impl Network {
    pub fn new() -> Self {
        Network {
            nodes: Vec::new(),
            edges: Vec::new(),
            out_edges: Vec::new(),
            min_lon: f32::MAX,
            max_lon: f32::MIN,
            min_lat: f32::MAX,
            max_lat: f32::MIN,
        }
    }

    pub fn load_from_binary(&mut self, data: &[u8]) -> Result<(), String> {
        let mut cursor = Cursor::new(data);

        // Read header
        let mut magic = [0u8; 4];
        cursor.read_exact(&mut magic).map_err(|e| e.to_string())?;

        if &magic != b"ROAD" {
            return Err(format!("Invalid magic: {:?}", magic));
        }

        let mut buf4 = [0u8; 4];
        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let _version = u32::from_le_bytes(buf4);

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_nodes = u32::from_le_bytes(buf4) as usize;

        cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;
        let num_edges = u32::from_le_bytes(buf4) as usize;

        // Read nodes
        self.nodes.clear();
        self.nodes.reserve(num_nodes);

        for _ in 0..num_nodes {
            let mut buf8 = [0u8; 8];
            cursor.read_exact(&mut buf8).map_err(|e| e.to_string())?;

            let lon = f32::from_le_bytes([buf8[0], buf8[1], buf8[2], buf8[3]]);
            let lat = f32::from_le_bytes([buf8[4], buf8[5], buf8[6], buf8[7]]);

            self.min_lon = self.min_lon.min(lon);
            self.max_lon = self.max_lon.max(lon);
            self.min_lat = self.min_lat.min(lat);
            self.max_lat = self.max_lat.max(lat);

            self.nodes.push(Node { lon, lat });
        }

        // Read edges
        self.edges.clear();
        self.edges.reserve(num_edges);

        for _ in 0..num_edges {
            // from: u32, to: u32, length: f32
            let mut buf12 = [0u8; 12];
            cursor.read_exact(&mut buf12).map_err(|e| e.to_string())?;

            let from = u32::from_le_bytes([buf12[0], buf12[1], buf12[2], buf12[3]]);
            let to = u32::from_le_bytes([buf12[4], buf12[5], buf12[6], buf12[7]]);
            let length = f32::from_le_bytes([buf12[8], buf12[9], buf12[10], buf12[11]]);

            // speed: u8, lanes: u8, flags: u8, road_type: u8
            let mut buf4 = [0u8; 4];
            cursor.read_exact(&mut buf4).map_err(|e| e.to_string())?;

            let speed_limit = buf4[0];
            let lanes = buf4[1];
            let oneway = (buf4[2] & 1) != 0;
            let road_type = buf4[3];

            self.edges.push(Edge {
                from,
                to,
                length,
                speed_limit,
                lanes,
                oneway,
                road_type,
            });
        }

        // Build adjacency lists
        self.build_adjacency();

        Ok(())
    }

    fn build_adjacency(&mut self) {
        self.out_edges = vec![Vec::new(); self.nodes.len()];

        for (i, edge) in self.edges.iter().enumerate() {
            self.out_edges[edge.from as usize].push(i as u32);
        }
    }

    pub fn num_nodes(&self) -> usize {
        self.nodes.len()
    }

    pub fn num_edges(&self) -> usize {
        self.edges.len()
    }

    pub fn bounds(&self) -> (f32, f32, f32, f32) {
        (self.min_lon, self.max_lon, self.min_lat, self.max_lat)
    }

    pub fn get_node(&self, id: u32) -> Option<&Node> {
        self.nodes.get(id as usize)
    }

    pub fn get_edge(&self, id: u32) -> Option<&Edge> {
        self.edges.get(id as usize)
    }

    pub fn out_edges_for(&self, node_id: u32) -> &[u32] {
        self.out_edges.get(node_id as usize)
            .map(|v| v.as_slice())
            .unwrap_or(&[])
    }

    /// Get road segments for rendering
    /// Returns flat array: [from_lon, from_lat, to_lon, to_lat, road_type, ...]
    pub fn get_segments_for_render(&self) -> Vec<f32> {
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
                result.push(edge.road_type as f32);
            }
        }

        result
    }

    /// Interpolate position along an edge
    pub fn interpolate_edge(&self, edge_id: u32, progress: f32) -> Option<(f32, f32, f32)> {
        let edge = self.edges.get(edge_id as usize)?;
        let from = self.nodes.get(edge.from as usize)?;
        let to = self.nodes.get(edge.to as usize)?;

        let lon = from.lon + (to.lon - from.lon) * progress;
        let lat = from.lat + (to.lat - from.lat) * progress;

        // Calculate heading (in radians, 0 = north, clockwise)
        let dx = to.lon - from.lon;
        let dy = to.lat - from.lat;
        let heading = dx.atan2(dy);

        Some((lon, lat, heading))
    }

    /// Simple routing: find path from source to target
    /// Returns list of edge IDs
    pub fn find_path(&self, source: u32, target: u32) -> Option<Vec<u32>> {
        if source == target {
            return Some(Vec::new());
        }

        // Simple BFS for now (should use A* for better performance)
        use std::collections::VecDeque;

        let mut visited = vec![false; self.nodes.len()];
        let mut parent = vec![u32::MAX; self.nodes.len()];
        let mut parent_edge = vec![u32::MAX; self.nodes.len()];

        let mut queue = VecDeque::new();
        queue.push_back(source);
        visited[source as usize] = true;

        while let Some(current) = queue.pop_front() {
            if current == target {
                // Reconstruct path
                let mut path = Vec::new();
                let mut node = target;

                while node != source {
                    let edge_id = parent_edge[node as usize];
                    path.push(edge_id);
                    node = parent[node as usize];
                }

                path.reverse();
                return Some(path);
            }

            for &edge_id in self.out_edges_for(current) {
                let edge = &self.edges[edge_id as usize];
                let neighbor = edge.to;

                if !visited[neighbor as usize] {
                    visited[neighbor as usize] = true;
                    parent[neighbor as usize] = current;
                    parent_edge[neighbor as usize] = edge_id;
                    queue.push_back(neighbor);
                }
            }
        }

        None
    }
}

impl Default for Network {
    fn default() -> Self {
        Self::new()
    }
}
