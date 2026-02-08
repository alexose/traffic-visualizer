#!/usr/bin/env python3
"""
Trip type definitions for diverse traffic simulation.

Each trip type defines:
- probability: how common this trip type is
- departure_time: (mean, std) in minutes from midnight
- return_time: (mean, std) in minutes from midnight
- origin_type: what kind of place they start from
- dest_type: what kind of place they go to
- dest_strategy: how to pick the destination ('nearest', 'weighted', 'specific')
"""

import numpy as np

# Destination type codes (for zone classification)
DEST_RESIDENTIAL = 0
DEST_COMMERCIAL = 1    # offices
DEST_RETAIL = 2        # shopping/grocery
DEST_INDUSTRIAL = 3
DEST_HEALTHCARE = 4    # hospitals, clinics
DEST_EDUCATION = 5     # schools
DEST_ENTERTAINMENT = 6 # bars, restaurants, venues
DEST_AIRPORT = 7
DEST_RECREATION = 8    # parks, gyms
DEST_WORSHIP = 9       # churches

# External boundary entry points (for through traffic)
DEST_EXTERNAL_I5_NORTH = 10      # Vancouver, WA
DEST_EXTERNAL_I5_SOUTH = 11      # Salem, OR
DEST_EXTERNAL_I84_EAST = 12      # Gresham, Hood River
DEST_EXTERNAL_I205_NORTH = 13    # Vancouver via I-205
DEST_EXTERNAL_I205_SOUTH = 14    # Oregon City, Clackamas
DEST_EXTERNAL_US26_WEST = 15     # Coast, Hillsboro
DEST_EXTERNAL_US26_EAST = 16     # Mt Hood

