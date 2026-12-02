shader_type spatial;
render_mode unshaded, depth_test_disabled, depth_draw_never, cull_disabled, skip_vertex_transform, fog_disabled, shadows_disabled;
// playthru look, in-3D post pass, DIORAMA variant (preset "post3d_shader": "res://addons/playthru/look/shaders/post3d_diorama.gdshader"):
// everything post3d.gdshader does (same uniform names) with a tilt-shift depth of field (64-tap gather, CoC from view depth +
// a screen band around a focus row, HDR emissives above dof_protect_l kept sharp), then a "grade + volume" stage: re-tint of
// low-saturation surfaces toward a warm base, a TWO-COLOUR grade (chroma aligned with colour A or B is kept, everything else is
// desaturated and pulled toward the nearer of the two; very saturated accents and HDR emissives protected; mask texture b channel
// = pixels to leave as painted), a key / fill split tone, a ray-marched height fog (40 jittered steps, ambient from the sky +
// forward-scattered sun) and anamorphic streaks on the brightest pixels. Optional sun-shaft shadow: a texture holding linear
// light-space depth (r) + a matrix world -> (u, v, depth). All distances in PRESET UNITS.
// Every distance parameter is in PRESET UNITS: world distance in Godot units * unit_scale (voxel_v1 was matched at 44.375).
#include "sky_common.gdshaderinc"
uniform sampler2D screen_tex : hint_screen_texture, filter_linear_mipmap, repeat_disable;
uniform sampler2D depth_tex : hint_depth_texture, filter_nearest, repeat_disable;
uniform float unit_scale = 1.0;
uniform bool enabled = true;
// depth of field
uniform float dof = 0.0;              // CoC gain: radius_px = clamp(dof * |z - focus| / z, 0, 1) * dof_max_px
uniform float dof_focus = 216.0;      // focus distance (preset units)
uniform float dof_max_px = 10.0;
// GTAO
uniform float ao = 0.0;               // blend intensity (0 = off)
uniform float ao_radius = 7.0;        // preset units
uniform float ao_distance_exp = 1.6;
uniform float ao_thickness = 4.0;     // preset units
uniform float ao_scale = 1.25;        // pow(ao, scale)
uniform bool ao_mask_skip = false;    // true: pair_mask g in (0.3, 0.9) marks surfaces left out of the AO (no AO on them, not occluders either; e.g. dense grass)
uniform float ao_falloff = 1.0;
uniform float noise_seed = 0.0;       // PlaythruLook varies it per sub-frame so motion-blur sub-frames average the AO noise
// atmosphere
uniform float atmos = 0.0;            // blend (0 = off)
uniform float atmos_dist_offset = 650.0;
uniform float atmos_density = 0.00035;
uniform float atmos_height_falloff = 0.004;
uniform float atmos_base_y = -200.0;  // fog reference height (preset units)
// god rays
uniform float rays = 0.0;             // strength (0 = off)
uniform vec3 rays_tint = vec3(1.6, 1.25, 1.0);
uniform float rays_decay = 0.975;

