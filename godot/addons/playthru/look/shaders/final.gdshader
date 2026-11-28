shader_type canvas_item;
render_mode unshaded, blend_disabled;
// playthru look, final pass (HDR linear in -> display sRGB out): tone map (ACES fitted, or flat clamp; mixed by `tone`) ->
// sRGB -> saturation / contrast -> split-tone grade -> colour script (desaturate + tint the world, keep masked things and bright
// or saturated highlights) -> lift -> vignette -> grain -> optional premultiplied overlay plate (drawn after the post chain).
uniform sampler2D u_src : filter_nearest;       // accumulated HDR image (PlaythruLook)
uniform sampler2D u_mask : filter_nearest;      // colour-script mask (r: 1 = exempt); black if no mask pass
uniform vec2 u_res = vec2(960.0, 540.0);        // output size in px (grain pattern + vignette aspect)
uniform float u_time = 0.0;                     // grain seed (PlaythruLook: the look clock at the output frame)
uniform float tone = 1.0;                       // 1 = ACES, 0 = flat clamp(hdr * flat_gain)
uniform float exposure = 0.6;                   // ACES input scale = exposure / 0.6 (0.6 = neutral, as in the reference)
uniform float flat_gain = 1.0;
uniform float saturation = 1.12;
uniform float contrast = 1.13;
uniform float grade = 1.0;                      // split-tone amount
uniform vec3 grade_high = vec3(0.035, 0.012, -0.03);
uniform vec3 grade_low = vec3(-0.02, 0.0, 0.03);
uniform float cs_on = 1.0;                      // colour script on (> 0.5)
uniform float cs_sat = 0.3;                     // world saturation kept (<= 1: mix toward tinted grey; > 1: boost)
uniform float cs_tint_amt = 0.75;
uniform vec3 cs_tint = vec3(1.0);
uniform float cs_keep_amt = 1.0;                // how much the mask / protection keeps the original colour
uniform float cs_prot_l = 2.0;                  // HDR luminance above which colour is protected (lights, sun)
uniform float cs_prot_sat = 0.8;                // saturation above which colour is protected (0 = off)
uniform float lift = 0.0;
uniform vec3 lift_color = vec3(1.0, 1.08, 1.3);
uniform float vignette = 0.38;
uniform float grain = 0.016;
uniform sampler2D u_overlay : filter_nearest;   // rgb premultiplied, a = coverage
uniform bool overlay_on = false;
vec3 RRTAndODTFit(vec3 v){ vec3 a = v*(v+0.0245786)-0.000090537; vec3 b = v*(0.983729*v+0.4329510)+0.238081; return a/b; }
vec3 aces(vec3 color){
  const mat3 ACESInputMat = mat3(vec3(0.59719,0.07600,0.02840), vec3(0.35458,0.90834,0.13383), vec3(0.04823,0.01566,0.83777));
  const mat3 ACESOutputMat = mat3(vec3(1.60475,-0.10208,-0.00327), vec3(-0.53108,1.10813,-0.07276), vec3(-0.07367,-0.00605,1.07602));
  color *= exposure / 0.6; color = ACESInputMat*color; color = RRTAndODTFit(color); color = ACESOutputMat*color; return clamp(color,0.0,1.0); }
vec3 toSRGB(vec3 c){ c = max(c, 0.0); return mix(c*12.92, 1.055*pow(c, vec3(1.0/2.4))-0.055, step(0.0031308, c)); }
float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233)) + u_time*3.17) * 43758.5453); }
vec3 csGrade(vec3 c, float keep){
  float L = dot(c, vec3(0.2126, 0.7152, 0.0722));
  vec3 base = mix(vec3(L), L * cs_tint, cs_tint_amt);
  vec3 g = cs_sat <= 1.0 ? mix(base, c, cs_sat) : vec3(L) + (c - vec3(L)) * cs_sat;
  return max(mix(g, c, clamp(keep * cs_keep_amt, 0.0, 1.0)), 0.0); }
void fragment(){
  vec2 uv = UV; vec2 frag = vec2(UV.x, 1.0 - UV.y) * u_res;   // GL-style frag coords (y up): same grain pattern as the reference
  vec3 hdr = texture(u_src, uv).rgb; if (any(isnan(hdr)) || any(isinf(hdr))) hdr = vec3(0.0);
  vec3 flatc = clamp(hdr * flat_gain, 0.0, 1.0);
  vec3 lin = mix(flatc, aces(hdr), tone);
  vec3 s = toSRGB(lin);
  float l = dot(s, vec3(0.299,0.587,0.114));
  vec3 g = mix(vec3(l), s, saturation);
  g = (g - 0.5) * contrast + 0.5;
  g += grade * (grade_high * smoothstep(0.4, 1.0, l) + grade_low * (1.0 - smoothstep(0.0, 0.4, l)));
  vec3 col = clamp(g, 0.0, 1.0);
  if (cs_on > 0.5) {
    float keep = texture(u_mask, uv).r;
    float hl = dot(hdr, vec3(0.2126, 0.7152, 0.0722));
    float prot = smoothstep(cs_prot_l, cs_prot_l * 1.6, hl);
    float mx = max(col.r, max(col.g, col.b)), mn = min(col.r, min(col.g, col.b)); float hs = (mx - mn) / max(mx, 1e-4);
    if (cs_prot_sat > 0.0) prot = max(prot, smoothstep(cs_prot_sat, cs_prot_sat + 0.15, hs) * smoothstep(0.2, 0.35, mx));
    col = csGrade(col, max(keep, prot));
  }
  vec2 vv = uv - 0.5; vv.x *= u_res.x / u_res.y;
  col += lift * lift_color * (1.0 - col);
  col *= 1.0 - vignette * smoothstep(0.35, 1.05, length(vv));
  col += (hash(frag) - 0.5) * grain;
  if (overlay_on) { vec4 ov = texture(u_overlay, uv); col = ov.rgb + col * (1.0 - ov.a); }
  COLOR = vec4(col, 1.0);
}
