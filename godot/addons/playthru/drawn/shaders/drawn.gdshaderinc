// playthru DRAWN material core: paper grain, graphite hatching in the shadows, coloured-pencil colour, and two COMPLETION
// channels per point, driven by world-space wave events (addons/playthru/drawn/completion.gd):
//   f  FIXTURE  (graphite structure)  0 BLANK (folded flat, faint guides) -> 0.5 SKETCH (standing, loose lines, no shading)
//                                     -> 1 FIXTURE (clean line, hatching in shadow)
//   g  FUNCTION (colour and life)     0 none -> 0.5 FUNCTION (coloured pencil, paper showing; lamps work) -> 1 LIVE (full colour
//                                     and light, little paper)
// (design rule: "puzzles raise the world, music cleans the lines, dance brings colour".)
// Everything is in WORLD METRES (Godot world space) and anchored to the surface (triplanar): nothing swims on camera moves.
//
// Value at a point = max(base, every event whose front has reached it) per channel; erase events lower f only.
// Globals (register with completion.gd):
//   g_drawn_ev  sampler2D RGBAF, 128 x 3, column i = event i:
//                 row 0 (x, y, z, radius m)   row 1 (t0 s, speed m/s, target, channel 0 f / 1 g / 2 erase f)
//                 row 2 (tint rgb, ease 0 smooth / 1 spring (pop-up overshoot))
//   g_drawn_n (live events), g_drawn_t (clock s), g_drawn_base_f, g_drawn_base_g

global uniform sampler2D g_drawn_ev;
global uniform float g_drawn_n;
global uniform float g_drawn_t;
global uniform float g_drawn_base_f;
global uniform float g_drawn_base_g;

uniform sampler2D drawn_paper_tex : filter_linear_mipmap, repeat_enable;   // grey paper grain (height map, 0.5 = flat)
uniform vec3 drawn_paper_col = vec3(0.93, 0.905, 0.85);      // the sheet (linear)
uniform float drawn_paper_scale = 0.9;                       // grain tiles per metre
uniform float drawn_grain = 0.35;
uniform float drawn_hatch_m = 0.05;                          // hatch spacing at the finest level (m)
uniform float drawn_hatch_px = 5.0;                          // never closer than this on screen (coarser levels fade in)
uniform float drawn_hatch_angle = 0.75;                      // radians (a right-hander's diagonal)
uniform float drawn_shadow_floor = 0.42;                     // light on the paper BETWEEN strokes in full shadow
uniform float drawn_stroke_dark = 0.30;                      // light on a stroke (x tone)
uniform float drawn_col_cover = 0.82;                        // coloured-pencil cover at FUNCTION
uniform float drawn_col_sat = 1.15;
uniform float drawn_value_keep = 0.45;                       // how much of the material's own value shows in graphite
uniform float drawn_band = 0.45;                             // width of a front's drawn edge (m)
uniform float drawn_tint_life = 0.9;                         // a front shows its hero tint for this long (s)

