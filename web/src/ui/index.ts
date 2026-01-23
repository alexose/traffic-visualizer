/**
 * UI layer for controls, stats, and agent inspection
 */

import type { App, SimulationStats, AgentDetails } from '../main';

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

  private statActive: HTMLElement;
  private statHome: HTMLElement;
  private statWork: HTMLElement;
  private statTraveling: HTMLElement;
  private statSpeed: HTMLElement;
  private statFrustration: HTMLElement;
  private statTrips: HTMLElement;

  private agentPanel: HTMLElement;
  private agentIdSpan: HTMLElement;
  private agentStatus: HTMLElement;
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

    this.statActive = document.getElementById('stat-active')!;
    this.statHome = document.getElementById('stat-home')!;
    this.statWork = document.getElementById('stat-work')!;
    this.statTraveling = document.getElementById('stat-traveling')!;
    this.statSpeed = document.getElementById('stat-speed')!;
    this.statFrustration = document.getElementById('stat-frustration')!;
    this.statTrips = document.getElementById('stat-trips')!;

    this.agentPanel = document.getElementById('agent-panel')!;
    this.agentIdSpan = document.getElementById('agent-id')!;
    this.agentStatus = document.getElementById('agent-status')!;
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

    // Speed slider
    this.speedSlider.addEventListener('input', () => {
      const speed = parseInt(this.speedSlider.value);
      this.speedValue.textContent = `${speed}x`;

      const sim = this.app.getSimulation();
      if (sim) {
        sim.set_speed(speed);
      }
    });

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

  updateStats(stats: SimulationStats): void {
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
    } else if (details.status.includes('Work')) {
      this.agentStatus.classList.add('status-work');
    }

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
}
