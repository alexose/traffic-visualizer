/**
 * WebGL2 renderer for roads and agents with color mode support
 */

import { Camera } from './camera';

// Color modes for agent rendering
export type ColorMode = 'trip_type' | 'frustration' | 'speed' | 'direction';

// Color modes for road rendering
export type RoadColorMode = 'road_type' | 'congestion' | 'lanes' | 'bottleneck';

// Simple vertex shader for corridor overlay
const CORRIDOR_VERTEX_SHADER = `#version 300 es
precision highp float;

uniform mat4 u_viewProjection;

in vec2 a_position;

void main() {
  gl_Position = u_viewProjection * vec4(a_position, 0.0, 1.0);
}
`;

// Fragment shader for corridor edges (cyan/bright color)
const CORRIDOR_EDGE_FRAGMENT_SHADER = `#version 300 es
precision highp float;

out vec4 fragColor;

void main() {
  fragColor = vec4(0.0, 1.0, 1.0, 0.8);  // Bright cyan
}
`;

// Vertex shader for corridor entry points (circles)
const CORRIDOR_POINT_VERTEX_SHADER = `#version 300 es
precision highp float;

uniform mat4 u_viewProjection;
uniform float u_pointSize;

in vec2 a_position;
in float a_corridorCode;
in float a_direction;

out float v_corridorCode;
out float v_direction;

void main() {
  gl_Position = u_viewProjection * vec4(a_position, 0.0, 1.0);
  gl_PointSize = u_pointSize;
  v_corridorCode = a_corridorCode;
  v_direction = a_direction;
}
`;

// Fragment shader for corridor entry points (colored by direction)
const CORRIDOR_POINT_FRAGMENT_SHADER = `#version 300 es
precision highp float;

in float v_corridorCode;
in float v_direction;
out vec4 fragColor;

void main() {
  // Draw as circle
  vec2 coord = gl_PointCoord - vec2(0.5);
  if (length(coord) > 0.5) discard;

  // Color by direction: 0=north (blue), 1=south (red), 2=east (green), 3=west (yellow)
  vec3 color;
  if (v_direction < 0.5) {
    color = vec3(0.2, 0.5, 1.0);  // North - blue
  } else if (v_direction < 1.5) {
    color = vec3(1.0, 0.3, 0.3);  // South - red
  } else if (v_direction < 2.5) {
    color = vec3(0.3, 1.0, 0.3);  // East - green
  } else {
    color = vec3(1.0, 1.0, 0.3);  // West - yellow
  }

  fragColor = vec4(color, 1.0);
}
`;

// Vertex shader for roads
const ROAD_VERTEX_SHADER = `#version 300 es
precision highp float;

uniform mat4 u_viewProjection;

in vec2 a_position;
in float a_roadType;
in float a_congestion;
in float a_lanes;
in float a_isBottleneck;

out float v_roadType;
out float v_congestion;
out float v_lanes;
out float v_isBottleneck;

void main() {
  gl_Position = u_viewProjection * vec4(a_position, 0.0, 1.0);
  v_roadType = a_roadType;
  v_congestion = a_congestion;
  v_lanes = a_lanes;
  v_isBottleneck = a_isBottleneck;
}
`;

// Fragment shader for roads
const ROAD_FRAGMENT_SHADER = `#version 300 es
precision highp float;

uniform float u_roadOpacity;
uniform int u_roadColorMode;  // 0=road_type, 1=congestion, 2=lanes, 3=bottleneck

in float v_roadType;
in float v_congestion;
in float v_lanes;
in float v_isBottleneck;
out vec4 fragColor;

void main() {
  vec3 color;

  if (u_roadColorMode == 1) {
    // Congestion coloring: green -> yellow -> orange -> red
    float c = clamp(v_congestion, 0.0, 1.5);

    if (c < 0.5) {
      // Green (free flow) to yellow
      color = mix(vec3(0.2, 0.8, 0.3), vec3(0.9, 0.9, 0.2), c * 2.0);
    } else if (c < 0.8) {
      // Yellow to orange
      color = mix(vec3(0.9, 0.9, 0.2), vec3(1.0, 0.6, 0.1), (c - 0.5) / 0.3);
    } else if (c < 1.0) {
      // Orange to red
      color = mix(vec3(1.0, 0.6, 0.1), vec3(0.9, 0.2, 0.2), (c - 0.8) / 0.2);
    } else {
      // Gridlock: dark red
      color = mix(vec3(0.9, 0.2, 0.2), vec3(0.5, 0.0, 0.0), min((c - 1.0) / 0.5, 1.0));
    }

    // Make roads with no traffic dimmer
    float brightness = c > 0.01 ? 1.0 : 0.3;
    color *= brightness;
  } else if (u_roadColorMode == 2) {
    // Lane count coloring: more lanes = bluer/cooler, fewer = warmer
    // 4+ lanes: Blue (high capacity)
    // 3 lanes: Green
    // 2 lanes: Yellow
    // 1 lane: Red-brown (potential bottleneck)
    float lanes = v_lanes;
    if (lanes >= 4.0) {
      color = vec3(0.2, 0.5, 1.0);       // Blue - high capacity
    } else if (lanes >= 3.0) {
      color = vec3(0.3, 0.8, 0.4);       // Green
    } else if (lanes >= 2.0) {
      color = vec3(0.9, 0.8, 0.3);       // Yellow
    } else {
      color = vec3(0.7, 0.4, 0.3);       // Red-brown - low capacity
    }
  } else if (u_roadColorMode == 3) {
    // Bottleneck highlighting
    if (v_isBottleneck > 0.5) {
      // Bottleneck: bright orange/red gradient based on congestion
      float c = clamp(v_congestion, 0.0, 1.0);
      color = mix(vec3(1.0, 0.6, 0.1), vec3(1.0, 0.2, 0.2), c);
    } else {
      // Non-bottleneck: dim gray
      color = vec3(0.3, 0.3, 0.35);
    }
  } else {
    // Color by road type (default)
    if (v_roadType < 0.5) {
      color = vec3(1.0, 0.8, 0.3);      // Highway - yellow
    } else if (v_roadType < 1.5) {
      color = vec3(0.8, 0.8, 0.8);      // Arterial - light gray
    } else if (v_roadType < 2.5) {
      color = vec3(0.5, 0.5, 0.5);      // Collector - gray
    } else {
      color = vec3(0.3, 0.3, 0.35);     // Local - dark gray
    }
  }

  fragColor = vec4(color, u_roadOpacity);
}
`;

