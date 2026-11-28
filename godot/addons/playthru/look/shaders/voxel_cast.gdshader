shader_type spatial;
render_mode diffuse_lambert, specular_schlick_ggx, cull_disabled;
// playthru look: cast (character) material = voxel world material + self-lit fill + warm rim (see voxel_world.gdshaderinc).
// Reference values: u_rough 0.75, u_metal 0, cast_fill 0.42, cast_rim 0.55, cast_rim_color (1, 0.72, 0.42).
#define CAST
#include "voxel_world.gdshaderinc"
