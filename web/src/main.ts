import { Camera } from './camera';
import { Renderer, ColorMode, RoadColorMode } from './renderer';
import { UI } from './ui/index';

// WASM module type declarations
interface SimulationStats {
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

interface CongestionStats {
  avg_congestion: number;
  congested_edges: number;
  gridlocked_edges: number;
  max_congestion: number;
  max_occupancy: number;
  active_edges: number;
  queued_vehicles: number;
}

interface ParkingStats {
  total_capacity: number;
  parked_count: number;
  cruising_count: number;
  avg_cruise_time: number;
}

interface AgentDetails {
  id: number;
  status: string;
  trip_type: string;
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

interface Simulation {
  load_network(data: Uint8Array): boolean;
  load_routes(data: Uint8Array): boolean;
  load_cells(data: Uint8Array): boolean;
  load_agents(data: Uint8Array): boolean;
  load_parking(data: Uint8Array): boolean;
  load_corridors(data: Uint8Array): boolean;
  get_corridor_entries(): Float32Array;
  get_corridor_edges(): Float32Array;
  num_corridor_entries(): number;
  tick(dt: number): void;
  get_visible_agents(minLon: number, maxLon: number, minLat: number, maxLat: number): Float32Array;
  get_parked_vehicles(minLon: number, maxLon: number, minLat: number, maxLat: number): Float32Array;
  get_cruising_agents(minLon: number, maxLon: number, minLat: number, maxLat: number): Float32Array;
  get_agent_details(id: number): AgentDetails | null;
  get_stats(): SimulationStats;
  get_congestion_stats(): CongestionStats;
  get_parking_stats(): ParkingStats;
  set_speed(multiplier: number): void;
  pause(): void;
  resume(): void;
  is_paused(): boolean;
  set_time(minutes: number): void;
  get_road_segments(): Float32Array;
  get_road_segments_with_congestion(): Float32Array;
  num_road_segments(): number;
  find_agent_at(lon: number, lat: number, radius: number): number;
}

interface SimulationConstructor {
  new(): Simulation;
}

interface WasmModule {
  Simulation: SimulationConstructor;
  default: () => Promise<unknown>;
}

class App {
  private canvas: HTMLCanvasElement;
  private camera: Camera;
  private renderer: Renderer;
  private ui: UI;
  private simulation: Simulation | null = null;
  private lastTime: number = 0;
  private lastLoggedTime: number = -1;
  private roadColorMode: RoadColorMode = 'road_type';
  private lastCongestionUpdate: number = 0;
  private congestionUpdateInterval: number = 1000; // Update congestion visualization every 1 second

  constructor() {
    this.canvas = document.getElementById('map-canvas') as HTMLCanvasElement;
    this.camera = new Camera();
    this.renderer = new Renderer(this.canvas);
    this.ui = new UI(this);

    this.setupCanvas();
    this.setupEvents();
  }

  private setupCanvas(): void {
    const resize = () => {
      const dpr = window.devicePixelRatio || 1;
      const rect = this.canvas.getBoundingClientRect();
      this.canvas.width = rect.width * dpr;
      this.canvas.height = rect.height * dpr;
      this.renderer.resize(rect.width, rect.height, dpr);
      this.camera.setViewport(rect.width, rect.height);
    };

    window.addEventListener('resize', resize);
    resize();
  }

  private setupEvents(): void {
    // Mouse pan
    let isDragging = false;
    let lastX = 0;
    let lastY = 0;

    this.canvas.addEventListener('mousedown', (e) => {
      isDragging = true;
      lastX = e.clientX;
      lastY = e.clientY;
    });

    window.addEventListener('mousemove', (e) => {
      if (!isDragging) return;

      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;

      this.camera.pan(dx, dy);
      lastX = e.clientX;
      lastY = e.clientY;
    });

    window.addEventListener('mouseup', () => {
      isDragging = false;
    });

    // Wheel zoom
    this.canvas.addEventListener('wheel', (e) => {
      e.preventDefault();
      const rect = this.canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;

      this.camera.zoom(e.deltaY > 0 ? 0.9 : 1.1, x, y);
    });

    // Click to select agent
    this.canvas.addEventListener('click', (e) => {
      if (isDragging) return;

      const rect = this.canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const y = e.clientY - rect.top;

      this.handleClick(x, y);
    });
  }

  private handleClick(screenX: number, screenY: number): void {
    if (!this.simulation) return;

    const [lon, lat] = this.camera.screenToWorld(screenX, screenY);
    const radius = this.camera.pixelsToWorld(20);

    const agentId = this.simulation.find_agent_at(lon, lat, radius);
    if (agentId >= 0) {
      this.ui.selectAgent(agentId);
    } else {
      this.ui.deselectAgent();
    }
  }