// Vertex shader for agents (instanced)
const AGENT_VERTEX_SHADER = `#version 300 es
precision highp float;

uniform mat4 u_viewProjection;
uniform float u_agentSize;

// Instance attributes
in vec2 a_position;       // lon, lat
in float a_heading;
in float a_speed;
in float a_frustration;
in float a_tripType;

// Quad vertices
in vec2 a_vertex;

out float v_frustration;
out float v_speed;
out float v_tripType;
out float v_heading;

void main() {
  // Rotate quad by heading
  float c = cos(a_heading);
  float s = sin(a_heading);
  vec2 rotated = vec2(
    a_vertex.x * c - a_vertex.y * s,
    a_vertex.x * s + a_vertex.y * c
  );

  // Scale and offset
  vec2 worldPos = a_position + rotated * u_agentSize;

  gl_Position = u_viewProjection * vec4(worldPos, 0.0, 1.0);

  v_frustration = a_frustration;
  v_speed = a_speed;
  v_tripType = a_tripType;
  v_heading = a_heading;
}
`;

// Fragment shader for agents with color modes
const AGENT_FRAGMENT_SHADER = `#version 300 es
precision highp float;

uniform int u_colorMode;  // 0=trip_type, 1=frustration, 2=speed, 3=direction

in float v_frustration;
in float v_speed;
in float v_tripType;
in float v_heading;

out vec4 fragColor;

// Trip type colors - grouped by category with consistent hues
vec3 getTripTypeColor(float tripType) {
  // Bit 7 (0x80) is through-traffic flag - mask it off for color lookup
  int t = int(tripType) & 0x7F;

  // Work trips (0-5): Blue hue (0.6)
  if (t <= 5) {
    if (t == 0) return vec3(0.3, 0.5, 1.0);      // commute_regular - bright
    if (t == 1) return vec3(0.4, 0.6, 1.0);      // commute_early - lighter
    if (t == 2) return vec3(0.2, 0.35, 0.7);     // construction_worker - darker
    if (t == 3) return vec3(0.35, 0.5, 0.9);     // shift_worker_morning
    if (t == 4) return vec3(0.25, 0.4, 0.8);     // shift_worker_evening
    return vec3(0.15, 0.25, 0.5);                 // shift_worker_night - darkest
  }

  // Healthcare (6-8): Red hue (0.0)
  if (t <= 8) {
    if (t == 6) return vec3(1.0, 0.5, 0.5);      // healthcare_appointment - light
    if (t == 7) return vec3(0.9, 0.35, 0.35);    // healthcare_worker - medium
    return vec3(1.0, 0.15, 0.15);                 // emergency_response - bright/saturated
  }

  // Education (9-10): Yellow hue (0.15)
  if (t <= 10) {
    if (t == 9) return vec3(1.0, 0.85, 0.2);     // school_dropoff - bright
    return vec3(0.9, 0.75, 0.3);                  // school_pickup - slightly darker
  }

  // Shopping (11-12): Orange hue (0.08)
  if (t <= 12) {
    if (t == 11) return vec3(1.0, 0.6, 0.2);     // grocery_trip - bright
    return vec3(0.9, 0.5, 0.25);                  // midday_errands - slightly darker
  }

  // Recreation (13-15): Green hue (0.35)
  if (t <= 15) {
    if (t == 13) return vec3(0.3, 0.9, 0.4);     // gym_morning - bright
    if (t == 14) return vec3(0.25, 0.8, 0.35);   // gym_evening - medium
    return vec3(0.2, 0.7, 0.3);                   // park_recreation - slightly darker
  }

  // Entertainment (16-18): Purple hue (0.8)
  if (t <= 18) {
    if (t == 16) return vec3(0.75, 0.45, 0.95);  // dinner_out - light
    if (t == 17) return vec3(0.65, 0.3, 0.85);   // nightlife - medium
    return vec3(0.5, 0.2, 0.7);                   // late_night_return - darker
  }

  // Airport (19-20): Cyan hue (0.5)
  if (t <= 20) {
    if (t == 19) return vec3(0.2, 0.9, 0.9);     // airport_departure - bright
    return vec3(0.15, 0.75, 0.8);                 // airport_arrival - slightly darker
  }

  // Delivery (21-23): Orange-brown hue (0.1)
  if (t <= 23) {
    if (t == 21) return vec3(0.85, 0.6, 0.3);    // delivery_driver - light
    if (t == 22) return vec3(0.75, 0.5, 0.25);   // food_delivery_lunch - medium
    return vec3(0.65, 0.4, 0.2);                  // food_delivery_dinner - darker
  }

  // Police (24): Navy blue
  if (t == 24) return vec3(0.1, 0.2, 0.6);

  // Worship (25): Soft gold
  if (t == 25) return vec3(0.95, 0.9, 0.7);

  // Social (26): Warm pink
  if (t == 26) return vec3(1.0, 0.55, 0.65);

  // Coffee (27): Brown
  if (t == 27) return vec3(0.55, 0.35, 0.2);

  // Overnight trips (28-36): Indigo/violet hue (0.75)
  if (t <= 36) {
    if (t == 28) return vec3(0.4, 0.3, 0.7);     // overnight_trucking
    if (t == 29) return vec3(0.5, 0.4, 0.8);     // red_eye_arrival
    if (t == 30) return vec3(0.45, 0.35, 0.75);  // bar_worker_home
    if (t == 31) return vec3(0.55, 0.45, 0.85);  // night_nurse_shift
    if (t == 32) return vec3(0.5, 0.4, 0.8);     // night_nurse_start
    if (t == 33) return vec3(0.6, 0.5, 0.9);     // late_night_uber
    if (t == 34) return vec3(0.35, 0.25, 0.6);   // early_baker
    if (t == 35) return vec3(0.3, 0.2, 0.55);    // newspaper_delivery
    return vec3(0.45, 0.35, 0.7);                 // 24hr_store_shift
  }

  // Default for any unhandled types
  return vec3(0.5, 0.5, 0.5);
}

void main() {
  vec3 color;

  if (u_colorMode == 0) {
    // Trip type coloring
    color = getTripTypeColor(v_tripType);
  } else if (u_colorMode == 1) {
    // Frustration coloring (green -> yellow -> red)
    vec3 happyColor = vec3(0.3, 0.9, 0.4);
    vec3 midColor = vec3(1.0, 0.9, 0.2);
    vec3 frustratedColor = vec3(0.9, 0.3, 0.2);

    float t = clamp(v_frustration * 2.0, 0.0, 1.0);
    if (t < 0.5) {
      color = mix(happyColor, midColor, t * 2.0);
    } else {
      color = mix(midColor, frustratedColor, (t - 0.5) * 2.0);
    }
  } else if (u_colorMode == 2) {
    // Speed coloring (red = slow, green = fast)
    float speedNorm = clamp(v_speed / 30.0, 0.0, 1.0);  // 30 m/s = ~108 km/h
    vec3 slowColor = vec3(0.9, 0.2, 0.2);
    vec3 fastColor = vec3(0.2, 0.9, 0.3);
    color = mix(slowColor, fastColor, speedNorm);
  } else {
    // Direction coloring (heading to hue)
    float hue = mod(v_heading / 6.283 + 0.5, 1.0);  // normalize heading to 0-1
    // HSV to RGB conversion
    vec3 c = vec3(hue * 6.0, 1.0, 1.0);
    vec3 rgb = clamp(abs(mod(c.x + vec3(0.0, 4.0, 2.0), 6.0) - 3.0) - 1.0, 0.0, 1.0);
    color = mix(vec3(1.0), rgb, 0.8);
  }

  fragColor = vec4(color, 0.9);
}
`;

