//! Spatial indexing for efficient viewport queries

use crate::Rect;

/// Grid-based spatial hash for fast agent queries
pub struct SpatialIndex {
    cells: Vec<Vec<u32>>,
    cell_size_lon: f32,
    cell_size_lat: f32,
    min_lon: f32,
    min_lat: f32,
    cols: usize,
    rows: usize,
}

impl SpatialIndex {
    pub fn new(min_lon: f32, max_lon: f32, min_lat: f32, max_lat: f32, grid_size: usize) -> Self {
        let cols = grid_size;
        let rows = grid_size;

        let cell_size_lon = (max_lon - min_lon) / cols as f32;
        let cell_size_lat = (max_lat - min_lat) / rows as f32;

        let cells = vec![Vec::new(); cols * rows];

        SpatialIndex {
            cells,
            cell_size_lon,
            cell_size_lat,
            min_lon,
            min_lat,
            cols,
            rows,
        }
    }

    /// Clear all entries
    pub fn clear(&mut self) {
        for cell in &mut self.cells {
            cell.clear();
        }
    }

    /// Insert an agent at a position
    pub fn insert(&mut self, agent_id: u32, lon: f32, lat: f32) {
        if let Some(idx) = self.cell_index(lon, lat) {
            self.cells[idx].push(agent_id);
        }
    }

    /// Query all agents within a rectangle
    pub fn query(&self, rect: &Rect) -> Vec<u32> {
        let mut result = Vec::new();

        // Find cell range
        let min_col = ((rect.min_lon - self.min_lon) / self.cell_size_lon).floor() as i32;
        let max_col = ((rect.max_lon - self.min_lon) / self.cell_size_lon).ceil() as i32;
        let min_row = ((rect.min_lat - self.min_lat) / self.cell_size_lat).floor() as i32;
        let max_row = ((rect.max_lat - self.min_lat) / self.cell_size_lat).ceil() as i32;

        // Clamp to valid range
        let min_col = min_col.max(0) as usize;
        let max_col = (max_col as usize).min(self.cols);
        let min_row = min_row.max(0) as usize;
        let max_row = (max_row as usize).min(self.rows);

        // Collect agents from all overlapping cells
        for row in min_row..max_row {
            for col in min_col..max_col {
                let idx = row * self.cols + col;
                if idx < self.cells.len() {
                    result.extend(&self.cells[idx]);
                }
            }
        }

        result
    }

    /// Get cell index for a position
    fn cell_index(&self, lon: f32, lat: f32) -> Option<usize> {
        let col = ((lon - self.min_lon) / self.cell_size_lon).floor() as usize;
        let row = ((lat - self.min_lat) / self.cell_size_lat).floor() as usize;

        if col < self.cols && row < self.rows {
            Some(row * self.cols + col)
        } else {
            None
        }
    }

    /// Count total agents in index
    #[allow(dead_code)]
    pub fn count(&self) -> usize {
        self.cells.iter().map(|c| c.len()).sum()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_insert_and_query() {
        let mut index = SpatialIndex::new(-123.0, -122.0, 45.0, 46.0, 10);

        // Insert some agents
        index.insert(1, -122.5, 45.5);
        index.insert(2, -122.6, 45.5);
        index.insert(3, -122.1, 45.9);

        // Query area containing agents 1 and 2
        let rect = Rect {
            min_lon: -122.7,
            max_lon: -122.4,
            min_lat: 45.4,
            max_lat: 45.6,
        };

        let result = index.query(&rect);
        assert!(result.contains(&1));
        assert!(result.contains(&2));
        assert!(!result.contains(&3));
    }

    #[test]
    fn test_clear() {
        let mut index = SpatialIndex::new(-123.0, -122.0, 45.0, 46.0, 10);

        index.insert(1, -122.5, 45.5);
        assert_eq!(index.count(), 1);

        index.clear();
        assert_eq!(index.count(), 0);
    }
}
