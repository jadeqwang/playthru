shader_type sky;
// playthru DRAWN sky: an equirectangular HDRI (e.g. a Poly Haven "_puresky", CC0) drawn in coloured pencil on paper.
// Radiance (ambient + reflections) uses the plain HDRI; the visible sky is pigment strokes over the sheet: saturated sky gets
// full pencil cover, white clouds stay paper, grey cloud undersides get a light graphite hatch.
// u_yaw rotates the HDRI about +Y (radians) so its sun sits where the scene's key light comes from.
uniform sampler2D u_hdri : filter_linear, repeat_enable;
uniform float u_yaw = 0.0;
uniform float u_gain = 1.0;            // visible sky gain
uniform float u_rad_gain = 1.0;        // radiance gain
uniform float u_clamp = 6.0;           // radiance clamp (the key light is a real light; keep the HDRI sun out of the ambient)
uniform vec3 u_paper = vec3(0.93, 0.905, 0.85);
uniform float u_paper_lum = 1.0;       // paper brightness in scene-linear units (match lit paper on the ground)
uniform float u_cover = 0.9;           // pencil cover on saturated sky
uniform float u_complete = 1.0;        // 0 = blank sheet with a faint horizon line, 1 = coloured sky
uniform float u_stroke_scale = 90.0;   // strokes per radian
uniform vec3 u_tint = vec3(1.0);       // colour-script tint on the visible sky
uniform float u_sat = 1.0;
uniform float u_horizon_lift = 0.0;    // haze toward the horizon (mix to paper)

float h21(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
float n21(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(h21(i), h21(i + vec2(1, 0)), u.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), u.x), u.y); }

vec3 hdri(vec3 d){
  float c = cos(u_yaw), s = sin(u_yaw);
  vec3 r = vec3(c * d.x + s * d.z, d.y, -s * d.x + c * d.z);
  vec2 uv = vec2(atan(r.x, -r.z) / (2.0 * PI) + 0.5, acos(clamp(r.y, -1.0, 1.0)) / PI);
  return max(texture(u_hdri, uv).rgb, 0.0);
}

void sky(){
  vec3 d = normalize(EYEDIR);
  vec3 c = hdri(vec3(d.x, max(d.y, 0.002), d.z));
  if (AT_CUBEMAP_PASS) { COLOR = min(c, vec3(u_clamp)) * u_rad_gain; }
  else {
    c *= u_gain * u_tint;
    float L = dot(c, vec3(0.2126, 0.7152, 0.0722));
    c = max(vec3(L) + (c - vec3(L)) * u_sat, 0.0);
    float mx = max(c.r, max(c.g, c.b)), mn = min(c.r, min(c.g, c.b));
    float sat = (mx - mn) / max(mx, 1e-4);
    // strokes in sky-anchored angles (azimuth, elevation): they do not swim when the camera pans
    float az = atan(d.x, -d.z), el = asin(clamp(d.y, -1.0, 1.0));
    vec2 q = vec2(az * cos(el), el) * u_stroke_scale;
    vec2 r = vec2(0.8 * q.x + 0.6 * q.y, -0.6 * q.x + 0.8 * q.y);
    float tooth = n21(vec2(r.x * 2.2, r.y * 0.22)) * 0.6 + n21(r * vec2(8.0, 0.7)) * 0.4;
    float amt = u_cover * smoothstep(0.08, 0.35, sat) * u_complete;
    float cov = smoothstep(1.0 - amt - 0.08, 1.0 - amt + 0.08, tooth);
    vec3 paper = u_paper * u_paper_lum * (0.97 + 0.06 * n21(q * 3.0));
    vec3 pig = c * mix(0.95, 1.05, n21(r * 1.7));
    vec3 col = mix(paper, pig, cov);
    // grey cloud undersides: light graphite (where the sky is dark-ish and unsaturated)
    float grey = (1.0 - smoothstep(0.08, 0.25, sat)) * (1.0 - smoothstep(0.5, 1.1, L / max(u_paper_lum, 1e-3)));
    float hl = step(0.55, fract(r.x * 0.9 + n21(r * 0.3) * 0.5)) * grey * 0.35 * u_complete;
    col *= 1.0 - hl;
    col = mix(col, paper, u_horizon_lift * (1.0 - smoothstep(0.0, 0.18, d.y)));
    col = mix(paper, col, smoothstep(0.0, 0.3, u_complete));
    COLOR = col;
  }
}
