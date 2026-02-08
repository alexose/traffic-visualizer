/**
 * UI layer for controls, stats, and agent inspection
 */

import type { App, SimulationStats, CongestionStats, ParkingStats, AgentDetails, ColorMode, RoadColorMode } from '../main';

export class UI {
  private app: App;
  private selectedAgentId: number | null = null;
  private followingAgent: boolean = false;

  // DOM elements
  private playPauseBtn: HTMLButtonElement;
  private resetBtn: HTMLButtonElement;
  private speedSlider: HTMLInputElement;
  private speedValue: HTMLElement;
  private timeDisplay: HTMLElement;
  private colorModeSelect: HTMLSelectElement;
  private roadColorModeSelect: HTMLSelectElement | null;
  private legend: HTMLElement;
  private legendContent: HTMLElement;
  private legendToggle: HTMLElement;
  private roadOpacitySlider: HTMLInputElement;
  private roadOpacityValue: HTMLElement;
  private showCorridorsCheckbox: HTMLInputElement | null;
  private corridorInfo: HTMLElement | null;

  private statActive: HTMLElement;
  private statHome: HTMLElement;
  private statWork: HTMLElement;
  private statTraveling: HTMLElement;
  private statSpeed: HTMLElement;
  private statFrustration: HTMLElement;
  private statTrips: HTMLElement;
  private statCongestion: HTMLElement | null;
  private statCongestedEdges: HTMLElement | null;
  private statGridlocked: HTMLElement | null;
  private statParked: HTMLElement | null;
  private statCruising: HTMLElement | null;
  private statAvgCruiseTime: HTMLElement | null;

  private agentPanel: HTMLElement;
  private agentIdSpan: HTMLElement;
  private agentStatus: HTMLElement;
  private agentTripType: HTMLElement;
  private agentProgress: HTMLElement;
  private agentSpeed: HTMLElement;
  private agentFrustration: HTMLElement;
  private agentDeparture: HTMLElement;
  private agentReturn: HTMLElement;
  private followAgentBtn: HTMLButtonElement;
  private closeAgentBtn: HTMLButtonElement;

  constructor(app: App) {
    this.app = app;

    // Get DOM elements
    this.playPauseBtn = document.getElementById('play-pause-btn') as HTMLButtonElement;
    this.resetBtn = document.getElementById('reset-btn') as HTMLButtonElement;
    this.speedSlider = document.getElementById('speed-slider') as HTMLInputElement;
    this.speedValue = document.getElementById('speed-value')!;
    this.timeDisplay = document.getElementById('time-display')!;
    this.colorModeSelect = document.getElementById('color-mode') as HTMLSelectElement;
    this.legend = document.getElementById('legend')!;
    this.legendContent = document.getElementById('legend-content')!;
    this.legendToggle = document.getElementById('legend-toggle')!;
    this.roadOpacitySlider = document.getElementById('road-opacity') as HTMLInputElement;
    this.roadOpacityValue = document.getElementById('road-opacity-value')!;

    this.statActive = document.getElementById('stat-active')!;
    this.statHome = document.getElementById('stat-home')!;
    this.statWork = document.getElementById('stat-work')!;
    this.statTraveling = document.getElementById('stat-traveling')!;
    this.statSpeed = document.getElementById('stat-speed')!;
    this.statFrustration = document.getElementById('stat-frustration')!;
    this.statTrips = document.getElementById('stat-trips')!;
    this.statCongestion = document.getElementById('stat-congestion');
    this.statCongestedEdges = document.getElementById('stat-congested-edges');
    this.statGridlocked = document.getElementById('stat-gridlocked');
    this.statParked = document.getElementById('stat-parked');
    this.statCruising = document.getElementById('stat-cruising');
    this.statAvgCruiseTime = document.getElementById('stat-avg-cruise-time');
    this.roadColorModeSelect = document.getElementById('road-color-mode') as HTMLSelectElement;
    this.showCorridorsCheckbox = document.getElementById('show-corridors') as HTMLInputElement;
    this.corridorInfo = document.getElementById('corridor-info');

    this.agentPanel = document.getElementById('agent-panel')!;
    this.agentIdSpan = document.getElementById('agent-id')!;
    this.agentStatus = document.getElementById('agent-status')!;
    this.agentTripType = document.getElementById('agent-trip-type')!;
    this.agentProgress = document.getElementById('agent-progress')!;
    this.agentSpeed = document.getElementById('agent-speed')!;
    this.agentFrustration = document.getElementById('agent-frustration')!;
    this.agentDeparture = document.getElementById('agent-departure')!;
    this.agentReturn = document.getElementById('agent-return')!;
    this.followAgentBtn = document.getElementById('follow-agent-btn') as HTMLButtonElement;
    this.closeAgentBtn = document.getElementById('close-agent-panel') as HTMLButtonElement;

    this.setupEventListeners();
  }

