shader_type spatial;
// playthru DRAWN outline: graphite contour lines from the depth and normal buffers, blended over the frame (Forward+).
// Put it on a QuadMesh (any size) parented to the camera, extra_cull_margin large, render_priority just above any other
// full-screen post quad so it draws after it (it does not read the screen texture: it blends ink over whatever is there).
// Lines: silhouettes (depth jumps) and creases (normal changes). Slight hand wobble, pressure, overshoot-free; fades with
// distance (aerial perspective) and is softer on masked things (u_mask_tex r > 0.5, e.g. the cast).
render_mode unshaded, blend_mix, depth_draw_never, depth_test_disabled, cull_disabled, fog_disabled, shadows_disabled, skip_vertex_transform;

uniform sampler2D dr_depth : hint_depth_texture, filter_nearest;
uniform sampler2D dr_nr : hint_normal_roughness_texture, filter_nearest;
uniform sampler2D u_mask_tex : filter_nearest, hint_default_black;   // optional: r = soft-line mask (heroes)
uniform bool u_use_mask = false;
uniform vec3 u_ink = vec3(0.09, 0.09, 0.10);   // linear graphite
uniform float u_strength = 0.85;
uniform float u_width = 1.2;            // px
uniform float u_depth_k = 14.0;         // silhouette sensitivity (relative depth jump)
uniform float u_normal_k = 2.2;         // crease sensitivity
uniform float u_normal_min = 0.25;      // ignore creases below this (1 - cos)
uniform float u_far0 = 25.0;            // full lines nearer than this (m)
uniform float u_far1 = 220.0;           // lines fade to u_far_k by here
uniform float u_far_k = 0.25;
uniform float u_mask_k = 0.45;          // line strength on masked pixels
uniform float u_wobble = 0.8;           // px
uniform float u_time = 0.0;             // clock (s): the SKETCH strokes re-draw at u_sketch_fps
uniform float u_sketch_fps = 8.0;
uniform float u_sketch_jit = 2.2;      // px offset of the loose strokes
uniform float u_blank_k = 0.3;          // line strength on BLANK (faint guides)

float h21(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
float n21(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(h21(i), h21(i + vec2(1, 0)), u.x), mix(h21(i + vec2(0, 1)), h21(i + vec2(1, 1)), u.x), u.y); }

void vertex(){ POSITION = vec4(sign(VERTEX.xy), 0.0, 1.0); }   // any quad -> full screen

float lin_z(vec2 uv, mat4 ip){
  float d = texture(dr_depth, uv).r;
  if (d <= 0.0) return 1e6;   // sky
  vec4 v = ip * vec4(uv * 2.0 - 1.0, d, 1.0);
  return -v.z / v.w;
}

// f of a drawn surface from the roughness channel (drawn_rough_code); 1.0 (clean) for anything else
float f_at(vec2 uv){
  float r = texture(dr_nr, uv).w; if (r > 0.5) r = 1.0 - r; r /= (127.0 / 255.0);
  return r < 0.235 ? clamp((r - 0.03) / 0.18, 0.0, 1.0) : 1.0;
}

float edge_at(vec2 uv, float w, mat4 ip, vec2 px){
  float z = lin_z(uv, ip);
  vec3 n0 = texture(dr_nr, uv).xyz * 2.0 - 1.0;
  float de = 0.0, ne = 0.0;
  vec2 offs[4] = vec2[4](vec2(1, 0), vec2(-1, 0), vec2(0, 1), vec2(0, -1));
  for (int i = 0; i < 4; i++) {
    vec2 u2 = uv + offs[i] * px * w;
    float z2 = lin_z(u2, ip);
    de = max(de, (z2 - z) / max(z, 1e-3));                       // only the nearer side draws (lines sit on the front object)
    vec3 n2 = texture(dr_nr, u2).xyz * 2.0 - 1.0;
    ne = max(ne, (1.0 - dot(n0, n2)) * step(abs(z2 - z) / max(z, 1e-3), 0.05));
  }
  float e = max(clamp(de * u_depth_k - 0.05, 0.0, 1.0), clamp((ne - u_normal_min) * u_normal_k, 0.0, 1.0));
  if (texture(dr_depth, uv).r <= 0.0) e = 0.0;   // sky (reverse-Z: far = 0)
  return e * mix(1.0, u_far_k, smoothstep(u_far0, u_far1, z));
}

void fragment(){
  vec2 px = 1.0 / VIEWPORT_SIZE;
  vec2 fc = SCREEN_UV * VIEWPORT_SIZE;
  float f = f_at(SCREEN_UV);
  // FIXTURE: one steady line (fixed wobble)
  vec2 wob = (vec2(n21(fc * 0.045), n21(fc * 0.045 + 31.0)) - 0.5) * 2.0 * u_wobble;
  float w = u_width * (0.75 + 0.5 * n21(fc * 0.02 + 5.0));   // pressure along the line
  float e_clean = edge_at(SCREEN_UV + wob * px, w, INV_PROJECTION_MATRIX, px);
  // SKETCH: three loose construction strokes, re-drawn at u_sketch_fps (boil), offset and lighter
  float e_sk = 0.0;
  if (f < 0.999) {
    float bt = floor(u_time * u_sketch_fps);
    for (int s = 0; s < 3; s++) {
      float sd = float(s) * 7.3 + bt * 13.1;
      vec2 o = (vec2(n21(fc * 0.012 + sd), n21(fc * 0.012 + sd + 17.0)) - 0.5) * 2.0 * u_sketch_jit
             + vec2(cos(sd), sin(sd)) * u_sketch_jit * 0.6;     // each stroke slightly off the form, past the corners
      float es = edge_at(SCREEN_UV + o * px, u_width * 0.8, INV_PROJECTION_MATRIX, px);
      e_sk = 1.0 - (1.0 - e_sk) * (1.0 - es * 0.5);
    }
  }
  float e = mix(e_sk, e_clean, smoothstep(0.5, 1.0, f)) * mix(u_blank_k, 1.0, smoothstep(0.1, 0.45, f));
  if (u_use_mask) e *= mix(1.0, u_mask_k, step(0.5, texture(u_mask_tex, SCREEN_UV).r));
  e *= 0.7 + 0.3 * n21(fc * vec2(0.3, 0.05) + 9.0);             // graphite tooth
  ALBEDO = u_ink;
  ALPHA = clamp(e * u_strength, 0.0, 1.0);
}
