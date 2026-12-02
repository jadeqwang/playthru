shader_type canvas_item;
render_mode unshaded, blend_mix;
// PlaythruShatterLayer tile shader: each instance is one tile quad; INSTANCE_CUSTOM = its UV rect in the plate (GL v-up);
// UV = the tile-local 0..1 coordinate. Plate texels are sRGB bytes (sampled raw, decoded for the crack mix like a three.js
// SRGB render target + colorspace_fragment). Output straight alpha, blended (SRC_ALPHA, 1-SRC_ALPHA / ONE, 1-SRC_ALPHA) over a
// transparent target -> premultiplied rgb + coverage.
uniform sampler2D plate : filter_nearest, repeat_disable;
uniform float u_crack = 0.0;
uniform vec2 u_edge = vec2(0.1, 0.111);
uniform float u_opacity = 1.0;
uniform vec3 u_crack_col = vec3(1.0, 0.96, 0.82);   // linear
varying vec2 v_uv;
varying vec2 v_l;
vec3 lin(vec3 c){ return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c)); }
vec3 enc(vec3 c){ return mix(c * 12.92, 1.055 * pow(c, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c)); }
void vertex(){ v_l = UV; v_uv = INSTANCE_CUSTOM.xy + UV * INSTANCE_CUSTOM.zw; }
void fragment(){
  vec4 c = texture(plate, v_uv);
  if (c.a < 0.02) discard;
  vec3 rgb = lin(c.rgb);
  vec2 e = min(v_l, 1.0 - v_l);
  if (e.x < u_edge.x || e.y < u_edge.y) rgb = mix(rgb, u_crack_col, u_crack);
  COLOR = vec4(enc(rgb), c.a * u_opacity);
}
