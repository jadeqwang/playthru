shader_type canvas_item;
render_mode unshaded, blend_disabled;
// playthru look, bloom 1/3 (port of the three.js UnrealBloomPass): luminosity high-pass (threshold, smooth width, black default)
uniform sampler2D u_src : filter_linear;
uniform float threshold = 1.2;
uniform float smooth_width = 0.01;
void fragment(){ vec3 c = texture(u_src, UV).rgb; float l = dot(c, vec3(0.2126, 0.7152, 0.0722));
  COLOR = vec4(c * smoothstep(threshold, threshold + smooth_width, l), 1.0); }
