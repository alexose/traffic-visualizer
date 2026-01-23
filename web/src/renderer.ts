/**
 * WebGL2 renderer for roads and agents
 */

import { Camera } from './camera';

// Vertex shader for roads
const ROAD_VERTEX_SHADER = `#version 300 es
precision highp float;

uniform mat4 u_viewProjection;

in vec2 a_position;
in float a_roadType;

out float v_roadType;

void main() {
  gl_Position = u_viewProjection * vec4(a_position, 0.0, 1.0);
  v_roadType = a_roadType;
}
`;

// Fragment shader for roads
const ROAD_FRAGMENT_SHADER = `#version 300 es
precision highp float;

in float v_roadType;
out vec4 fragColor;

void main() {
  // Color by road type
  vec3 color;
  if (v_roadType < 0.5) {
    color = vec3(1.0, 0.8, 0.3);      // Highway - yellow
  } else if (v_roadType < 1.5) {
    color = vec3(0.8, 0.8, 0.8);      // Arterial - light gray
  } else if (v_roadType < 2.5) {
    color = vec3(0.5, 0.5, 0.5);      // Collector - gray
  } else {
    color = vec3(0.3, 0.3, 0.35);     // Local - dark gray
  }

  fragColor = vec4(color, 1.0);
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

// Quad vertices
in vec2 a_vertex;

out float v_frustration;
out float v_speed;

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
}
`;

// Fragment shader for agents
const AGENT_FRAGMENT_SHADER = `#version 300 es
precision highp float;

in float v_frustration;
in float v_speed;

out vec4 fragColor;

void main() {
  // Color gradient from green (happy) to red (frustrated)
  vec3 happyColor = vec3(0.3, 0.9, 0.4);
  vec3 frustratedColor = vec3(0.9, 0.3, 0.2);

  float t = clamp(v_frustration * 2.0, 0.0, 1.0);
  vec3 color = mix(happyColor, frustratedColor, t);

  // Brighten if moving fast
  color += vec3(0.1) * clamp(v_speed / 30.0, 0.0, 1.0);

  fragColor = vec4(color, 0.9);
}
`;

interface ShaderProgram {
  program: WebGLProgram;
  attributes: { [name: string]: number };
  uniforms: { [name: string]: WebGLUniformLocation };
}

export class Renderer {
  private gl: WebGL2RenderingContext;

  // Shaders
  private roadProgram: ShaderProgram | null = null;
  private agentProgram: ShaderProgram | null = null;

  // Road buffers
  private roadVAO: WebGLVertexArrayObject | null = null;
  private roadVertexBuffer: WebGLBuffer | null = null;
  private roadVertexCount: number = 0;

  // Agent buffers (instanced rendering)
  private agentVAO: WebGLVertexArrayObject | null = null;
  private agentQuadBuffer: WebGLBuffer | null = null;
  private agentInstanceBuffer: WebGLBuffer | null = null;
  private agentCount: number = 0;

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
      attributes: ['a_position', 'a_roadType'],
      uniforms: ['u_viewProjection'],
    });

    this.agentProgram = this.createProgram(AGENT_VERTEX_SHADER, AGENT_FRAGMENT_SHADER, {
      attributes: ['a_position', 'a_heading', 'a_speed', 'a_frustration', 'a_vertex'],
      uniforms: ['u_viewProjection', 'u_agentSize'],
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
  }

  resize(width: number, height: number, dpr: number): void {
    this.gl.viewport(0, 0, width * dpr, height * dpr);
  }

  /**
   * Set road segment data
   * Format: [from_lon, from_lat, to_lon, to_lat, road_type, ...]
   */
  setRoadData(segments: Float32Array): void {
    const gl = this.gl;

    console.log('setRoadData called with', segments.length, 'values');

    // Convert segments to line vertices
    // Input: [from_lon, from_lat, to_lon, to_lat, road_type, ...]
    // Output: [lon, lat, road_type, lon, lat, road_type, ...]
    const vertexCount = (segments.length / 5) * 2;
    const vertices = new Float32Array(vertexCount * 3);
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

      // End vertex
      vertices[vi++] = toLon;
      vertices[vi++] = toLat;
      vertices[vi++] = roadType;
    }

    gl.bindVertexArray(this.roadVAO);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.roadVertexBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);

    if (this.roadProgram) {
      // Position
      gl.enableVertexAttribArray(this.roadProgram.attributes.a_position);
      gl.vertexAttribPointer(this.roadProgram.attributes.a_position, 2, gl.FLOAT, false, 12, 0);

      // Road type
      gl.enableVertexAttribArray(this.roadProgram.attributes.a_roadType);
      gl.vertexAttribPointer(this.roadProgram.attributes.a_roadType, 1, gl.FLOAT, false, 12, 8);
    }

    gl.bindVertexArray(null);

    this.roadVertexCount = vertexCount;
  }

  /**
   * Set agent data for rendering
   * Format: [lon, lat, heading, speed, frustration, ...]
   */
  setAgentData(agents: Float32Array): void {
    const gl = this.gl;

    this.agentCount = agents.length / 5;

    if (this.agentCount === 0) return;

    gl.bindVertexArray(this.agentVAO);

    // Update instance buffer
    gl.bindBuffer(gl.ARRAY_BUFFER, this.agentInstanceBuffer);
    gl.bufferData(gl.ARRAY_BUFFER, agents, gl.DYNAMIC_DRAW);

    if (this.agentProgram) {
      const stride = 20; // 5 floats * 4 bytes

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

      gl.bindVertexArray(this.roadVAO);

      // Set line width based on zoom (thicker lines when zoomed in)
      const zoom = camera.getZoom();
      const lineWidth = Math.max(1, Math.min(3, (zoom - 10) / 2));
      gl.lineWidth(lineWidth); // Note: may not be supported on all platforms

      gl.drawArrays(gl.LINES, 0, this.roadVertexCount);

      // Check for GL errors
      const err = gl.getError();
      if (err !== gl.NO_ERROR && this.frameCount < 5) {
        console.error('WebGL error after drawing roads:', err);
      }
    } else if (this.frameCount < 5) {
      console.log('Not rendering roads:', this.roadProgram ? 'has program' : 'no program', 'vertexCount:', this.roadVertexCount);
    }

    // Render agents
    if (this.agentProgram && this.agentCount > 0) {
      gl.useProgram(this.agentProgram.program);
      gl.uniformMatrix4fv(this.agentProgram.uniforms.u_viewProjection, false, viewProjection);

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
