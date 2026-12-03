shader_type canvas_item;
render_mode blend_premul_alpha, unshaded;
// PlaythruReticleLayer: an aim reticle (shooter-style crosshair) drawn analytically: a dark rim ring, a dot, and an outer ring
// that can pop. Units: y-normalised device coords (screen height = 2, centre 0, y up); x is scaled by the aspect so circles stay round.
// Output premultiplied rgb + coverage alpha (composite: col = ui.rgb + col * (1 - ui.a)).
uniform vec2 u_centre = vec2(0.0);        // NDC (x, y in -1..1)
uniform float u_aspect = 1.7777778;
uniform vec2 u_px = vec2(0.001, 0.001);   // one pixel in NDC (2 / width, 2 / height)
uniform float u_dot_r = 0.02;   uniform vec4 u_dot_col = vec4(1.0, 1.0, 1.0, 0.9);
uniform vec2 u_rim = vec2(0.02, 0.027); uniform vec4 u_rim_col = vec4(0.0, 0.0, 0.0, 0.45);
uniform vec2 u_ring = vec2(0.042, 0.052); uniform vec4 u_ring_col = vec4(1.0, 1.0, 1.0, 0.0);
uniform float u_ring_scale = 1.0;
float cov_disc(float d, float r, float aa) { return clamp((r - d) / aa + 0.5, 0.0, 1.0); }
float cov_ring(float d, vec2 r, float aa) { return clamp((d - r.x) / aa + 0.5, 0.0, 1.0) * clamp((r.y - d) / aa + 0.5, 0.0, 1.0); }
vec4 over(vec4 dst, vec3 rgb, float a) { return vec4(rgb * a + dst.rgb * (1.0 - a), a + dst.a * (1.0 - a)); }
void fragment() {
  vec2 ndc = vec2(UV.x * 2.0 - 1.0, 1.0 - UV.y * 2.0);
  vec2 q = vec2((ndc.x - u_centre.x) * u_aspect, ndc.y - u_centre.y);
  float d = length(q); float aa = u_px.y;
  vec4 c = vec4(0.0);
  c = over(c, u_rim_col.rgb, u_rim_col.a * cov_ring(d, u_rim, aa));
  c = over(c, u_dot_col.rgb, u_dot_col.a * cov_disc(d, u_dot_r, aa));
  c = over(c, u_ring_col.rgb, u_ring_col.a * cov_ring(d, u_ring * u_ring_scale, aa));
  COLOR = c;
}
