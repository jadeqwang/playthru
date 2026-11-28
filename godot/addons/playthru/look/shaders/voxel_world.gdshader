shader_type spatial;
render_mode diffuse_lambert, specular_schlick_ggx, cull_back;
// playthru look: lit voxel-world material (see voxel_world.gdshaderinc). For two-sided meshes copy this file with cull_disabled.
#include "voxel_world.gdshaderinc"
