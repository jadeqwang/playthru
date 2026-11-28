shader_type canvas_item;
render_mode blend_add, unshaded;
// playthru look, sub-frame motion blur: adds 1/N of this sub-frame's HDR image (+ its bloom) into the accumulation viewport,
// which PlaythruLook clears on sub-frame 0 of every output frame.
uniform sampler2D u_src : filter_nearest;
uniform sampler2D u_bloom : filter_linear;
uniform bool u_bloom_on = true;
uniform float u_inv_n = 1.0;
uniform float u_clamp = 64.0;
void fragment(){
  vec3 c = texture(u_src, UV).rgb; if (u_bloom_on) c += texture(u_bloom, UV).rgb;
  c = clamp(c, vec3(0.0), vec3(u_clamp)); COLOR = vec4(c * u_inv_n, 1.0); }