  async start(): Promise<void> {
    this.updateLoadingStatus('Loading WASM module...', 10);

    try {
      // Load WASM
      const wasm = await this.loadWasm();
      this.simulation = new wasm.Simulation();

      // Load data files
      await this.loadData();

      // Hide loading, show UI
      this.hideLoading();

      // Initialize UI with current simulation state
      this.ui.initializeSpeed();

      // Start render loop
      this.lastTime = performance.now();
      this.render();

    } catch (error) {
      console.error('Failed to start:', error);
      this.updateLoadingStatus(`Error: ${error}`, 0);
    }
  }

  private async loadWasm(): Promise<WasmModule> {
    // Try to load the WASM module
    try {
      const module = await import('./wasm/traffic_simulation.js') as WasmModule;
      await module.default();
      return module;
    } catch (e) {
      // If WASM not available, create mock simulation
      console.warn('WASM not available, using mock simulation:', e);
      return this.createMockSimulation();
    }
  }

  private createMockSimulation(): WasmModule {
    // Mock simulation for development without WASM
    class MockSimulation implements Simulation {
      load_network(): boolean { return true; }
      load_routes(): boolean { return true; }
      load_cells(): boolean { return true; }
      load_agents(): boolean { return true; }
      load_parking(): boolean { return true; }
      load_corridors(): boolean { return true; }
      get_corridor_entries(): Float32Array { return new Float32Array(0); }
      get_corridor_edges(): Float32Array { return new Float32Array(0); }
      num_corridor_entries(): number { return 0; }
      tick(): void {}
      get_visible_agents(): Float32Array { return new Float32Array(0); }
      get_parked_vehicles(): Float32Array { return new Float32Array(0); }
      get_cruising_agents(): Float32Array { return new Float32Array(0); }
      get_agent_details(): AgentDetails | null { return null; }
      get_stats(): SimulationStats {
        return {
          current_time: 480,
          active_agents: 0,
          total_agents: 0,
          agents_at_home: 0,
          agents_at_work: 0,
          agents_traveling: 0,
          avg_speed: 0,
          avg_frustration: 0,
          trips_completed: 0,
        };
      }
      get_congestion_stats(): CongestionStats {
        return {
          avg_congestion: 0,
          congested_edges: 0,
          gridlocked_edges: 0,
          max_congestion: 0,
          max_occupancy: 0,
          active_edges: 0,
          queued_vehicles: 0,
        };
      }
      get_parking_stats(): ParkingStats {
        return {
          total_capacity: 0,
          parked_count: 0,
          cruising_count: 0,
          avg_cruise_time: 0,
        };
      }
      set_speed(): void {}
      pause(): void {}
      resume(): void {}
      is_paused(): boolean { return false; }
      set_time(): void {}
      get_road_segments(): Float32Array {
        // Generate some demo road segments
        const segments: number[] = [];
        const centerLon = -122.67;
        const centerLat = 45.52;

        // Grid of roads matching demo data
        const extent = 0.05;
        const gridSize = 20;

        for (let i = 0; i < gridSize; i++) {
          for (let j = 0; j < gridSize - 1; j++) {
            const lon1 = centerLon - extent + (j / (gridSize - 1)) * extent * 2;
            const lon2 = centerLon - extent + ((j + 1) / (gridSize - 1)) * extent * 2;
            const lat = centerLat - extent + (i / (gridSize - 1)) * extent * 2;

            const roadType = i % 5 === 0 ? 1 : 3;
            segments.push(lon1, lat, lon2, lat, roadType);
          }
        }

        for (let i = 0; i < gridSize - 1; i++) {
          for (let j = 0; j < gridSize; j++) {
            const lon = centerLon - extent + (j / (gridSize - 1)) * extent * 2;
            const lat1 = centerLat - extent + (i / (gridSize - 1)) * extent * 2;
            const lat2 = centerLat - extent + ((i + 1) / (gridSize - 1)) * extent * 2;

            const roadType = j % 5 === 0 ? 1 : 3;
            segments.push(lon, lat1, lon, lat2, roadType);
          }
        }

        return new Float32Array(segments);
      }
      get_road_segments_with_congestion(): Float32Array {
        // Generate demo road segments with mock congestion
        const segments: number[] = [];
        const centerLon = -122.67;
        const centerLat = 45.52;

        const extent = 0.05;
        const gridSize = 20;

        for (let i = 0; i < gridSize; i++) {
          for (let j = 0; j < gridSize - 1; j++) {
            const lon1 = centerLon - extent + (j / (gridSize - 1)) * extent * 2;
            const lon2 = centerLon - extent + ((j + 1) / (gridSize - 1)) * extent * 2;
            const lat = centerLat - extent + (i / (gridSize - 1)) * extent * 2;

            const roadType = i % 5 === 0 ? 1 : 3;
            const congestion = Math.random() * 0.5; // Mock congestion
            segments.push(lon1, lat, lon2, lat, roadType, congestion);
          }
        }

        for (let i = 0; i < gridSize - 1; i++) {
          for (let j = 0; j < gridSize; j++) {
            const lon = centerLon - extent + (j / (gridSize - 1)) * extent * 2;
            const lat1 = centerLat - extent + (i / (gridSize - 1)) * extent * 2;
            const lat2 = centerLat - extent + ((i + 1) / (gridSize - 1)) * extent * 2;

            const roadType = j % 5 === 0 ? 1 : 3;
            const congestion = Math.random() * 0.5; // Mock congestion
            segments.push(lon, lat1, lon, lat2, roadType, congestion);
          }
        }

        return new Float32Array(segments);
      }
      num_road_segments(): number { return 760; }
      find_agent_at(): number { return -1; }
    }

    return {
      Simulation: MockSimulation as unknown as SimulationConstructor,
      default: async () => {}
    };
  }

