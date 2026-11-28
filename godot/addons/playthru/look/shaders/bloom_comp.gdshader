shader_type canvas_item;
render_mode unshaded, blend_disabled;
// playthru look, bloom 3/3 (UnrealBloomPass port): strength * sum(lerpBloomFactor(f_i) * mip_i), lerpBloomFactor(f) = mix(f, 1.2 - f, radius)
uniform sampler2D b0 : filter_linear; uniform sampler2D b1 : filter_linear; uniform sampler2D b2 : filter_linear;
uniform sampler2D b3 : filter_linear; uniform sampler2D b4 : filter_linear;
uniform float strength = 0.35;
uniform float radius = 0.6;
float lf(float f){ return mix(f, 1.2 - f, radius); }
void fragment(){
  vec3 c = lf(1.0) * texture(b0, UV).rgb + lf(0.8) * texture(b1, UV).rgb + lf(0.6) * texture(b2, UV).rgb + lf(0.4) * texture(b3, UV).rgb + lf(0.2) * texture(b4, UV).rgb;
  COLOR = vec4(c * strength, 1.0); }
