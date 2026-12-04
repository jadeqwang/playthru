shader_type spatial;
// playthru DRAWN surface: a complete material for any mesh (library model, procedural prop). Colour from albedo (x texture
// x vertex colour); the look and the f / g completion from drawn.gdshaderinc. Per node (instance uniforms):
//   drawn_base   vec2 (f, g) floor for this node (single-object events: draw, colour, ship)
//   drawn_cap    vec2 (f, g) ceiling (hold a piece BLANK until its event)
//   drawn_hinge  world y (m) of the pop-up hinge plane; below -1e5 = no pop-up (default)
render_mode cull_back;
#include "res://addons/playthru/drawn/shaders/drawn.gdshaderinc"

uniform vec3 albedo : source_color = vec3(0.8);
uniform sampler2D albedo_tex : source_color, filter_linear_mipmap, repeat_enable, hint_default_white;
uniform bool use_vertex_color = false;
uniform vec3 emission = vec3(0.0);       // shown from FUNCTION (g 0.25 -> 0.5): lamps light when they work
instance uniform vec2 drawn_base = vec2(0.0);
instance uniform vec2 drawn_cap = vec2(1000.0);
instance uniform float drawn_hinge = -1e6;

varying vec3 v_p;
varying vec3 v_n;
varying vec2 v_fg;
varying float v_fp;

void vertex(){
  vec3 wp = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
  if (drawn_hinge > -1e5) {
    vec4 tt; vec2 fg0 = min(drawn_fg(vec3(wp.x, drawn_hinge, wp.z), drawn_base, tt), drawn_cap);
    wp.y = drawn_hinge + (wp.y - drawn_hinge) * drawn_pop(fg0.x);
    VERTEX = (inverse(MODEL_MATRIX) * vec4(wp, 1.0)).xyz;
  }
}

void fragment(){
  v_p = (INV_VIEW_MATRIX * vec4(VERTEX, 1.0)).xyz;
  v_n = normalize((INV_VIEW_MATRIX * vec4(NORMAL, 0.0)).xyz);
  vec4 tint;
  v_fg = min(drawn_fg(v_p, drawn_base, tint), drawn_cap);
  v_fp = length(fwidth(v_p));
  vec3 col = albedo * texture(albedo_tex, UV).rgb;
  if (use_vertex_color) col *= COLOR.rgb;
  ALBEDO = drawn_albedo(col, v_p, v_n, v_fg, v_fp);
  EMISSION = emission * smoothstep(0.25, 0.5, v_fg.y) + tint.rgb * tint.a * 0.9;
  ROUGHNESS = drawn_rough_code(v_fg.x);
  SPECULAR = 0.0;
}

void light(){
  DIFFUSE_LIGHT += LIGHT_COLOR / PI * drawn_light(dot(NORMAL, LIGHT), ATTENUATION, v_p, v_n, v_fg, v_fp);
}