  private async loadData(): Promise<void> {
    if (!this.simulation) return;

    const dataFiles = [
      { name: 'network', path: '/data/network.bin', loader: 'load_network' as const },
      { name: 'routes', path: '/data/routes.bin', loader: 'load_routes' as const },
      { name: 'agents', path: '/data/agents_fast.bin', loader: 'load_agents' as const },
      { name: 'parking', path: '/data/parking.bin', loader: 'load_parking' as const },
      { name: 'corridors', path: '/data/corridors.bin', loader: 'load_corridors' as const },
    ];

    for (let i = 0; i < dataFiles.length; i++) {
      const file = dataFiles[i];
      const progress = 20 + (i / dataFiles.length) * 60;

      this.updateLoadingStatus(`Loading ${file.name}...`, progress);

      try {
        const response = await fetch(file.path);
        if (response.ok) {
          const buffer = await response.arrayBuffer();
          const data = new Uint8Array(buffer);

          this.simulation[file.loader](data);
        } else {
          console.warn(`Could not load ${file.path}, using mock data`);
        }
      } catch {
        console.warn(`Could not load ${file.path}, using mock data`);
      }
    }

    // Initialize renderer with road data
    this.updateLoadingStatus('Initializing renderer...', 90);

    const roadSegments = this.simulation.get_road_segments();
    console.log('Road segments:', roadSegments.length, 'values, first 20:', roadSegments.slice(0, 20));
    this.renderer.setRoadData(roadSegments);

    // Set initial camera position (Portland downtown)
    this.camera.setCenter(-122.67, 45.52);
    this.camera.setZoom(11);  // Zoom out more to see whole area
    console.log('Camera bounds:', this.camera.getWorldBounds());

    this.updateLoadingStatus('Ready!', 100);
  }

  private updateLoadingStatus(message: string, progress: number): void {
    const statusEl = document.getElementById('loading-status');
    const progressBar = document.getElementById('loading-progress-bar');

    if (statusEl) statusEl.textContent = message;
    if (progressBar) progressBar.style.width = `${progress}%`;
  }

  private hideLoading(): void {
    const loading = document.getElementById('loading');
    const controls = document.getElementById('controls');
    const stats = document.getElementById('stats');

    if (loading) loading.style.display = 'none';
    if (controls) controls.style.display = 'block';
    if (stats) stats.style.display = 'block';
  }