float dr_hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float dr_noise(vec2 p){ vec2 i = floor(p), f = fract(p); vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(dr_hash(i), dr_hash(i + vec2(1, 0)), u.x), mix(dr_hash(i + vec2(0, 1)), dr_hash(i + vec2(1, 1)), u.x), u.y); }
float dr_lum(vec3 c){ return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
vec3 dr_tri_w(vec3 n){ vec3 w = pow(abs(n), vec3(4.0)); return w / max(w.x + w.y + w.z, 1e-4); }

// ---- completion field: returns (f, g); tint = (rgb, amount) of the freshest front band at p
vec2 drawn_fg(vec3 p, vec2 base, out vec4 tint){
  float f = max(g_drawn_base_f, base.x), g = max(g_drawn_base_g, base.y), fcap = 1e3;
  tint = vec4(0.0);
  float jit = (dr_noise(p.xz * 2.3 + p.y) - 0.5) * drawn_band;   // the drawn, broken edge of every front
  int n = int(g_drawn_n);
  for (int i = 0; i < 128; i++) {
    if (i >= n) break;
    vec4 a = texelFetch(g_drawn_ev, ivec2(i, 0), 0);
    float d = distance(p, a.xyz);
    if (d > a.w) continue;
    vec4 b = texelFetch(g_drawn_ev, ivec2(i, 1), 0);
    float sp = max(b.y, 1e-3);
    float tau = g_drawn_t - b.x - (d + jit) / sp;                    // seconds since the front passed this point
    if (tau < 0.0) continue;
    vec4 c = texelFetch(g_drawn_ev, ivec2(i, 2), 0);
    float k;
    if (c.w > 0.5) { float x = tau / 0.1; k = 1.0 - exp(-5.0 * x) * cos(5.5 * x); }   // spring: ~6% overshoot, settled in ~6 frames
    else { float x = clamp(tau / 0.12, 0.0, 1.0); k = x * x * (3.0 - 2.0 * x); }
    k *= 1.0 - smoothstep(a.w * 0.85, a.w, d);                       // soft outer rim
    float ch = b.w;
    if (ch < 0.5) f = max(f, b.z * k);
    else if (ch < 1.5) g = max(g, b.z * k);
    else fcap = min(fcap, mix(1e3, b.z, k));
    float behind = tau * sp;                                          // tint band just behind the front, while the event is fresh
    float tb = (1.0 - smoothstep(0.0, drawn_band * 1.6, behind)) * (1.0 - smoothstep(drawn_tint_life * 0.5, drawn_tint_life, g_drawn_t - b.x));
    if (dot(c.rgb, c.rgb) > 0.0 && tb > tint.a) tint = vec4(c.rgb, tb);
  }
  return vec2(min(f, fcap), g);
}

// pop-up: structure height factor from f (0 flat .. 1 standing; overshoot from spring events)
float drawn_pop(float f){ return clamp(f / 0.5, 0.015, 1.1); }

// ---- paper ---------------------------------------------------------------------------------------------------------------
float drawn_grain_at(vec3 p, vec3 n){
  vec3 w = dr_tri_w(n); vec3 q = p * drawn_paper_scale;
  float gr = texture(drawn_paper_tex, q.yz).r * w.x + texture(drawn_paper_tex, q.xz).r * w.y + texture(drawn_paper_tex, q.xy).r * w.z;
  return 1.0 + (gr - 0.5) * drawn_grain;
}

// pencil strokes on a plane: 1 on a stroke (spacing s m, angle a, relative width wd, footprint fp m/px)
float dr_lines(vec2 uv, float s, float a, float wd, float fp, float seed){
  vec2 r = vec2(cos(a) * uv.x + sin(a) * uv.y, -sin(a) * uv.x + cos(a) * uv.y) / s;
  float row = floor(r.x);
  r.x += (dr_noise(vec2(r.y * 0.35, row * 1.7 + seed)) - 0.5) * 0.35;         // hand wobble
  float seg = floor(r.y * 0.22 + dr_hash(vec2(row, seed)) * 7.0);               // strokes have ends
  float on = step(0.18, dr_hash(vec2(row * 0.37 + seg, seed + 3.1)));
  float pr = 0.65 + 0.35 * dr_noise(vec2(r.y * 1.3, row + seed));              // pressure
  float d = abs(fract(r.x) - 0.5) * 2.0;
  float aa = clamp(fp / s * 2.0, 0.02, 1.0);
  return on * pr * (1.0 - smoothstep(wd - aa, wd + aa, 1.0 - d));
}

// hatching on one projection plane uv (three layers by darkness)
float dr_hatch_plane(vec2 uv, float s, float t1, float t2, float t3, float fp){
  float a = dr_lines(uv, s, drawn_hatch_angle, 0.20 + 0.25 * t1, fp, 1.0) * t1;
  a = max(a, dr_lines(uv, s * 0.9, drawn_hatch_angle - 1.25, 0.18 + 0.2 * t2, fp, 2.0) * t2);
  return max(a, dr_lines(uv * 1.07, s * 0.8, drawn_hatch_angle + 0.6, 0.18, fp, 3.0) * t3);
}

// hatching (0 paper .. 1 graphite) for light value tone; triplanar, level of detail by footprint fp
float drawn_hatch(vec3 p, vec3 n, float tone, float fp){
  float lv = max(log2(max(fp * drawn_hatch_px / drawn_hatch_m, 1e-4)), 0.0);
  float l0 = floor(lv), fl = lv - l0;
  vec3 w = dr_tri_w(n); float h = 0.0;
  float t1 = 1.0 - smoothstep(0.30, 0.62, tone), t2 = 1.0 - smoothstep(0.12, 0.34, tone), t3 = 1.0 - smoothstep(0.0, 0.12, tone);
  for (int lvl = 0; lvl < 2; lvl++) {
    float wl = lvl == 0 ? 1.0 - fl : fl;
    if (wl < 0.01) continue;
    float s = drawn_hatch_m * exp2(l0 + float(lvl));
    float hx = w.x > 0.02 ? dr_hatch_plane(p.yz, s, t1, t2, t3, fp) : 0.0;
    float hy = w.y > 0.02 ? dr_hatch_plane(p.xz, s, t1, t2, t3, fp) : 0.0;
    float hz = w.z > 0.02 ? dr_hatch_plane(p.xy, s, t1, t2, t3, fp) : 0.0;
    h += wl * (hx * w.x + hy * w.y + hz * w.z);
  }
  return clamp(h, 0.0, 1.0);
}

float dr_tooth(vec2 uv){ vec2 r = vec2(0.82 * uv.x + 0.57 * uv.y, -0.57 * uv.x + 0.82 * uv.y);
  return dr_noise(vec2(r.x * 2.5, r.y * 0.25)) * 0.6 + dr_noise(r * vec2(9.0, 0.8)) * 0.4; }

// coloured-pencil cover (0 paper .. 1 pigment) for amount amt in [0, 1]
float drawn_pencil_cover(vec3 p, vec3 n, float amt, float fp){
  if (amt <= 0.0) return 0.0;
  vec3 w = dr_tri_w(n); float s = max(0.035, fp * 4.0);
  float c = dr_tooth(p.yz / s) * w.x + dr_tooth(p.xz / s) * w.y + dr_tooth(p.xy / s) * w.z;
  return smoothstep(1.0 - amt - 0.08, 1.0 - amt + 0.08, c);
}

// ---- surface: albedo for (f, g) of a material colour col ------------------------------------------------------------------
vec3 drawn_albedo(vec3 col, vec3 p, vec3 n, vec2 fg, float fp){
  float gr = drawn_grain_at(p, n);
  vec3 paper = drawn_paper_col * gr;
  float L = dr_lum(col);
  vec3 grey = mix(paper, paper * mix(1.0, clamp(L / 0.55, 0.25, 1.0), drawn_value_keep), smoothstep(0.35, 0.9, fg.x));
  float colw = smoothstep(0.0, 0.5, fg.y), live = smoothstep(0.5, 1.0, fg.y);
  vec3 cp = max(mix(vec3(L), col, drawn_col_sat + 0.15 * live), 0.0) * gr;
  float cov = drawn_pencil_cover(p, n, mix(drawn_col_cover * colw, 1.0, live * 0.85), fp);
  return mix(grey, cp, cov);
}

// ---- light: value for one light (in light(): DIFFUSE_LIGHT += LIGHT_COLOR / PI * drawn_light(...)) -------------------------
// SKETCH: flat; FIXTURE: hatching where the light falls off (paper between strokes keeps drawn_shadow_floor); LIVE: fuller response
float drawn_light(float ndl, float att, vec3 p, vec3 n, vec2 fg, float fp){
  float tone = clamp(ndl, 0.0, 1.0) * att;
  float live = smoothstep(0.5, 1.0, fg.y);
  float hm = smoothstep(0.6, 1.0, fg.x);
  float h = hm > 0.001 ? drawn_hatch(p, n, tone, fp) * hm * (1.0 - 0.6 * live) : 0.0;
  float flat_v = mix(0.72, 1.0, tone);
  float gap = mix(max(tone, drawn_shadow_floor), tone * 0.85 + 0.15, live);
  return mix(flat_v, mix(gap, tone * drawn_stroke_dark, h), hm);
}

// encode f for the outline pass in ROUGHNESS (drawn_outline decodes values < 0.235 as drawn surfaces)
float drawn_rough_code(float f){ return 0.03 + 0.18 * clamp(f, 0.0, 1.0); }