// Vertex shader for parked cars (simple points)
const PARKED_VERTEX_SHADER = `#version 300 es
precision highp float;

uniform mat4 u_viewProjection;
uniform float u_pointSize;

in vec2 a_position;

void main() {
  gl_Position = u_viewProjection * vec4(a_position, 0.0, 1.0);
  gl_PointSize = u_pointSize;
}
`;

// Fragment shader for parked cars (grey dots)
const PARKED_FRAGMENT_SHADER = `#version 300 es
precision highp float;

out vec4 fragColor;

void main() {
  // Create a circular point
  vec2 coord = gl_PointCoord - vec2(0.5);
  if (length(coord) > 0.5) discard;

  // Grey color for parked cars
  fragColor = vec4(0.5, 0.5, 0.5, 0.8);
}
`;

interface ShaderProgram {
  program: WebGLProgram;
  attributes: { [name: string]: number };
  uniforms: { [name: string]: WebGLUniformLocation };
}

export class Renderer {
  private gl: WebGL2RenderingContext;
  private colorMode: ColorMode = 'trip_type';
  private roadColorMode: RoadColorMode = 'road_type';
  private roadOpacity: number = 0.15;
  private showCorridors: boolean = false;

  // Shaders
  private roadProgram: ShaderProgram | null = null;
  private agentProgram: ShaderProgram | null = null;
  private parkedProgram: ShaderProgram | null = null;
  private corridorEdgeProgram: ShaderProgram | null = null;
  private corridorPointProgram: ShaderProgram | null = null;