  private render(): void {
    const now = performance.now();
    const dt = (now - this.lastTime) / 1000; // seconds
    this.lastTime = now;

    // Update simulation
    if (this.simulation) {
      this.simulation.tick(dt);

      // Get visible agents
      const bounds = this.camera.getWorldBounds();
      let agents = this.simulation.get_visible_agents(
        bounds.minLon, bounds.maxLon, bounds.minLat, bounds.maxLat
      );

      // LOD: limit agents based on zoom level to maintain performance
      const zoom = this.camera.getZoom();
      const maxAgents = zoom < 12 ? 2000 : zoom < 14 ? 10000 : 50000;
      if (agents.length / 6 > maxAgents) {
        // Sample every Nth agent (now 6 floats per agent)
        const step = Math.ceil(agents.length / 6 / maxAgents) * 6;
        const sampled = new Float32Array(maxAgents * 6);
        for (let i = 0, j = 0; i < agents.length && j < sampled.length; i += step, j += 6) {
          sampled[j] = agents[i];
          sampled[j+1] = agents[i+1];
          sampled[j+2] = agents[i+2];
          sampled[j+3] = agents[i+3];
          sampled[j+4] = agents[i+4];
          sampled[j+5] = agents[i+5];
        }
        agents = sampled;
      }

      // Get cruising agents and combine with regular agents
      let cruisingAgents = this.simulation.get_cruising_agents(
        bounds.minLon, bounds.maxLon, bounds.minLat, bounds.maxLat
      );

      // Combine agents and cruising agents
      if (cruisingAgents.length > 0) {
        const combined = new Float32Array(agents.length + cruisingAgents.length);
        combined.set(agents, 0);
        combined.set(cruisingAgents, agents.length);
        agents = combined;
      }

      // Update renderer with all agents
      this.renderer.setAgentData(agents);

      // Get parked vehicles and update renderer
      const parkedVehicles = this.simulation.get_parked_vehicles(
        bounds.minLon, bounds.maxLon, bounds.minLat, bounds.maxLat
      );
      this.renderer.setParkedCarData(parkedVehicles);

      // Update road congestion data periodically (when in congestion mode)
      if (this.roadColorMode === 'congestion' && now - this.lastCongestionUpdate > this.congestionUpdateInterval) {
        this.lastCongestionUpdate = now;
        const roadSegments = this.simulation.get_road_segments_with_congestion();

        // Debug: check congestion values in the data (log every ~10 seconds)
        if (Math.floor(now / 10000) !== Math.floor((now - this.congestionUpdateInterval) / 10000)) {
          let maxCongestionInData = 0;
          let congestedCount = 0;
          for (let i = 5; i < roadSegments.length; i += 6) {
            const c = roadSegments[i];
            maxCongestionInData = Math.max(maxCongestionInData, c);
            if (c > 0.5) congestedCount++;
          }
          console.log(`[Viz Debug] Road segments: ${roadSegments.length / 6}, MaxCongestion in data: ${(maxCongestionInData * 100).toFixed(0)}%, Congested segments: ${congestedCount}`);
        }

        this.renderer.setRoadDataWithCongestion(roadSegments);
      }

      // Update UI stats (including congestion and parking)
      const stats = this.simulation.get_stats();
      const congestionStats = this.simulation.get_congestion_stats();
      const parkingStats = this.simulation.get_parking_stats();
      this.ui.updateStats(stats, congestionStats, parkingStats);

      // Debug: log agent counts periodically
      if (Math.floor(stats.current_time) % 60 === 0 && Math.floor(stats.current_time) !== this.lastLoggedTime) {
        this.lastLoggedTime = Math.floor(stats.current_time);
        console.log(
          `Time: ${Math.floor(stats.current_time/60)}:00 | ` +
          `Traveling: ${stats.agents_traveling} | ` +
          `ActiveEdges: ${congestionStats.active_edges} | ` +
          `MaxOccupancy: ${congestionStats.max_occupancy} | ` +
          `MaxCongestion: ${(congestionStats.max_congestion * 100).toFixed(0)}% | ` +
          `Queued: ${congestionStats.queued_vehicles} | ` +
          `Gridlocked: ${congestionStats.gridlocked_edges}`
        );
      }
    }

    // Render
    this.renderer.render(this.camera);

    // Continue loop
    requestAnimationFrame(() => this.render());
  }

  // Public API for UI
  getSimulation(): Simulation | null {
    return this.simulation;
  }

  getCamera(): Camera {
    return this.camera;
  }

  setColorMode(mode: ColorMode): void {
    this.renderer.setColorMode(mode);
  }

  setRoadColorMode(mode: RoadColorMode): void {
    this.roadColorMode = mode;
    this.renderer.setRoadColorMode(mode);

    // Immediately update road data when switching modes
    if (this.simulation) {
      if (mode === 'congestion') {
        const roadSegments = this.simulation.get_road_segments_with_congestion();
        this.renderer.setRoadDataWithCongestion(roadSegments);
      } else {
        const roadSegments = this.simulation.get_road_segments();
        this.renderer.setRoadData(roadSegments);
      }
    }
  }

  getRoadColorMode(): RoadColorMode {
    return this.roadColorMode;
  }

  setRoadOpacity(opacity: number): void {
    this.renderer.setRoadOpacity(opacity);
  }

  setShowCorridors(show: boolean): void {
    this.renderer.setShowCorridors(show);

    // Load corridor data on first toggle if not already loaded
    if (show && this.simulation) {
      const entries = this.simulation.get_corridor_entries();
      const edges = this.simulation.get_corridor_edges();
      if (entries.length > 0) {
        this.renderer.setCorridorEntries(entries);
      }
      if (edges.length > 0) {
        this.renderer.setCorridorEdges(edges);
      }
    }
  }
}

// Start the app
const app = new App();
app.start();

export type { SimulationStats, CongestionStats, ParkingStats, AgentDetails, Simulation, ColorMode, RoadColorMode };
export { App };
