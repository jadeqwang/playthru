shader_type canvas_item;
render_mode unshaded, blend_disabled;
// playthru look, bloom 2/3 (UnrealBloomPass port): separable gaussian, kernel radius = sigma = 3,5,7,9,11 per mip,
// steps of one target texel. PlaythruLook sets u_dir / u_inv / u_kr per mip.
uniform sampler2D u_src : filter_linear, repeat_disable;
uniform vec2 u_dir = vec2(1.0, 0.0);
uniform vec2 u_inv = vec2(0.00208, 0.0037);
uniform int u_kr = 3;
float gpdf(float x, float s){ return 0.39894 * exp(-0.5 * x * x / (s * s)) / s; }
void fragment(){
  float s = float(u_kr); float ws = gpdf(0.0, s); vec3 acc = texture(u_src, UV).rgb * ws;
  for (int i = 1; i < 11; i++) { if (i >= u_kr) break; float x = float(i); float w = gpdf(x, s); vec2 o = u_dir * u_inv * x;
    acc += (texture(u_src, UV + o).rgb + texture(u_src, UV - o).rgb) * w; ws += 2.0 * w; }
  COLOR = vec4(acc / ws, 1.0); }
