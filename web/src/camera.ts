/**
 * Camera for map navigation (pan, zoom, coordinate transforms)
 */

export interface WorldBounds {
  minLon: number;
  maxLon: number;
  minLat: number;
  maxLat: number;
}

export class Camera {
  // Center position in world coordinates (lon, lat)
  private centerLon: number = -122.65;
  private centerLat: number = 45.52;

  // Zoom level (Mercator-style, higher = more zoomed in)
  private zoomLevel: number = 12;

  // Viewport size in pixels
  private viewportWidth: number = 800;
  private viewportHeight: number = 600;

  // Constants
  private static readonly MIN_ZOOM = 8;
  private static readonly MAX_ZOOM = 18;
  private static readonly EARTH_CIRCUMFERENCE = 40075016.686; // meters

  setViewport(width: number, height: number): void {
    this.viewportWidth = width;
    this.viewportHeight = height;
  }

  setCenter(lon: number, lat: number): void {
    this.centerLon = lon;
    this.centerLat = lat;
  }

  setZoom(level: number): void {
    this.zoomLevel = Math.max(Camera.MIN_ZOOM, Math.min(Camera.MAX_ZOOM, level));
  }

  getCenter(): [number, number] {
    return [this.centerLon, this.centerLat];
  }

  getZoom(): number {
    return this.zoomLevel;
  }

  /**
   * Pan the camera by screen pixels
   */
  pan(dx: number, dy: number): void {
    const scale = this.getMetersPerPixel();

    // Convert pixel delta to degrees
    // Approximate: 1 degree longitude ≈ 111320 * cos(lat) meters
    // 1 degree latitude ≈ 110540 meters
    const latRad = this.centerLat * Math.PI / 180;
    const metersPerDegreeLon = 111320 * Math.cos(latRad);
    const metersPerDegreeLat = 110540;

    this.centerLon -= (dx * scale) / metersPerDegreeLon;
    this.centerLat += (dy * scale) / metersPerDegreeLat;
  }

  /**
   * Zoom the camera, centered on a screen point
   */
  zoom(factor: number, screenX: number, screenY: number): void {
    // Get world position under cursor before zoom
    const [worldX, worldY] = this.screenToWorld(screenX, screenY);

    // Apply zoom
    const newZoom = this.zoomLevel + Math.log2(factor);
    this.zoomLevel = Math.max(Camera.MIN_ZOOM, Math.min(Camera.MAX_ZOOM, newZoom));

    // Get world position under cursor after zoom
    const [newWorldX, newWorldY] = this.screenToWorld(screenX, screenY);

    // Adjust center to keep cursor position fixed
    this.centerLon += worldX - newWorldX;
    this.centerLat += worldY - newWorldY;
  }

  /**
   * Convert screen coordinates to world coordinates (lon, lat)
   */
  screenToWorld(screenX: number, screenY: number): [number, number] {
    const scale = this.getMetersPerPixel();
    const latRad = this.centerLat * Math.PI / 180;
    const metersPerDegreeLon = 111320 * Math.cos(latRad);
    const metersPerDegreeLat = 110540;

    // Offset from center in pixels
    const pixelOffsetX = screenX - this.viewportWidth / 2;
    const pixelOffsetY = screenY - this.viewportHeight / 2;

    // Convert to degrees
    const lon = this.centerLon + (pixelOffsetX * scale) / metersPerDegreeLon;
    const lat = this.centerLat - (pixelOffsetY * scale) / metersPerDegreeLat;

    return [lon, lat];
  }

  /**
   * Convert world coordinates (lon, lat) to screen coordinates
   */
  worldToScreen(lon: number, lat: number): [number, number] {
    const scale = this.getMetersPerPixel();
    const latRad = this.centerLat * Math.PI / 180;
    const metersPerDegreeLon = 111320 * Math.cos(latRad);
    const metersPerDegreeLat = 110540;

    // Offset in degrees
    const degreeOffsetX = lon - this.centerLon;
    const degreeOffsetY = this.centerLat - lat;

    // Convert to meters, then pixels
    const pixelX = (degreeOffsetX * metersPerDegreeLon) / scale + this.viewportWidth / 2;
    const pixelY = (degreeOffsetY * metersPerDegreeLat) / scale + this.viewportHeight / 2;

    return [pixelX, pixelY];
  }

  /**
   * Convert screen pixels to world distance
   */
  pixelsToWorld(pixels: number): number {
    const scale = this.getMetersPerPixel();
    const latRad = this.centerLat * Math.PI / 180;
    const metersPerDegreeLon = 111320 * Math.cos(latRad);

    return (pixels * scale) / metersPerDegreeLon;
  }

  /**
   * Get the visible world bounds
   */
  getWorldBounds(): WorldBounds {
    const [minLon, maxLat] = this.screenToWorld(0, 0);
    const [maxLon, minLat] = this.screenToWorld(this.viewportWidth, this.viewportHeight);

    return { minLon, maxLon, minLat, maxLat };
  }

  /**
   * Get meters per pixel at current zoom level
   */
  getMetersPerPixel(): number {
    // Standard Web Mercator formula
    return Camera.EARTH_CIRCUMFERENCE * Math.cos(this.centerLat * Math.PI / 180) /
      Math.pow(2, this.zoomLevel + 8);
  }

  /**
   * Get the view-projection matrix for WebGL rendering
   */
  getViewProjectionMatrix(): Float32Array {
    const bounds = this.getWorldBounds();

    // Create orthographic projection matrix
    // Maps world coordinates to clip space (-1 to 1)
    const matrix = new Float32Array(16);

    const width = bounds.maxLon - bounds.minLon;
    const height = bounds.maxLat - bounds.minLat;

    // Scale
    matrix[0] = 2 / width;
    matrix[5] = 2 / height;
    matrix[10] = 1;
    matrix[15] = 1;

    // Translation (center the view)
    matrix[12] = -(bounds.minLon + bounds.maxLon) / width;
    matrix[13] = -(bounds.minLat + bounds.maxLat) / height;

    return matrix;
  }

  /**
   * Follow a world position
   */
  follow(lon: number, lat: number): void {
    this.centerLon = lon;
    this.centerLat = lat;
  }
}