  // Road buffers
  private roadVAO: WebGLVertexArrayObject | null = null;
  private roadVertexBuffer: WebGLBuffer | null = null;
  private roadVertexCount: number = 0;

  // Agent buffers (instanced rendering)
  private agentVAO: WebGLVertexArrayObject | null = null;
  private agentQuadBuffer: WebGLBuffer | null = null;
  private agentInstanceBuffer: WebGLBuffer | null = null;
  private agentCount: number = 0;

  // Parked car buffers (simple points)
  private parkedVAO: WebGLVertexArrayObject | null = null;
  private parkedBuffer: WebGLBuffer | null = null;
  private parkedCount: number = 0;

  // Corridor buffers
  private corridorEdgeVAO: WebGLVertexArrayObject | null = null;
  private corridorEdgeBuffer: WebGLBuffer | null = null;
  private corridorEdgeCount: number = 0;
  private corridorPointVAO: WebGLVertexArrayObject | null = null;
  private corridorPointBuffer: WebGLBuffer | null = null;
  private corridorPointCount: number = 0;

  constructor(canvas: HTMLCanvasElement) {
    const gl = canvas.getContext('webgl2', {
      alpha: false,
      antialias: true,
      depth: false,
      stencil: false,
    });

    if (!gl) {
      throw new Error('WebGL2 not supported');
    }

    this.gl = gl;

    this.initShaders();
    this.initBuffers();
  }

  private initShaders(): void {
    this.roadProgram = this.createProgram(ROAD_VERTEX_SHADER, ROAD_FRAGMENT_SHADER, {
      attributes: ['a_position', 'a_roadType', 'a_congestion', 'a_lanes', 'a_isBottleneck'],
      uniforms: ['u_viewProjection', 'u_roadOpacity', 'u_roadColorMode'],
    });

    this.agentProgram = this.createProgram(AGENT_VERTEX_SHADER, AGENT_FRAGMENT_SHADER, {
      attributes: ['a_position', 'a_heading', 'a_speed', 'a_frustration', 'a_tripType', 'a_vertex'],
      uniforms: ['u_viewProjection', 'u_agentSize', 'u_colorMode'],
    });

    this.parkedProgram = this.createProgram(PARKED_VERTEX_SHADER, PARKED_FRAGMENT_SHADER, {
      attributes: ['a_position'],
      uniforms: ['u_viewProjection', 'u_pointSize'],
    });

    this.corridorEdgeProgram = this.createProgram(CORRIDOR_VERTEX_SHADER, CORRIDOR_EDGE_FRAGMENT_SHADER, {
      attributes: ['a_position'],
      uniforms: ['u_viewProjection'],
    });

    this.corridorPointProgram = this.createProgram(CORRIDOR_POINT_VERTEX_SHADER, CORRIDOR_POINT_FRAGMENT_SHADER, {
      attributes: ['a_position', 'a_corridorCode', 'a_direction'],
      uniforms: ['u_viewProjection', 'u_pointSize'],
    });
  }

  private createProgram(
    vertexSource: string,
    fragmentSource: string,
    locations: { attributes: string[]; uniforms: string[] }
  ): ShaderProgram {
    const gl = this.gl;

    const vertexShader = this.compileShader(gl.VERTEX_SHADER, vertexSource);
    const fragmentShader = this.compileShader(gl.FRAGMENT_SHADER, fragmentSource);

    const program = gl.createProgram()!;
    gl.attachShader(program, vertexShader);
    gl.attachShader(program, fragmentShader);
    gl.linkProgram(program);

    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      throw new Error(`Program link error: ${gl.getProgramInfoLog(program)}`);
    }

    const attributes: { [name: string]: number } = {};
    for (const name of locations.attributes) {
      const loc = gl.getAttribLocation(program, name);
      if (loc === -1) {
        console.warn(`Attribute ${name} not found in shader`);
      }
      attributes[name] = gl.getAttribLocation(program, name);
    }

    const uniforms: { [name: string]: WebGLUniformLocation } = {};
    for (const name of locations.uniforms) {
      const loc = gl.getUniformLocation(program, name);
      if (loc) uniforms[name] = loc;
    }