TRIP_TYPES = {
    # === WORK TRIPS ===
    'commute_regular': {
        'probability': 0.40,
        'departure': (480, 45),    # 8:00 AM ± 45 min
        'return': (1050, 60),      # 5:30 PM ± 60 min
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Regular 9-5 office workers'
    },
    'commute_early': {
        'probability': 0.05,
        'departure': (360, 30),    # 6:00 AM
        'return': (900, 45),       # 3:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Early shift office workers'
    },
    'construction_worker': {
        'probability': 0.03,
        'departure': (330, 20),    # 5:30 AM (very early)
        'return': (900, 30),       # 3:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_INDUSTRIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Construction and trades, early start'
    },
    'shift_worker_morning': {
        'probability': 0.02,
        'departure': (300, 30),    # 5:00 AM
        'return': (780, 30),       # 1:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_INDUSTRIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Morning shift warehouse/factory'
    },
    'shift_worker_evening': {
        'probability': 0.02,
        'departure': (840, 30),    # 2:00 PM
        'return': (1380, 30),      # 11:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_INDUSTRIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Evening shift workers'
    },
    'shift_worker_night': {
        'probability': 0.01,
        'departure': (1320, 30),   # 10:00 PM
        'return': (360, 30),       # 6:00 AM (next day, wraps)
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_INDUSTRIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Night shift workers'
    },

    # === HEALTHCARE ===
    'healthcare_appointment': {
        'probability': 0.03,
        'departure': (540, 90),    # 9:00 AM ± 90 min (spread through day)
        'return': (660, 90),       # 11:00 AM ± 90 min (short visits)
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_HEALTHCARE,
        'dest_strategy': 'nearest',
        'description': 'Doctor/dentist appointments'
    },
    'healthcare_worker': {
        'probability': 0.02,
        'departure': (390, 60),    # 6:30 AM (early hospital shifts)
        'return': (1110, 60),      # 6:30 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_HEALTHCARE,
        'dest_strategy': 'weighted_distance',
        'description': 'Nurses, doctors, hospital staff'
    },
    'emergency_response': {
        'probability': 0.005,
        'departure': (720, 600),   # Truly random throughout 24h (720 ± 600 = ~0-1320)
        'return': (780, 600),      # Short trips
        'origin': DEST_HEALTHCARE,  # Station
        'dest': DEST_RESIDENTIAL,   # Emergency site
        'dest_strategy': 'random',
        'description': 'Ambulance, fire response'
    },

    # === EDUCATION ===
    'school_dropoff': {
        'probability': 0.04,
        'departure': (465, 15),    # 7:45 AM (tight window)
        'return': (495, 15),       # 8:15 AM (quick return or continue to work)
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_EDUCATION,
        'dest_strategy': 'nearest',
        'description': 'Parents dropping kids at school'
    },
    'school_pickup': {
        'probability': 0.04,
        'departure': (900, 30),    # 3:00 PM
        'return': (960, 30),       # 4:00 PM
        'origin': DEST_RESIDENTIAL,  # or work
        'dest': DEST_EDUCATION,
        'dest_strategy': 'nearest',
        'description': 'Parents picking up from school'
    },

    # === SHOPPING/ERRANDS ===
    'grocery_trip': {
        'probability': 0.05,
        'departure': (1080, 60),   # 6:00 PM (after work)
        'return': (1140, 60),      # 7:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RETAIL,
        'dest_strategy': 'nearest',
        'description': 'Evening grocery run'
    },
    'midday_errands': {
        'probability': 0.03,
        'departure': (720, 60),    # Noon
        'return': (840, 60),       # 2:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RETAIL,
        'dest_strategy': 'nearest',
        'description': 'Midday shopping, errands'
    },

    # === RECREATION ===
    'gym_morning': {
        'probability': 0.02,
        'departure': (330, 30),    # 5:30 AM
        'return': (420, 30),       # 7:00 AM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RECREATION,
        'dest_strategy': 'nearest',
        'description': 'Early morning gym'
    },
    'gym_evening': {
        'probability': 0.03,
        'departure': (1050, 45),   # 5:30 PM
        'return': (1140, 45),      # 7:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RECREATION,
        'dest_strategy': 'nearest',
        'description': 'After-work gym'
    },
    'park_recreation': {
        'probability': 0.02,
        'departure': (600, 120),   # 10:00 AM (weekend feel)
        'return': (780, 120),      # 1:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RECREATION,
        'dest_strategy': 'weighted_distance',
        'description': 'Park visits, hiking, outdoor recreation'
    },

    # === ENTERTAINMENT/NIGHTLIFE ===
    'dinner_out': {
        'probability': 0.04,
        'departure': (1110, 45),   # 6:30 PM
        'return': (1230, 45),      # 8:30 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_ENTERTAINMENT,
        'dest_strategy': 'weighted_distance',
        'description': 'Dinner at restaurants'
    },
    'nightlife': {
        'probability': 0.02,
        'departure': (1260, 60),   # 9:00 PM
        'return': (1410, 60),      # 11:30 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_ENTERTAINMENT,
        'dest_strategy': 'weighted_distance',
        'description': 'Bars, clubs, late entertainment'
    },
    'late_night_return': {
        'probability': 0.01,
        'departure': (1410, 60),   # 11:30 PM
        'return': (90, 60),        # 1:30 AM (wraps)
        'origin': DEST_ENTERTAINMENT,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Heading home from bars/clubs'
    },

    # === AIRPORT ===
    'airport_departure': {
        'probability': 0.008,
        'departure': (300, 180),   # Spread through day, early bias
        'return': (360, 180),      # Short trip to airport
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_AIRPORT,
        'dest_strategy': 'specific',  # Always PDX
        'description': 'Heading to airport for flight'
    },
    'airport_arrival': {
        'probability': 0.008,
        'departure': (600, 240),   # Arrivals spread through day
        'return': (720, 240),
        'origin': DEST_AIRPORT,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Arriving from airport'
    },

    # === SERVICE/DELIVERY ===
    'delivery_driver': {
        'probability': 0.01,
        'departure': (480, 120),   # Throughout day
        'return': (960, 120),
        'origin': DEST_INDUSTRIAL,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'random',
        'description': 'Package delivery (Amazon, UPS, etc.)'
    },
    'food_delivery_lunch': {
        'probability': 0.005,
        'departure': (690, 30),    # 11:30 AM
        'return': (810, 30),       # 1:30 PM
        'origin': DEST_ENTERTAINMENT,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'random',
        'description': 'Lunch food delivery'
    },
    'food_delivery_dinner': {
        'probability': 0.008,
        'departure': (1080, 60),   # 6:00 PM
        'return': (1260, 60),      # 9:00 PM
        'origin': DEST_ENTERTAINMENT,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'random',
        'description': 'Dinner food delivery'
    },

    # === POLICE/EMERGENCY SERVICES ===
    'police_patrol': {
        'probability': 0.006,
        'departure': (720, 600),   # Truly random 24h
        'return': (1200, 600),     # Long shifts
        'origin': DEST_COMMERCIAL,  # Precinct
        'dest': DEST_RESIDENTIAL,   # Patrol areas
        'dest_strategy': 'random',
        'description': 'Police patrol vehicles'
    },

    # === WORSHIP ===
    'sunday_church': {
        'probability': 0.015,
        'departure': (570, 30),    # 9:30 AM Sunday
        'return': (720, 30),       # Noon
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_WORSHIP,
        'dest_strategy': 'nearest',
        'description': 'Sunday church attendance'
    },

    # === SOCIAL ===
    'social_visit': {
        'probability': 0.02,
        'departure': (1080, 180),  # Evening, spread
        'return': (1260, 180),
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RESIDENTIAL,  # Visiting friends
        'dest_strategy': 'random',
        'description': 'Visiting friends/family'
    },

    # === COFFEE ===
    'coffee_run': {
        'probability': 0.02,
        'departure': (420, 45),    # 7:00 AM
        'return': (450, 45),       # 7:30 AM (quick)
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RETAIL,
        'dest_strategy': 'nearest',
        'description': 'Morning coffee stop'
    },

    # === OVERNIGHT / 24-HOUR ===
    'overnight_trucking': {
        'probability': 0.008,
        'departure': (120, 120),   # 2:00 AM ± 2 hours
        'return': (360, 120),      # 6:00 AM
        'origin': DEST_INDUSTRIAL,
        'dest': DEST_INDUSTRIAL,
        'dest_strategy': 'random',
        'description': 'Overnight freight/trucking'
    },
    'red_eye_arrival': {
        'probability': 0.004,
        'departure': (60, 90),     # 1:00 AM ± 90 min
        'return': (180, 90),       # 3:00 AM
        'origin': DEST_AIRPORT,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Red-eye flight arrivals'
    },
    'bar_worker_home': {
        'probability': 0.005,
        'departure': (150, 60),    # 2:30 AM ± 1 hour
        'return': (240, 60),       # 4:00 AM
        'origin': DEST_ENTERTAINMENT,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Bar/restaurant staff going home'
    },
    'night_nurse_shift': {
        'probability': 0.008,
        'departure': (420, 30),    # 7:00 AM (end of night shift)
        'return': (480, 30),       # 8:00 AM
        'origin': DEST_HEALTHCARE,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Night shift nurses going home'
    },
    'night_nurse_start': {
        'probability': 0.008,
        'departure': (1140, 30),   # 7:00 PM (start of night shift)
        'return': (1200, 30),      # 8:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_HEALTHCARE,
        'dest_strategy': 'weighted_distance',
        'description': 'Night shift nurses arriving'
    },
    'late_night_uber': {
        'probability': 0.01,
        'departure': (90, 90),     # 1:30 AM ± 90 min (midnight to 3 AM)
        'return': (180, 90),       # 3:00 AM
        'origin': DEST_ENTERTAINMENT,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'random',
        'description': 'Late night rideshare/taxi'
    },
    'early_baker': {
        'probability': 0.003,
        'departure': (180, 30),    # 3:00 AM
        'return': (240, 30),       # 4:00 AM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RETAIL,
        'dest_strategy': 'weighted_distance',
        'description': 'Bakers and early food prep'
    },
    'newspaper_delivery': {
        'probability': 0.002,
        'departure': (240, 30),    # 4:00 AM
        'return': (360, 30),       # 6:00 AM
        'origin': DEST_INDUSTRIAL,
        'dest': DEST_RESIDENTIAL,
        'dest_strategy': 'random',
        'description': 'Newspaper/early morning delivery'
    },
    '24hr_store_shift': {
        'probability': 0.004,
        'departure': (0, 180),     # Midnight ± 3 hours
        'return': (480, 180),      # 8:00 AM ± 3 hours
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_RETAIL,
        'dest_strategy': 'nearest',
        'description': '24-hour store workers'
    },

    # === THROUGH TRAFFIC - EXTERNAL COMMUTERS ===
    # These are commuters from outside the simulation area who travel INTO Portland

    # Vancouver, WA commuters (I-5 North)
    'commute_vancouver_in': {
        'probability': 0.08,
        'departure': (450, 45),    # 7:30 AM ± 45 min (peak commute)
        'return': (1080, 60),      # 6:00 PM ± 60 min
        'origin': DEST_EXTERNAL_I5_NORTH,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Vancouver WA commuters to Portland jobs',
        'is_through_traffic': True,
        'base_type': 'commute_regular',  # Same motivation as local commuters
    },
    'commute_vancouver_early': {
        'probability': 0.02,
        'departure': (360, 30),    # 6:00 AM
        'return': (930, 45),       # 3:30 PM
        'origin': DEST_EXTERNAL_I5_NORTH,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Early Vancouver commuters',
        'is_through_traffic': True,
        'base_type': 'commute_early',
    },

    # Salem/South commuters (I-5 South)
    'commute_salem_in': {
        'probability': 0.04,
        'departure': (420, 45),    # 7:00 AM (leave early for longer drive)
        'return': (1050, 60),      # 5:30 PM
        'origin': DEST_EXTERNAL_I5_SOUTH,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Salem/South commuters to Portland',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },
    'commute_clackamas_in': {
        'probability': 0.03,
        'departure': (450, 45),    # 7:30 AM
        'return': (1050, 60),      # 5:30 PM
        'origin': DEST_EXTERNAL_I205_SOUTH,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Clackamas/Oregon City commuters via I-205',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },

    # East side commuters (I-84)
    'commute_east_in': {
        'probability': 0.03,
        'departure': (420, 45),    # 7:00 AM
        'return': (1050, 60),      # 5:30 PM
        'origin': DEST_EXTERNAL_I84_EAST,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Gresham/East county commuters via I-84',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },

    # West side commuters (US-26)
    'commute_west_in': {
        'probability': 0.03,
        'departure': (450, 45),    # 7:30 AM
        'return': (1080, 60),      # 6:00 PM
        'origin': DEST_EXTERNAL_US26_WEST,
        'dest': DEST_COMMERCIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Hillsboro/West commuters via US-26',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },

    # === THROUGH TRAFFIC - PASSING THROUGH ===
    # These are travelers passing completely through Portland
    # Use commute_regular as base since most pass-through is commute/business

    'through_i5_north_south': {
        'probability': 0.03,
        'departure': (480, 180),   # Throughout day, slight morning bias
        'return': (540, 180),      # ~1 hour trip through
        'origin': DEST_EXTERNAL_I5_NORTH,
        'dest': DEST_EXTERNAL_I5_SOUTH,
        'dest_strategy': 'specific',
        'description': 'Through traffic: Vancouver to Salem on I-5',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },
    'through_i5_south_north': {
        'probability': 0.03,
        'departure': (480, 180),   # Throughout day
        'return': (540, 180),
        'origin': DEST_EXTERNAL_I5_SOUTH,
        'dest': DEST_EXTERNAL_I5_NORTH,
        'dest_strategy': 'specific',
        'description': 'Through traffic: Salem to Vancouver on I-5',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },
    'through_i84_to_i5_south': {
        'probability': 0.015,
        'departure': (480, 180),
        'return': (540, 180),
        'origin': DEST_EXTERNAL_I84_EAST,
        'dest': DEST_EXTERNAL_I5_SOUTH,
        'dest_strategy': 'specific',
        'description': 'Through traffic: Hood River to Salem via I-84/I-5',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },
    'through_us26_to_i5': {
        'probability': 0.015,
        'departure': (480, 180),
        'return': (540, 180),
        'origin': DEST_EXTERNAL_US26_WEST,
        'dest': DEST_EXTERNAL_I5_SOUTH,
        'dest_strategy': 'specific',
        'description': 'Through traffic: Coast to I-5 South',
        'is_through_traffic': True,
        'base_type': 'commute_regular',
    },

    # === FREIGHT / TRUCKING ===
    # Freight stays as its own type - trucks are genuinely different
    'freight_i5_corridor': {
        'probability': 0.02,
        'departure': (300, 240),   # Early morning bias
        'return': (360, 240),
        'origin': DEST_EXTERNAL_I5_SOUTH,
        'dest': DEST_EXTERNAL_I5_NORTH,
        'dest_strategy': 'specific',
        'description': 'Freight trucks on I-5 corridor',
        'is_through_traffic': True,
        'base_type': 'delivery_driver',  # Use delivery color for freight
    },
    'freight_i84_corridor': {
        'probability': 0.01,
        'departure': (360, 180),
        'return': (420, 180),
        'origin': DEST_EXTERNAL_I84_EAST,
        'dest': DEST_INDUSTRIAL,
        'dest_strategy': 'weighted_distance',
        'description': 'Freight from east to Portland industrial areas',
        'is_through_traffic': True,
        'base_type': 'delivery_driver',
    },

    # === WEEKEND/RECREATIONAL THROUGH TRAFFIC ===
    'coast_trip': {
        'probability': 0.01,
        'departure': (540, 60),    # 9:00 AM (weekend morning)
        'return': (1080, 60),      # 6:00 PM (return evening)
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_EXTERNAL_US26_WEST,
        'dest_strategy': 'specific',
        'description': 'Portland residents heading to the coast',
        'is_through_traffic': True,
        'base_type': 'park_recreation',  # Recreational trip
    },
    'mountain_trip': {
        'probability': 0.008,
        'departure': (480, 60),    # 8:00 AM
        'return': (1020, 60),      # 5:00 PM
        'origin': DEST_RESIDENTIAL,
        'dest': DEST_EXTERNAL_US26_EAST,
        'dest_strategy': 'specific',
        'description': 'Portland residents heading to Mt Hood',
        'is_through_traffic': True,
        'base_type': 'park_recreation',
    },
}


def sample_trip_type(rng=None):
    """Sample a trip type based on probabilities."""
    if rng is None:
        rng = np.random.default_rng()

    types = list(TRIP_TYPES.keys())
    probs = [TRIP_TYPES[t]['probability'] for t in types]

    # Normalize probabilities
    total = sum(probs)
    probs = [p / total for p in probs]

    return rng.choice(types, p=probs)


def get_trip_times(trip_type, rng=None):
    """Generate departure and return times for a trip type."""
    if rng is None:
        rng = np.random.default_rng()

    info = TRIP_TYPES[trip_type]

    dep_mean, dep_std = info['departure']
    ret_mean, ret_std = info['return']

    departure = int(np.clip(rng.normal(dep_mean, dep_std), 0, 1439))
    return_time = int(np.clip(rng.normal(ret_mean, ret_std), 0, 1439))

    # Handle overnight trips (return time might be next day)
    # For now, just ensure return > departure unless it's a late night trip
    if return_time < departure and dep_mean < 1200:
        return_time = min(departure + 60, 1439)  # At least 1 hour trip

    return departure, return_time


def print_trip_summary():
    """Print summary of all trip types."""
    print("\nTrip Type Summary:")
    print("=" * 80)

    total_prob = sum(t['probability'] for t in TRIP_TYPES.values())

    for name, info in sorted(TRIP_TYPES.items(), key=lambda x: -x[1]['probability']):
        pct = info['probability'] / total_prob * 100
        dep_hr = info['departure'][0] // 60
        dep_min = info['departure'][0] % 60
        ret_hr = info['return'][0] // 60
        ret_min = info['return'][0] % 60

        print(f"{name:25s} {pct:5.1f}%  {dep_hr:2d}:{dep_min:02d} → {ret_hr:2d}:{ret_min:02d}  {info['description']}")

    print("=" * 80)
    print(f"Total probability: {total_prob:.3f} (will be normalized to 1.0)")


if __name__ == "__main__":
    print_trip_summary()