  private setupEventListeners(): void {
    // Play/Pause
    this.playPauseBtn.addEventListener('click', () => {
      const sim = this.app.getSimulation();
      if (!sim) return;

      if (sim.is_paused()) {
        sim.resume();
        this.playPauseBtn.textContent = 'Pause';
      } else {
        sim.pause();
        this.playPauseBtn.textContent = 'Play';
      }
    });

    // Reset
    this.resetBtn.addEventListener('click', () => {
      const sim = this.app.getSimulation();
      if (!sim) return;

      sim.set_time(0);
    });

    // Speed slider (logarithmic: 0-100 slider maps to 0x-100x speed)
    this.speedSlider.addEventListener('input', () => {
      this.updateSpeed();
    });

    // Color mode dropdown
    this.colorModeSelect.addEventListener('change', () => {
      const mode = this.colorModeSelect.value as ColorMode;
      this.app.setColorMode(mode);
      this.updateLegend(mode, this.app.getRoadColorMode());
    });

    // Road color mode dropdown
    if (this.roadColorModeSelect) {
      this.roadColorModeSelect.addEventListener('change', () => {
        const mode = this.roadColorModeSelect!.value as RoadColorMode;
        this.app.setRoadColorMode(mode);
        this.updateLegend(this.colorModeSelect.value as ColorMode, mode);
      });
    }

    // Initialize legend
    this.updateLegend('trip_type', 'road_type');

    // Legend toggle
    this.legendToggle.addEventListener('click', () => {
      this.legend.classList.toggle('collapsed');
    });

    // Road opacity slider
    this.roadOpacitySlider.addEventListener('input', () => {
      const opacity = parseInt(this.roadOpacitySlider.value);
      this.roadOpacityValue.textContent = `${opacity}%`;
      this.app.setRoadOpacity(opacity / 100);
    });

    // Corridor toggle
    if (this.showCorridorsCheckbox) {
      this.showCorridorsCheckbox.addEventListener('change', () => {
        const show = this.showCorridorsCheckbox!.checked;
        this.app.setShowCorridors(show);
      });
    }

    // Follow agent
    this.followAgentBtn.addEventListener('click', () => {
      this.followingAgent = !this.followingAgent;
      this.followAgentBtn.textContent = this.followingAgent ? 'Unfollow' : 'Follow';
      this.followAgentBtn.classList.toggle('active', this.followingAgent);
    });

    // Close agent panel
    this.closeAgentBtn.addEventListener('click', () => {
      this.deselectAgent();
    });
  }

  updateStats(stats: SimulationStats, congestionStats?: CongestionStats, parkingStats?: ParkingStats): void {
    // Update time display
    this.timeDisplay.textContent = this.formatTime(stats.current_time);

    // Update stats
    this.statActive.textContent = stats.active_agents.toLocaleString();
    this.statHome.textContent = stats.agents_at_home.toLocaleString();
    this.statWork.textContent = stats.agents_at_work.toLocaleString();
    this.statTraveling.textContent = stats.agents_traveling.toLocaleString();
    this.statSpeed.textContent = `${(stats.avg_speed * 3.6).toFixed(1)} km/h`;
    this.statFrustration.textContent = `${(stats.avg_frustration * 100).toFixed(1)}%`;
    this.statTrips.textContent = stats.trips_completed.toLocaleString();

    // Update congestion stats if available
    if (congestionStats) {
      if (this.statCongestion) {
        this.statCongestion.textContent = `${(congestionStats.avg_congestion * 100).toFixed(1)}%`;
      }
      if (this.statCongestedEdges) {
        this.statCongestedEdges.textContent = congestionStats.congested_edges.toLocaleString();
      }
      if (this.statGridlocked) {
        this.statGridlocked.textContent = congestionStats.gridlocked_edges.toLocaleString();
      }
    }

    // Update parking stats if available
    if (parkingStats) {
      if (this.statParked) {
        this.statParked.textContent = `${parkingStats.parked_count.toLocaleString()} / ${parkingStats.total_capacity.toLocaleString()}`;
      }
      if (this.statCruising) {
        this.statCruising.textContent = parkingStats.cruising_count.toLocaleString();
      }
      if (this.statAvgCruiseTime) {
        this.statAvgCruiseTime.textContent = `${parkingStats.avg_cruise_time.toFixed(1)} min`;
      }
    }

    // Update selected agent if following
    if (this.selectedAgentId !== null) {
      this.updateAgentPanel();
    }
  }

