// playthru look, "voxel" world material: a port of three.js MeshStandardMaterial as the reference used it (colour x optional map
// with uv transform, linear or nearest; vertex colours; MultiMesh instance colour; triplanar detail texture whose alpha drives a
// bump + roughness variation) + an optional character fill / rim (define CAST). Triplanar and noise positions use PRESET UNITS
// (world * unit_scale) so values carry over from the reference unchanged.
// Variants via defines before the include: UNLIT (MeshBasic-like, unshaded), TRANSP (with UNLIT: alpha), SCISSOR (with UNLIT: alpha-tested cutout, opaque pass), CAST (fill + rim).
// The ready-made variants are voxel_world.gdshader, voxel_world_unlit.gdshader and voxel_cast.gdshader.
uniform float unit_scale = 1.0;
uniform vec3 u_color = vec3(1.0);       // linear albedo
uniform float u_opacity = 1.0;
uniform float u_alpha_cut = 0.5;   // SCISSOR variant: alpha below this is discarded
uniform float u_rough = 0.9;
uniform float u_metal = 0.0;
uniform vec3 u_emissive = vec3(0.0);     // linear, already times intensity
uniform bool u_vc = false;               // multiply by vertex colour (linear)
uniform bool u_inst = false;             // MultiMesh: INSTANCE_CUSTOM.rgb = instance colour (MultiMesh.use_custom_data)
uniform bool u_use_map = false;
uniform sampler2D u_map : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform bool u_map_nearest = false;
uniform sampler2D u_map_n : source_color, filter_nearest_mipmap, repeat_enable;
uniform mat3 u_uvx = mat3(1.0);          // uv transform (three.js Texture.matrix, column-major)
uniform bool u_tri = false;
uniform sampler2D u_tri_tex : source_color, filter_linear_mipmap_anisotropic, repeat_enable;
uniform float u_tri_scale = 0.02;        // per preset unit
uniform float u_bump = 1.0;
uniform float u_rough_var = 0.25;
#ifdef CAST
uniform float cast_fill = 0.42;          // self-lit fill (keeps the cast readable in shadow)
uniform float cast_rim = 0.55;
uniform vec3 cast_rim_color = vec3(1.0, 0.72, 0.42);
#endif

varying vec3 v_pw;
varying vec3 v_nw;
varying vec3 v_col;

vec4 triSample(){ vec3 w = pow(abs(normalize(v_nw)), vec3(4.0)); w /= (w.x + w.y + w.z);
  vec3 p = v_pw * u_tri_scale;
  return texture(u_tri_tex, p.zy) * w.x + texture(u_tri_tex, p.xz) * w.y + texture(u_tri_tex, p.xy) * w.z; }
vec3 triPerturb(vec3 surf_pos, vec3 surf_norm, vec2 dHdxy, float fd){
  vec3 sx = normalize(dFdx(surf_pos)), sy = normalize(dFdy(surf_pos)); vec3 R1 = cross(sy, surf_norm), R2 = cross(surf_norm, sx);
  float det = dot(sx, R1) * fd; vec3 g = sign(det) * (dHdxy.x * R1 + dHdxy.y * R2); return normalize(abs(det) * surf_norm - g); }

void vertex(){
  v_pw = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz * unit_scale;
  v_nw = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
  v_col = vec3(1.0);
  if (u_vc) v_col *= COLOR.rgb;
  if (u_inst) v_col *= INSTANCE_CUSTOM.rgb;
}

void fragment(){
  vec3 dc = u_color; float alpha = u_opacity;
  vec2 uv = (u_uvx * vec3(UV, 1.0)).xy;
  if (u_use_map) { vec4 mc = u_map_nearest ? texture(u_map_n, uv) : texture(u_map, uv); dc *= mc.rgb; alpha *= mc.a; }
  vec4 triT = vec4(1.0, 1.0, 1.0, 0.5);
  if (u_tri) { triT = triSample(); dc *= triT.rgb; }
  dc *= v_col;
#ifdef UNLIT
  ALBEDO = dc;
#ifdef TRANSP
  ALPHA = alpha;
#endif
#ifdef SCISSOR
  ALPHA = alpha; ALPHA_SCISSOR_THRESHOLD = u_alpha_cut;   // alpha-tested: stays in the opaque pass
#endif
#else
  ALBEDO = dc;
  ROUGHNESS = u_tri ? clamp(u_rough * (1.0 + u_rough_var * (0.5 - triT.a) * 2.0), 0.04, 1.0) : u_rough;
  METALLIC = u_metal;
  SPECULAR = 0.5;
  if (u_tri && u_bump > 0.0) NORMAL = triPerturb(VERTEX, NORMAL, vec2(dFdx(triT.a), dFdy(triT.a)) * u_bump, FRONT_FACING ? 1.0 : -1.0);
  EMISSION = u_emissive;
#ifdef CAST
  { float nv = max(dot(NORMAL, VIEW), 0.0);
    EMISSION += dc * cast_fill * (0.35 + 0.65 * nv) + cast_rim_color * cast_rim * pow(1.0 - nv, 3.0) * 0.6; }
#endif
#endif
}