// tilt-shift band (0 = plain DOF) and emissive protection
uniform float dof_tilt = 0.0;         // CoC added at rows far from dof_tilt_y: dof_tilt * smoothstep(0.10, 0.45, |row - dof_tilt_y|)
uniform float dof_tilt_y = 0.5;       // band centre, 0 = bottom of the frame, 1 = top (project the focus point)
uniform float dof_protect_l = 1e9;    // HDR luminance above which pixels stay sharp
// grade + volume stage
uniform bool grade_on = false;
uniform float warm = 0.45;            // re-tint of low-saturation surfaces toward warm_base * luminance
uniform vec3 warm_base = vec3(1.5, 0.9, 0.52);
uniform float water_y = -200.0;       // surfaces below water_y + 2..12 are not re-tinted (fog base height too)
uniform float split = 0.22;           // key / fill split tone
uniform vec3 split_key = vec3(1.06, 1.01, 0.90);
uniform vec3 split_fill = vec3(0.90, 0.96, 1.10);
uniform float pair_amt = 0.0;         // two-colour grade strength (0 = off)
uniform vec3 pair_a = vec3(0.871, 0.624, 0.323);   // linear
uniform vec3 pair_b = vec3(0.254, 0.212, 0.479);
uniform float pair_protect_l = 2.0;
uniform float pair_protect_sat = 2.2; // chroma / luma above which a colour is an accent and kept
uniform float sky_gain = 1.0;
uniform sampler2D pair_mask : filter_nearest, repeat_disable;   // b = 1: leave as painted (e.g. the cast); bind the look's mask
uniform float fog_dens = 0.0;         // height fog (0 = off): density at the base, falloff per unit, + a constant haze
uniform float fog_fall = 0.011;
uniform float fog_haze = 0.000016;
uniform float fog_start = 500.0;      // fog fades in from 0.5x to 3x this distance
uniform float fog_max = 2600.0;       // ray-march length
uniform vec3 fog_color = vec3(0.95, 0.88, 0.82);
uniform float fog_ambient = 0.55;
uniform vec3 fog_sun = vec3(2.2, 1.54, 0.88);
uniform float fog_shaft = 0.5;
uniform float fog_shadow_on = 0.0;
uniform mat4 fog_shadow_m = mat4(1.0);
uniform sampler2D fog_shadow_tex : filter_nearest, repeat_disable;
uniform float fog_shadow_bias = 2.4;
uniform float streak = 0.0;           // anamorphic streaks (0 = off) on HDR luminance above streak_threshold
uniform float streak_threshold = 3.2;

