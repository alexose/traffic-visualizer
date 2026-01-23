//! Intelligent Driver Model (IDM) for car-following behavior
//!
//! The IDM is a time-continuous car-following model that calculates acceleration
//! based on the current speed, desired speed, and gap to the vehicle ahead.

/// IDM model parameters
pub struct IdmModel {
    /// Desired velocity (m/s) - typically set per-road, this is a default
    pub v0: f32,
    /// Safe time headway (s)
    pub t: f32,
    /// Maximum acceleration (m/s^2)
    pub a: f32,
    /// Comfortable deceleration (m/s^2)
    pub b: f32,
    /// Minimum gap (m)
    pub s0: f32,
    /// Acceleration exponent (typically 4)
    pub delta: f32,
}

impl IdmModel {
    pub fn new(v0: f32, t: f32, a: f32, b: f32, s0: f32, delta: f32) -> Self {
        IdmModel { v0, t, a, b, s0, delta }
    }

    /// Calculate acceleration using the IDM formula
    ///
    /// # Arguments
    /// * `v` - Current velocity (m/s)
    /// * `v0` - Desired velocity for this road (m/s)
    /// * `s` - Gap to vehicle ahead (m)
    /// * `dv` - Velocity difference with vehicle ahead (m/s), positive if approaching
    ///
    /// # Returns
    /// Acceleration (m/s^2)
    pub fn calculate_acceleration(&self, v: f32, v0: f32, s: f32, dv: f32) -> f32 {
        // Free road term: accelerate toward desired velocity
        let free_road = 1.0 - (v / v0).powf(self.delta);

        // Interaction term: decelerate if too close to vehicle ahead
        let s_star = self.desired_gap(v, dv);
        let interaction = (s_star / s.max(0.1)).powi(2);

        // Combined acceleration
        self.a * (free_road - interaction)
    }

    /// Calculate desired gap based on current speed and approach rate
    fn desired_gap(&self, v: f32, dv: f32) -> f32 {
        self.s0 + v * self.t + (v * dv) / (2.0 * (self.a * self.b).sqrt())
    }

    /// Calculate steady-state speed for a given density
    /// Useful for equilibrium flow calculations
    #[allow(dead_code)]
    pub fn equilibrium_speed(&self, density: f32, lane_length: f32) -> f32 {
        if density <= 0.0 {
            return self.v0;
        }

        // Average spacing at this density
        let spacing = lane_length / density;

        // Solve for equilibrium speed where acceleration = 0
        // This is a simplified approximation
        let effective_gap = spacing - 5.0; // Subtract vehicle length

        if effective_gap <= self.s0 {
            return 0.0;
        }

        // Iterative solution
        let mut v = self.v0;
        for _ in 0..10 {
            let s_star = self.s0 + v * self.t;
            let ratio = s_star / effective_gap;

            if ratio >= 1.0 {
                v *= 0.9;
            } else {
                let factor = (1.0 - ratio.powi(2)).powf(1.0 / self.delta);
                v = self.v0 * factor;
            }
        }

        v.max(0.0).min(self.v0)
    }
}

impl Default for IdmModel {
    fn default() -> Self {
        IdmModel {
            v0: 33.0,   // ~120 km/h default (overridden per-road)
            t: 1.5,     // 1.5s safe headway
            a: 1.4,     // 1.4 m/s^2 max acceleration
            b: 2.0,     // 2.0 m/s^2 comfortable braking
            s0: 2.0,    // 2m minimum gap
            delta: 4.0, // Standard exponent
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_free_acceleration() {
        let idm = IdmModel::default();

        // Starting from rest with no car ahead
        let accel = idm.calculate_acceleration(0.0, 30.0, 100.0, 0.0);
        assert!(accel > 0.0, "Should accelerate from rest");
        assert!(accel <= idm.a, "Should not exceed max acceleration");
    }

    #[test]
    fn test_steady_state() {
        let idm = IdmModel::default();

        // At desired speed with large gap
        let accel = idm.calculate_acceleration(30.0, 30.0, 100.0, 0.0);
        assert!(accel.abs() < 0.5, "Should be near zero at desired speed");
    }

    #[test]
    fn test_braking() {
        let idm = IdmModel::default();

        // Close to car ahead while moving fast
        let accel = idm.calculate_acceleration(30.0, 30.0, 5.0, 10.0);
        assert!(accel < 0.0, "Should brake when too close");
    }
}