  selectAgent(agentId: number): void {
    this.selectedAgentId = agentId;
    this.agentPanel.classList.add('visible');
    this.updateAgentPanel();
  }

  deselectAgent(): void {
    this.selectedAgentId = null;
    this.followingAgent = false;
    this.followAgentBtn.textContent = 'Follow';
    this.followAgentBtn.classList.remove('active');
    this.agentPanel.classList.remove('visible');
  }

  private updateAgentPanel(): void {
    if (this.selectedAgentId === null) return;

    const sim = this.app.getSimulation();
    if (!sim) return;

    const details = sim.get_agent_details(this.selectedAgentId) as AgentDetails | null;
    if (!details) {
      this.deselectAgent();
      return;
    }

    this.agentIdSpan.textContent = details.id.toString();

    // Status with color coding
    this.agentStatus.textContent = details.status;
    this.agentStatus.className = '';
    if (details.status.includes('Traveling')) {
      this.agentStatus.classList.add('status-traveling');
    } else if (details.status.includes('Home')) {
      this.agentStatus.classList.add('status-home');
    } else if (details.status.includes('At ')) {
      this.agentStatus.classList.add('status-work');
    }

    // Trip type
    this.agentTripType.textContent = details.trip_type;

    // Progress
    this.agentProgress.textContent = `${(details.progress * 100).toFixed(1)}%`;

    // Speed
    this.agentSpeed.textContent = `${(details.speed * 3.6).toFixed(1)} km/h`;

    // Frustration with color coding
    const frustrationPercent = details.frustration * 100;
    this.agentFrustration.textContent = `${frustrationPercent.toFixed(1)}%`;
    this.agentFrustration.className = '';
    if (frustrationPercent < 20) {
      this.agentFrustration.classList.add('frustration-low');
    } else if (frustrationPercent < 50) {
      this.agentFrustration.classList.add('frustration-medium');
    } else {
      this.agentFrustration.classList.add('frustration-high');
    }

    // Departure/Return times
    this.agentDeparture.textContent = this.formatTime(details.departure_time);
    this.agentReturn.textContent = this.formatTime(details.return_time);

    // Follow camera if enabled
    if (this.followingAgent) {
      const camera = this.app.getCamera();
      camera.follow(details.current_lon, details.current_lat);
    }
  }

  private formatTime(minutes: number): string {
    const hours = Math.floor(minutes / 60) % 24;
    const mins = Math.floor(minutes % 60);
    const ampm = hours < 12 ? 'AM' : 'PM';
    const displayHours = hours === 0 ? 12 : hours > 12 ? hours - 12 : hours;
    return `${displayHours}:${mins.toString().padStart(2, '0')} ${ampm}`;
  }

  // Convert slider value (0-100) to speed (0x-1000x) using logarithmic scale
  private sliderToSpeed(sliderValue: number): number {
    if (sliderValue === 0) return 0;
    // Logarithmic: slider 50 → 10x, slider 100 → 1000x
    // Formula: 1000 * 10^((slider - 100) / 33.33)
    return 1000 * Math.pow(10, (sliderValue - 100) / 33.333);
  }

  private updateSpeed(): void {
    const sliderValue = parseInt(this.speedSlider.value);
    const speed = this.sliderToSpeed(sliderValue);
    this.speedValue.textContent = `${Math.round(speed)}x`;

    const sim = this.app.getSimulation();
    if (sim) {
      sim.set_speed(speed);
    }
  }

  // Called after simulation is loaded to initialize speed
  initializeSpeed(): void {
    this.updateSpeed();
  }