vec3 vpos(vec2 uv, float d, mat4 ip){ vec4 v = ip * vec4(uv * 2.0 - 1.0, d, 1.0); return v.xyz / v.w; }
float gtao(vec2 uv, float depth, mat4 ip, mat4 pm, vec2 res, vec2 fc){
  vec3 viewPos = vpos(uv, depth, ip);
  vec2 px = 1.0 / res;
  float c0 = depth;
  float l1 = texture(depth_tex, uv - vec2(px.x, 0)).x, l2 = texture(depth_tex, uv - vec2(2.0 * px.x, 0)).x;
  float r1 = texture(depth_tex, uv + vec2(px.x, 0)).x, r2 = texture(depth_tex, uv + vec2(2.0 * px.x, 0)).x;
  float b1 = texture(depth_tex, uv - vec2(0, px.y)).x, b2 = texture(depth_tex, uv - vec2(0, 2.0 * px.y)).x;
  float t1 = texture(depth_tex, uv + vec2(0, px.y)).x, t2 = texture(depth_tex, uv + vec2(0, 2.0 * px.y)).x;
  float dl = abs((2.0 * l1 - l2) - c0), dr = abs((2.0 * r1 - r2) - c0), db = abs((2.0 * b1 - b2) - c0), dt = abs((2.0 * t1 - t2) - c0);
  vec3 dpdx = (dl < dr) ? viewPos - vpos(uv - vec2(px.x, 0), l1, ip) : -viewPos + vpos(uv + vec2(px.x, 0), r1, ip);
  vec3 dpdy = (db < dt) ? viewPos - vpos(uv - vec2(0, px.y), b1, ip) : -viewPos + vpos(uv + vec2(0, px.y), t1, ip);
  vec3 viewNormal = normalize(cross(dpdx, dpdy));
  if (dot(viewNormal, viewPos) > 0.0) viewNormal = -viewNormal;
  float radius = ao_radius / unit_scale, thickness = ao_thickness / unit_scale;
  float nz = fract(52.9829189 * fract(dot(fc + noise_seed * vec2(17.0, 31.0), vec2(0.06711056, 0.00583715))));
  float nw = fract(nz * 7.31 + noise_seed * 0.618);
  float a0 = nz * 6.2831853; vec3 tangent = normalize(vec3(cos(a0), sin(a0), 0.0)); vec3 bitangent = vec3(-tangent.y, tangent.x, 0.0);
  mat3 K = mat3(tangent, bitangent, vec3(0.0, 0.0, 1.0));
  const int DIRS = 3; const int STEPS = 6;
  float acc = 0.0;
  for (int i = 0; i < DIRS; ++i) {
    float angle = float(i) / float(DIRS) * PI;
    vec4 sd = vec4(cos(angle), sin(angle), 0.0, 0.5 + 0.5 * nw); sd.xyz = normalize(K * sd.xyz);
    vec3 viewDir = normalize(-viewPos);
    vec3 sliceB = normalize(cross(sd.xyz, viewDir)); vec3 sliceT = cross(sliceB, viewDir);
    vec3 nIn = normalize(viewNormal - sliceB * dot(viewNormal, sliceB)); vec3 tN = cross(nIn, sliceB);
    vec2 cosH = vec2(dot(viewDir, tN), dot(viewDir, -tN));
    for (int j = 0; j < STEPS; ++j) {
      vec3 off = sd.xyz * radius * sd.w * pow(float(j + 1) / float(STEPS), ao_distance_exp);
      for (int s = 0; s < 2; s++) {
        vec3 sp = viewPos + (s == 0 ? off : -off);
        vec4 cp = pm * vec4(sp, 1.0); vec2 suv = cp.xy / cp.w * 0.5 + 0.5;
        if (ao_mask_skip) { float smg = texture(pair_mask, suv).g; if (smg > 0.3 && smg < 0.9) continue; }
        float sdp = texture(depth_tex, suv).x; vec3 svp = vpos(suv, sdp, ip); vec3 dlt = svp - viewPos;
        if (abs(dlt.z) < thickness) { float ch = dot(viewDir, normalize(dlt));
          if (s == 0) cosH.x += max(0.0, (ch - cosH.x) * mix(1.0, 2.0 / float(j + 2), ao_falloff));
          else cosH.y += max(0.0, (ch - cosH.y) * mix(1.0, 2.0 / float(j + 2), ao_falloff)); }
      }
    }
    cosH = clamp(cosH, -1.0, 1.0); vec2 sinH = sqrt(max(1.0 - cosH * cosH, 0.0));
    float nx = dot(nIn, sliceT), ny = dot(nIn, viewDir);
    float nxb = 0.5 * (acos(cosH.y) - acos(cosH.x) + sinH.x * cosH.x - sinH.y * cosH.y);
    float nyb = 0.5 * (2.0 - cosH.x * cosH.x - cosH.y * cosH.y);
    acc += nx * nxb + ny * nyb;
  }
  acc = clamp(acc / float(DIRS), 0.0, 1.0);
  return pow(acc, ao_scale);
}
void vertex(){ POSITION = vec4(VERTEX.xy * 2.0, 0.0, 1.0); }
float zdist(vec2 uv, mat4 ip){ float d = texture(depth_tex, uv).x; if (d <= 0.0) return 1e7; return -vpos(uv, d, ip).z * unit_scale; }
vec3 sane(vec3 c){ return (any(isnan(c)) || any(isinf(c))) ? vec3(0.0) : min(max(c, 0.0), vec3(64.0)); }
float h12(vec2 p){ return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }
float lum(vec3 c){ return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
float coc(vec2 uv, mat4 ip){ float z = zdist(uv, ip);
  return clamp(dof * abs(z - dof_focus) / z + dof_tilt * smoothstep(0.10, 0.45, abs((1.0 - uv.y) - dof_tilt_y)), 0.0, 1.0) * dof_max_px
    * (1.0 - smoothstep(dof_protect_l, dof_protect_l * 1.6, lum(texture(screen_tex, uv).rgb))); }
float sunLit(vec3 p){
  if (fog_shadow_on < 0.5) return 1.0;
  vec4 sc = fog_shadow_m * vec4(p, 1.0); sc.xyz /= sc.w;
  if (sc.x < 0.0 || sc.x > 1.0 || sc.y < 0.0 || sc.y > 1.0) return 1.0;
  float d = texture(fog_shadow_tex, sc.xy).r; if (d <= 0.0) return 1.0;
  return step(sc.z - fog_shadow_bias, d);
}
vec3 pairGrade(vec3 c, float skyK){
  float L = lum(c); vec3 ch = c - vec3(L); float m = length(ch); if (m < 1e-5 || L < 1e-5) return c;
  vec3 d = ch / m;
  vec3 ca = normalize(pair_a - vec3(lum(pair_a))), cb = normalize(pair_b - vec3(lum(pair_b)));
  float a = max(dot(d, ca), 0.0), b = max(dot(d, cb), 0.0);
  float al = max(a, b); al *= al;
  float keep = max(al, smoothstep(pair_protect_sat, pair_protect_sat * 1.5, m / L));
  float amt = pair_amt * skyK * (1.0 - smoothstep(pair_protect_l, pair_protect_l * 1.6, L));
  vec3 tgt = a >= b ? ca : cb;
  vec3 d2 = normalize(mix(d, tgt, amt * 0.6 * (1.0 - keep)));
  return max(vec3(L) + d2 * m * mix(1.0 - amt, 1.0, keep), 0.0);
}
void fragment(){
  vec2 uv = SCREEN_UV; vec2 res = VIEWPORT_SIZE;
  vec3 c = sane(texture(screen_tex, uv).rgb);
  if (!enabled) { ALBEDO = c; } else {
  mat4 ip = INV_PROJECTION_MATRIX;
  float d0 = texture(depth_tex, uv).x; bool sky = d0 <= 0.0;   // reverse-Z: 0 = far plane / sky
  if (dof > 0.0) {
    float r0 = coc(uv, ip);
    vec3 acc = c; float wsum = 1.0; const float GA = 2.39996323;
    for (int i = 1; i < 64; i++) { float fi = float(i); float rr = sqrt(fi / 64.0); float th = fi * GA;
      vec2 suv = uv + vec2(cos(th), sin(th)) * rr * dof_max_px / res;
      float rs = coc(suv, ip);
      float w = smoothstep(rr * dof_max_px - 1.0, rr * dof_max_px + 0.5, max(min(rs, r0 + 2.0), 0.0));
      acc += sane(texture(screen_tex, suv).rgb) * w; wsum += w; }
    c = acc / wsum;
  }
  float amg = texture(pair_mask, uv).g; bool ao_skip = ao_mask_skip && amg > 0.3 && amg < 0.9;
  if (!sky && !ao_skip && ao > 0.0) c *= mix(1.0, 0.5 * (gtao(uv, d0, ip, PROJECTION_MATRIX, res, FRAGCOORD.xy) + gtao(uv, d0, ip, PROJECTION_MATRIX, res, FRAGCOORD.xy + vec2(37.0, 17.0))), ao);
  vec3 camp = CAMERA_POSITION_WORLD * unit_scale;
  vec3 wp; float dist; vec3 rd;
  if (sky) { rd = normalize((INV_VIEW_MATRIX * vec4(vpos(uv, 0.5, ip), 0.0)).xyz); dist = 1e7; wp = camp + rd * 1e5; }
  else { wp = (INV_VIEW_MATRIX * vec4(vpos(uv, d0, ip), 1.0)).xyz * unit_scale; vec3 dv = wp - camp; dist = length(dv); rd = dv / max(dist, 1e-5); }
  if (!sky && atmos > 0.0) {
    float eff = max(dist - atmos_dist_offset, 0.0);
    float hAvg = max(mix(camp.y, wp.y, 0.6) - atmos_base_y, 0.0);
    float dens = atmos_density * exp(-hAvg * atmos_height_falloff);
    float f = 1.0 - exp(-eff * dens);
    float mu = max(dot(rd, sky_sun_dir), 0.0);
    vec3 ins = skyBase(normalize(vec3(rd.x, max(rd.y, 0.0) * 0.25 + 0.015, rd.z)));
    ins += sunColor() * (pow(mu, 8.0) * 0.25 + pow(mu, 60.0) * 0.6);
    c = mix(c, ins, f * atmos);
  }
  if (rays > 0.0) {
    vec3 sunp = CAMERA_POSITION_WORLD + sky_sun_dir * 1e4 / unit_scale;
    vec4 sc = PROJECTION_MATRIX * VIEW_MATRIX * vec4(sunp, 1.0);
    vec4 sv = VIEW_MATRIX * vec4(sunp, 1.0);
    if (sv.z < 0.0) {
      vec2 suv = sc.xy / sc.w * 0.5 + 0.5; float asp = res.x / res.y;
      vec2 dvv = suv - uv; float L = length(dvv * vec2(asp, 1.0)); dvv *= min(1.0, 0.9 / max(L, 1e-4));
      vec2 st = dvv / 72.0; vec2 q = uv + st * h12(FRAGCOORD.xy);
      float acc = 0.0, dec = 1.0;
      for (int i = 0; i < 72; i++) {
        vec2 qq = clamp(q, 0.0, 1.0); float dd = texture(depth_tex, qq).x; float m = 0.0;
        if (dd <= 0.0) { vec3 rq = normalize((INV_VIEW_MATRIX * vec4(vpos(qq, 0.5, ip), 0.0)).xyz); float mu = max(dot(rq, sky_sun_dir), 0.0); m = pow(mu, 40.0) + 0.15 * pow(mu, 12.0); }
        acc += m * dec; dec *= rays_decay; q += st; }
      c += sunColor() * rays_tint * (acc / 72.0) * rays;
    }
  }
  if (grade_on) {
    float L = lum(c);
    if (!sky) {
      float mx = max(c.r, max(c.g, c.b)), mn = min(c.r, min(c.g, c.b)); float sat = (mx - mn) / max(mx, 1e-4);
      float water = 1.0 - smoothstep(water_y + 2.0, water_y + 12.0, wp.y);
      c = mix(c, L * warm_base, warm * (1.0 - smoothstep(0.10, 0.45, sat)) * (1.0 - water));
      if (pair_amt > 0.0) c = mix(pairGrade(c, 1.0), c, texture(pair_mask, uv).b);
      float lit = smoothstep(0.04, 0.55, L / (1.0 + L));
      c *= mix(vec3(1.0), mix(split_fill, split_key, lit), split);
    } else { if (pair_amt > 0.0) c = pairGrade(c, 0.5); c *= sky_gain; }
    if (fog_dens > 0.0 || fog_haze > 0.0) {
      float mu = dot(rd, sky_sun_dir);
      float g = 0.55; float hg = (1.0 - g * g) / pow(1.0 + g * g - 2.0 * g * mu, 1.5) * 0.06;
      float Lm = min(dist, fog_max); const int N = 40;
      vec2 gfc = vec2(FRAGCOORD.x, res.y - FRAGCOORD.y);
      float jit = fract(52.9829189 * fract(dot(gfc, vec2(0.06711056, 0.00583715))));
      float ds = Lm / float(N); float tr = 1.0; vec3 ins = vec3(0.0);
      vec3 amb = mix(skyBase(normalize(vec3(rd.x, max(rd.y, 0.0) * 0.25 + 0.015, rd.z))), fog_color, 0.25) * fog_ambient; vec3 sunS = fog_sun * fog_shaft * hg;
      for (int i = 0; i < N; i++) {
        float s = (float(i) + jit) * ds; vec3 p = camp + rd * s; float hb = max(p.y - water_y, 0.0);
        float dens = (fog_dens * exp(-hb * fog_fall) + fog_haze + fog_dens * 1.2 * exp(-hb * 0.06)) * smoothstep(fog_start * 0.5, fog_start * 3.0, s);
        float od = dens * ds;
        ins += tr * od * (amb + sunS * sunLit(p));
        tr *= exp(-od);
      }
      if (sky) { c = c * mix(1.0, tr, 0.5) + ins * 0.7; } else c = c * tr + ins;
    }
    if (streak > 0.0) {
      vec3 stc = vec3(0.0); float px = 5.0 / res.x * (res.y / 1080.0) * (res.x / res.y) / 1.7778;
      for (int k = -12; k <= 12; k++) { if (k == 0) continue; float fk = float(k);
        vec3 s = sane(texture(screen_tex, uv + vec2(fk * px, 0.0)).rgb); float l = lum(s);
        stc += s / max(l, 1e-4) * max(l - streak_threshold, 0.0) * exp(-abs(fk) * 0.22); }
      c += stc * streak * vec3(0.95, 0.9, 1.1);
    }
  }
  ALBEDO = sane(c);
  }
}
