.PHONY: all data wasm web dev clean

all: data wasm web

# Data pipeline
data: data/processed/network.bin data/processed/cells.bin data/processed/agents.bin data/processed/parking.bin

data/raw/portland.osm.pbf:
	cd pipeline && python fetch_osm.py

data/raw/rlis:
	cd pipeline && python fetch_rlis.py

data/raw/census:
	cd pipeline && python fetch_census.py

data/raw/lehd:
	cd pipeline && python fetch_lehd.py

data/processed/network.bin: data/raw/portland.osm.pbf
	cd pipeline && python parse_network.py

data/processed/cells.bin: data/raw/rlis data/raw/census
	cd pipeline && python parse_parcels.py

data/processed/agents.bin: data/processed/cells.bin data/raw/lehd
	cd pipeline && python generate_population.py

data/raw/parking:
	cd pipeline && python fetch_parking.py

data/processed/parking.bin: data/raw/parking data/processed/routes.bin
	cd pipeline && python parse_parking.py

# WASM simulation
wasm:
	cd simulation && wasm-pack build --target web --out-dir ../web/src/wasm

# Web application
web: wasm
	cd web && npm install && npm run build

# Development
dev:
	cd web && npm run dev

# Clean
clean:
	rm -rf data/processed/*
	rm -rf simulation/target
	rm -rf simulation/pkg
	rm -rf web/node_modules
	rm -rf web/dist
	rm -rf web/public/wasm

# Pipeline setup
setup-pipeline:
	cd pipeline && pip install -r requirements.txt

# Quick data (smaller area for testing)
data-quick:
	cd pipeline && python fetch_osm.py --quick
	cd pipeline && python parse_network.py --quick
	cd pipeline && python generate_population.py --quick
	cd pipeline && python fetch_parking.py --quick
	cd pipeline && python parse_parking.py --quick

# Demo data (synthetic data for development without external downloads)
demo:
	cd pipeline && python generate_demo_data.py

# Full dev setup with demo data
dev-setup: demo
	cd web && npm install

# Run with demo data
dev-demo: demo
	cd web && npm install && npm run dev

# Generate agents with through-traffic support (uses generate_agents_fast.py)
# This creates more realistic traffic with external commuters from Vancouver, Salem, etc.
agents-fast: data/processed/network.bin data/processed/cells.bin data/processed/routes.bin
	cd pipeline && python generate_agents_fast.py --num-agents 150000

# Quick agents with through-traffic
agents-fast-quick: data/processed/network_quick.bin
	cd pipeline && python generate_agents_fast.py --quick --num-agents 50000

# High traffic scenario (more through-traffic for stress testing)
agents-high-traffic: data/processed/network.bin data/processed/cells.bin data/processed/routes.bin
	cd pipeline && python generate_agents_fast.py --num-agents 200000