  private updateLegend(mode: ColorMode, roadMode?: RoadColorMode): void {
    this.legend.style.display = 'block';

    let agentLegend = '';
    let roadLegend = '';

    // Agent color legend
    if (mode === 'trip_type') {
      agentLegend = `
        <div class="legend-section">
          <div class="legend-section-title">Work</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(77, 128, 255)"></div><span class="legend-label">Commute</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(51, 89, 179)"></div><span class="legend-label">Construction</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(38, 64, 128)"></div><span class="legend-label">Shift Workers</span></div>
        </div>
        <div class="legend-section">
          <div class="legend-section-title">Healthcare</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 38, 38)"></div><span class="legend-label">Emergency</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 128, 128)"></div><span class="legend-label">Appointments</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(230, 89, 89)"></div><span class="legend-label">Healthcare Workers</span></div>
        </div>
        <div class="legend-section">
          <div class="legend-section-title">Daily Life</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 217, 51)"></div><span class="legend-label">School</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 153, 51)"></div><span class="legend-label">Shopping</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(77, 230, 102)"></div><span class="legend-label">Recreation</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(140, 89, 51)"></div><span class="legend-label">Coffee</span></div>
        </div>
        <div class="legend-section">
          <div class="legend-section-title">Entertainment</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(191, 115, 242)"></div><span class="legend-label">Dinner</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(166, 77, 217)"></div><span class="legend-label">Nightlife</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(128, 51, 179)"></div><span class="legend-label">Late Night</span></div>
        </div>
        <div class="legend-section">
          <div class="legend-section-title">Services</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(51, 230, 230)"></div><span class="legend-label">Airport</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(217, 153, 77)"></div><span class="legend-label">Delivery</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(26, 51, 153)"></div><span class="legend-label">Police</span></div>
        </div>
        <div class="legend-section">
          <div class="legend-section-title">Overnight</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(102, 77, 179)"></div><span class="legend-label">Night Shift</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(153, 128, 230)"></div><span class="legend-label">Late Uber</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(77, 51, 140)"></div><span class="legend-label">Early Morning</span></div>
        </div>
        <div class="legend-section">
          <div class="legend-section-title">Other</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(242, 230, 179)"></div><span class="legend-label">Church</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 140, 166)"></div><span class="legend-label">Social</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 153, 26)"></div><span class="legend-label">Cruising for Parking</span></div>
        </div>
        <div class="legend-section">
          <div class="legend-section-title">Parked</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(128, 128, 128)"></div><span class="legend-label">Parked Vehicle</span></div>
        </div>
      `;
    } else if (mode === 'frustration') {
      agentLegend = `
        <div class="legend-section">
          <div class="legend-section-title">Agent Frustration</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(77, 230, 102)"></div><span class="legend-label">Happy (0%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(166, 217, 77)"></div><span class="legend-label">Content (25%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 230, 51)"></div><span class="legend-label">Mild (50%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 153, 51)"></div><span class="legend-label">Annoyed (75%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(230, 77, 51)"></div><span class="legend-label">Frustrated (100%)</span></div>
        </div>
      `;
    } else if (mode === 'speed') {
      agentLegend = `
        <div class="legend-section">
          <div class="legend-section-title">Agent Speed</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(230, 51, 51)"></div><span class="legend-label">Stopped (0 km/h)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(230, 128, 51)"></div><span class="legend-label">Slow (30 km/h)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(230, 204, 51)"></div><span class="legend-label">Medium (60 km/h)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(128, 230, 51)"></div><span class="legend-label">Fast (90 km/h)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(51, 230, 77)"></div><span class="legend-label">Highway (108+ km/h)</span></div>
        </div>
      `;
    } else if (mode === 'direction') {
      agentLegend = `
        <div class="legend-section">
          <div class="legend-section-title">Agent Direction</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 128, 128)"></div><span class="legend-label">North</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 255, 128)"></div><span class="legend-label">East</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(128, 255, 128)"></div><span class="legend-label">South</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(128, 128, 255)"></div><span class="legend-label">West</span></div>
        </div>
      `;
    }

    // Road color legend
    if (roadMode === 'congestion') {
      roadLegend = `
        <div class="legend-section">
          <div class="legend-section-title">Road Congestion</div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(51, 204, 77)"></div><span class="legend-label">Free flow (0%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(230, 230, 51)"></div><span class="legend-label">Light (50%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(255, 153, 26)"></div><span class="legend-label">Moderate (80%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(230, 51, 51)"></div><span class="legend-label">Heavy (100%)</span></div>
          <div class="legend-item"><div class="legend-color" style="background: rgb(128, 0, 0)"></div><span class="legend-label">Gridlock (150%+)</span></div>
        </div>
      `;
    }

    this.legendContent.innerHTML = agentLegend + roadLegend;
  }
}