    return { program, attributes, uniforms };
  }

  private compileShader(type: number, source: string): WebGLShader {
    const gl = this.gl;
    const shader = gl.createShader(type)!;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);

    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      throw new Error(`Shader compile error: ${gl.getShaderInfoLog(shader)}`);
    }

    return shader;
  }

  private initBuffers(): void {
    const gl = this.gl;

    // Road VAO
    this.roadVAO = gl.createVertexArray();
    this.roadVertexBuffer = gl.createBuffer();

    // Agent VAO with instancing
    this.agentVAO = gl.createVertexArray();
    this.agentQuadBuffer = gl.createBuffer();
    this.agentInstanceBuffer = gl.createBuffer();

    // Initialize agent quad geometry (triangle strip)
    gl.bindBuffer(gl.ARRAY_BUFFER, this.agentQuadBuffer);
    const quadVertices = new Float32Array([
      -0.5, -0.3,  // bottom left
       0.5, -0.3,  // bottom right
      -0.5,  0.3,  // top left
       0.5,  0.3,  // top right
    ]);
    gl.bufferData(gl.ARRAY_BUFFER, quadVertices, gl.STATIC_DRAW);

    // Parked car VAO (simple points)
    this.parkedVAO = gl.createVertexArray();
    this.parkedBuffer = gl.createBuffer();

    // Corridor edge VAO (lines)
    this.corridorEdgeVAO = gl.createVertexArray();
    this.corridorEdgeBuffer = gl.createBuffer();

    // Corridor entry point VAO (points)
    this.corridorPointVAO = gl.createVertexArray();
    this.corridorPointBuffer = gl.createBuffer();
  }

  setColorMode(mode: ColorMode): void {
    this.colorMode = mode;
  }

  getColorMode(): ColorMode {
    return this.colorMode;
  }

  setRoadColorMode(mode: RoadColorMode): void {
    this.roadColorMode = mode;
  }

  getRoadColorMode(): RoadColorMode {
    return this.roadColorMode;
  }

  setRoadOpacity(opacity: number): void {
    this.roadOpacity = opacity;
  }

  setShowCorridors(show: boolean): void {
    this.showCorridors = show;
  }

  getShowCorridors(): boolean {
    return this.showCorridors;
  }

  /**
   * Set corridor entry point data for rendering
   * Format: [lon, lat, corridor_code, direction, ...]
   */
  setCorridorEntries(data: Float32Array): void {
    const gl = this.gl;

    this.corridorPointCount = data.length / 4;

    if (this.corridorPointCount === 0) return;

    gl.bindVertexArray(this.corridorPointVAO);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.corridorPointBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);

    if (this.corridorPointProgram) {
      const stride = 16; // 4 floats * 4 bytes

      gl.enableVertexAttribArray(this.corridorPointProgram.attributes.a_position);
      gl.vertexAttribPointer(this.corridorPointProgram.attributes.a_position, 2, gl.FLOAT, false, stride, 0);

      gl.enableVertexAttribArray(this.corridorPointProgram.attributes.a_corridorCode);
      gl.vertexAttribPointer(this.corridorPointProgram.attributes.a_corridorCode, 1, gl.FLOAT, false, stride, 8);

      gl.enableVertexAttribArray(this.corridorPointProgram.attributes.a_direction);
      gl.vertexAttribPointer(this.corridorPointProgram.attributes.a_direction, 1, gl.FLOAT, false, stride, 12);
    }

    gl.bindVertexArray(null);
    console.log(`Set ${this.corridorPointCount} corridor entry points`);
  }

  /**
   * Set corridor edge data for rendering
   * Format: [from_lon, from_lat, to_lon, to_lat, ...]
   */
  setCorridorEdges(data: Float32Array): void {
    const gl = this.gl;

    // Convert to line vertices (2 vertices per edge)
    this.corridorEdgeCount = (data.length / 4) * 2;

    if (this.corridorEdgeCount === 0) return;

    const vertices = new Float32Array(this.corridorEdgeCount * 2);
    let vi = 0;
    for (let i = 0; i < data.length; i += 4) {
      vertices[vi++] = data[i];     // from_lon
      vertices[vi++] = data[i + 1]; // from_lat
      vertices[vi++] = data[i + 2]; // to_lon
      vertices[vi++] = data[i + 3]; // to_lat
    }

    gl.bindVertexArray(this.corridorEdgeVAO);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.corridorEdgeBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);

    if (this.corridorEdgeProgram) {
      gl.enableVertexAttribArray(this.corridorEdgeProgram.attributes.a_position);
      gl.vertexAttribPointer(this.corridorEdgeProgram.attributes.a_position, 2, gl.FLOAT, false, 0, 0);
    }

    gl.bindVertexArray(null);
    console.log(`Set ${this.corridorEdgeCount / 2} corridor edges`);
  }

  resize(width: number, height: number, dpr: number): void {
    this.gl.viewport(0, 0, width * dpr, height * dpr);
  }

  /**
   * Set road segment data (without congestion)
   * Format: [from_lon, from_lat, to_lon, to_lat, road_type, ...]
   */
  setRoadData(segments: Float32Array): void {
    console.log('setRoadData called with', segments.length, 'values');

    // Convert segments to line vertices
    // Input: [from_lon, from_lat, to_lon, to_lat, road_type, ...]
    // Output: [lon, lat, road_type, congestion, lanes, is_bottleneck, ...]
    const vertexCount = (segments.length / 5) * 2;
    const vertices = new Float32Array(vertexCount * 6);
    console.log('Creating', vertexCount, 'vertices');

    let vi = 0;
    for (let i = 0; i < segments.length; i += 5) {
      const fromLon = segments[i];
      const fromLat = segments[i + 1];
      const toLon = segments[i + 2];
      const toLat = segments[i + 3];
      const roadType = segments[i + 4];

      // Start vertex
      vertices[vi++] = fromLon;
      vertices[vi++] = fromLat;
      vertices[vi++] = roadType;
      vertices[vi++] = 0.0; // congestion placeholder
      vertices[vi++] = 1.0; // lanes placeholder
      vertices[vi++] = 0.0; // is_bottleneck placeholder

      // End vertex
      vertices[vi++] = toLon;
      vertices[vi++] = toLat;
      vertices[vi++] = roadType;
      vertices[vi++] = 0.0; // congestion placeholder
      vertices[vi++] = 1.0; // lanes placeholder
      vertices[vi++] = 0.0; // is_bottleneck placeholder
    }

    this.uploadRoadVertices(vertices, vertexCount);
  }

  /**
   * Set road segment data with congestion
   * Format: [from_lon, from_lat, to_lon, to_lat, road_type, congestion_ratio, ...]
   */
  setRoadDataWithCongestion(segments: Float32Array): void {
    // Convert segments to line vertices
    // Input: [from_lon, from_lat, to_lon, to_lat, road_type, congestion_ratio, ...]
    // Output: [lon, lat, road_type, congestion, lanes, is_bottleneck, ...]
    const vertexCount = (segments.length / 6) * 2;
    const vertices = new Float32Array(vertexCount * 6);

    let vi = 0;
    for (let i = 0; i < segments.length; i += 6) {
      const fromLon = segments[i];
      const fromLat = segments[i + 1];
      const toLon = segments[i + 2];
      const toLat = segments[i + 3];
      const roadType = segments[i + 4];
      const congestion = segments[i + 5];

      // Start vertex
      vertices[vi++] = fromLon;
      vertices[vi++] = fromLat;
      vertices[vi++] = roadType;
      vertices[vi++] = congestion;
      vertices[vi++] = 1.0; // lanes placeholder
      vertices[vi++] = 0.0; // is_bottleneck placeholder

      // End vertex
      vertices[vi++] = toLon;
      vertices[vi++] = toLat;
      vertices[vi++] = roadType;
      vertices[vi++] = congestion;
      vertices[vi++] = 1.0; // lanes placeholder
      vertices[vi++] = 0.0; // is_bottleneck placeholder
    }

    this.uploadRoadVertices(vertices, vertexCount);
  }

  /**
   * Set road segment data with full information (including lanes and bottleneck)
   * Format: [from_lon, from_lat, to_lon, to_lat, road_type, congestion_ratio, lanes, is_bottleneck, ...]
   */
  setRoadDataFull(segments: Float32Array): void {
    // Convert segments to line vertices
    // Input: [from_lon, from_lat, to_lon, to_lat, road_type, congestion_ratio, lanes, is_bottleneck, ...]
    // Output: [lon, lat, road_type, congestion, lanes, is_bottleneck, ...]
    const vertexCount = (segments.length / 8) * 2;
    const vertices = new Float32Array(vertexCount * 6);

    let vi = 0;
    for (let i = 0; i < segments.length; i += 8) {
      const fromLon = segments[i];
      const fromLat = segments[i + 1];
      const toLon = segments[i + 2];
      const toLat = segments[i + 3];
      const roadType = segments[i + 4];
      const congestion = segments[i + 5];
      const lanes = segments[i + 6];
      const isBottleneck = segments[i + 7];

      // Start vertex
      vertices[vi++] = fromLon;
      vertices[vi++] = fromLat;
      vertices[vi++] = roadType;
      vertices[vi++] = congestion;
      vertices[vi++] = lanes;
      vertices[vi++] = isBottleneck;

      // End vertex
      vertices[vi++] = toLon;
      vertices[vi++] = toLat;
      vertices[vi++] = roadType;
      vertices[vi++] = congestion;
      vertices[vi++] = lanes;
      vertices[vi++] = isBottleneck;
    }

    this.uploadRoadVertices(vertices, vertexCount);
  }

  private uploadRoadVertices(vertices: Float32Array, vertexCount: number): void {
    const gl = this.gl;

    gl.bindVertexArray(this.roadVAO);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.roadVertexBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.DYNAMIC_DRAW);

    if (this.roadProgram) {
      const stride = 24; // 6 floats * 4 bytes

      // Position (lon, lat)
      gl.enableVertexAttribArray(this.roadProgram.attributes.a_position);
      gl.vertexAttribPointer(this.roadProgram.attributes.a_position, 2, gl.FLOAT, false, stride, 0);

      // Road type
      gl.enableVertexAttribArray(this.roadProgram.attributes.a_roadType);
      gl.vertexAttribPointer(this.roadProgram.attributes.a_roadType, 1, gl.FLOAT, false, stride, 8);

      // Congestion
      if (this.roadProgram.attributes.a_congestion >= 0) {
        gl.enableVertexAttribArray(this.roadProgram.attributes.a_congestion);
        gl.vertexAttribPointer(this.roadProgram.attributes.a_congestion, 1, gl.FLOAT, false, stride, 12);
      }

      // Lanes
      if (this.roadProgram.attributes.a_lanes >= 0) {
        gl.enableVertexAttribArray(this.roadProgram.attributes.a_lanes);
        gl.vertexAttribPointer(this.roadProgram.attributes.a_lanes, 1, gl.FLOAT, false, stride, 16);
      }

      // Is Bottleneck
      if (this.roadProgram.attributes.a_isBottleneck >= 0) {
        gl.enableVertexAttribArray(this.roadProgram.attributes.a_isBottleneck);
        gl.vertexAttribPointer(this.roadProgram.attributes.a_isBottleneck, 1, gl.FLOAT, false, stride, 20);
      }
    }

    gl.bindVertexArray(null);

    this.roadVertexCount = vertexCount;
  }

  /**
   * Set parked car data for rendering
   * Format: [lon, lat, lon, lat, ...]
   */
  setParkedCarData(positions: Float32Array): void {
    const gl = this.gl;

    this.parkedCount = positions.length / 2;

    if (this.parkedCount === 0) return;

    gl.bindVertexArray(this.parkedVAO);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.parkedBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, positions, gl.DYNAMIC_DRAW);

    if (this.parkedProgram) {
      gl.enableVertexAttribArray(this.parkedProgram.attributes.a_position);
      gl.vertexAttribPointer(this.parkedProgram.attributes.a_position, 2, gl.FLOAT, false, 0, 0);
    }

    gl.bindVertexArray(null);
  }

  /**
   * Set agent data for rendering
   * Format: [lon, lat, heading, speed, frustration, trip_type, ...]
   */
  setAgentData(agents: Float32Array): void {
    const gl = this.gl;

    this.agentCount = agents.length / 6;  // Now 6 floats per agent

    if (this.agentCount === 0) return;

    gl.bindVertexArray(this.agentVAO);

    // Update instance buffer
    gl.bindBuffer(gl.ARRAY_BUFFER, this.agentInstanceBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, agents, gl.DYNAMIC_DRAW);

    if (this.agentProgram) {
      const stride = 24; // 6 floats * 4 bytes

      // Instance attributes
      gl.enableVertexAttribArray(this.agentProgram.attributes.a_position);
      gl.vertexAttribPointer(this.agentProgram.attributes.a_position, 2, gl.FLOAT, false, stride, 0);
      gl.vertexAttribDivisor(this.agentProgram.attributes.a_position, 1);

      gl.enableVertexAttribArray(this.agentProgram.attributes.a_heading);
      gl.vertexAttribPointer(this.agentProgram.attributes.a_heading, 1, gl.FLOAT, false, stride, 8);
      gl.vertexAttribDivisor(this.agentProgram.attributes.a_heading, 1);

      gl.enableVertexAttribArray(this.agentProgram.attributes.a_speed);
      gl.vertexAttribPointer(this.agentProgram.attributes.a_speed, 1, gl.FLOAT, false, stride, 12);
      gl.vertexAttribDivisor(this.agentProgram.attributes.a_speed, 1);

      gl.enableVertexAttribArray(this.agentProgram.attributes.a_frustration);
      gl.vertexAttribPointer(this.agentProgram.attributes.a_frustration, 1, gl.FLOAT, false, stride, 16);
      gl.vertexAttribDivisor(this.agentProgram.attributes.a_frustration, 1);

      gl.enableVertexAttribArray(this.agentProgram.attributes.a_tripType);
      gl.vertexAttribPointer(this.agentProgram.attributes.a_tripType, 1, gl.FLOAT, false, stride, 20);
      gl.vertexAttribDivisor(this.agentProgram.attributes.a_tripType, 1);

      // Quad vertices (not instanced)
      gl.bindBuffer(gl.ARRAY_BUFFER, this.agentQuadBuffer);
      gl.enableVertexAttribArray(this.agentProgram.attributes.a_vertex);
      gl.vertexAttribPointer(this.agentProgram.attributes.a_vertex, 2, gl.FLOAT, false, 0, 0);
      gl.vertexAttribDivisor(this.agentProgram.attributes.a_vertex, 0);
    }

    gl.bindVertexArray(null);
  }

  private frameCount = 0;

  render(camera: Camera): void {
    const gl = this.gl;

    // Clear
    gl.clearColor(0.1, 0.1, 0.15, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT);

    const viewProjection = camera.getViewProjectionMatrix();

    if (this.frameCount === 0) {
      console.log('First render - roadVertexCount:', this.roadVertexCount, 'agentCount:', this.agentCount);
      console.log('viewProjection matrix:', viewProjection);
    }
    this.frameCount++;

    // Render roads
    if (this.roadProgram && this.roadVertexCount > 0) {
      gl.useProgram(this.roadProgram.program);
      gl.uniformMatrix4fv(this.roadProgram.uniforms.u_viewProjection, false, viewProjection);
      gl.uniform1f(this.roadProgram.uniforms.u_roadOpacity, this.roadOpacity);

      // Set road color mode: 0=road_type, 1=congestion, 2=lanes, 3=bottleneck
      const roadColorModeInt = {
        'road_type': 0,
        'congestion': 1,
        'lanes': 2,
        'bottleneck': 3,
      }[this.roadColorMode] || 0;
      gl.uniform1i(this.roadProgram.uniforms.u_roadColorMode, roadColorModeInt);

      gl.bindVertexArray(this.roadVAO);

      // Enable blending for road opacity
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

      // Set line width based on zoom (thicker lines when zoomed in)
      const zoom = camera.getZoom();
      const lineWidth = Math.max(1, Math.min(3, (zoom - 10) / 2));
      gl.lineWidth(lineWidth); // Note: may not be supported on all platforms

      gl.drawArrays(gl.LINES, 0, this.roadVertexCount);

      gl.disable(gl.BLEND);

      // Check for GL errors
      const err = gl.getError();
      if (err !== gl.NO_ERROR && this.frameCount < 5) {
        console.error('WebGL error after drawing roads:', err);
      }
    } else if (this.frameCount < 5) {
      console.log('Not rendering roads:', this.roadProgram ? 'has program' : 'no program', 'vertexCount:', this.roadVertexCount);
    }

    // Render corridor overlay if enabled
    if (this.showCorridors) {
      // Render corridor edges (cyan lines)
      if (this.corridorEdgeProgram && this.corridorEdgeCount > 0) {
        gl.useProgram(this.corridorEdgeProgram.program);
        gl.uniformMatrix4fv(this.corridorEdgeProgram.uniforms.u_viewProjection, false, viewProjection);

        gl.bindVertexArray(this.corridorEdgeVAO);

        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

        // Thicker lines for corridor edges
        gl.lineWidth(2);

        gl.drawArrays(gl.LINES, 0, this.corridorEdgeCount);

        gl.disable(gl.BLEND);
      }

      // Render corridor entry points (colored circles)
      if (this.corridorPointProgram && this.corridorPointCount > 0) {
        gl.useProgram(this.corridorPointProgram.program);
        gl.uniformMatrix4fv(this.corridorPointProgram.uniforms.u_viewProjection, false, viewProjection);

        // Large point size for entry points
        const zoom = camera.getZoom();
        const pointSize = Math.max(10, Math.min(30, zoom * 2));
        gl.uniform1f(this.corridorPointProgram.uniforms.u_pointSize, pointSize);

        gl.bindVertexArray(this.corridorPointVAO);

        gl.enable(gl.BLEND);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

        gl.drawArrays(gl.POINTS, 0, this.corridorPointCount);

        gl.disable(gl.BLEND);
      }
    }

    // Render parked cars (grey dots) - render before agents so they appear behind
    if (this.parkedProgram && this.parkedCount > 0) {
      gl.useProgram(this.parkedProgram.program);
      gl.uniformMatrix4fv(this.parkedProgram.uniforms.u_viewProjection, false, viewProjection);

      // Point size based on zoom level - smaller than agents
      const zoom = camera.getZoom();
      const pointSize = zoom < 12 ? 2 : zoom < 14 ? 3 : 4;
      gl.uniform1f(this.parkedProgram.uniforms.u_pointSize, pointSize);

      gl.bindVertexArray(this.parkedVAO);

      // Enable blending for semi-transparent points
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

      gl.drawArrays(gl.POINTS, 0, this.parkedCount);

      gl.disable(gl.BLEND);
    }

    // Render agents
    if (this.agentProgram && this.agentCount > 0) {
      gl.useProgram(this.agentProgram.program);
      gl.uniformMatrix4fv(this.agentProgram.uniforms.u_viewProjection, false, viewProjection);

      // Set color mode
      const colorModeInt = {
        'trip_type': 0,
        'frustration': 1,
        'speed': 2,
        'direction': 3,
      }[this.colorMode];
      gl.uniform1i(this.agentProgram.uniforms.u_colorMode, colorModeInt);

      // Agent size based on zoom level - smaller when zoomed out
      const zoom = camera.getZoom();
      const pixelSize = zoom < 12 ? 2 : zoom < 14 ? 4 : 6;
      const agentSize = camera.pixelsToWorld(pixelSize);
      gl.uniform1f(this.agentProgram.uniforms.u_agentSize, agentSize);

      gl.bindVertexArray(this.agentVAO);

      // Enable blending for semi-transparent agents
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.agentCount);

      gl.disable(gl.BLEND);
    }

    gl.bindVertexArray(null);
  }
}
