# playthru world helpers

GDScript helpers for rebuilding a procedural world that was authored against three.js, so the Godot build matches the
original vertex for vertex. They reproduce three.js arithmetic bit-exactly: same formulas, same operation order, same
vertex order, and Float32 rounding wherever three.js stores into a Float32Array. Intermediate maths stays in GDScript
doubles, as in JavaScript.

| file | class | purpose |
|---|---|---|
| `rng.gd` | `PlaythruRng` | mulberry32 seeded RNG, integer-hash value noise, fbm, voxel hash. JS int semantics (`Math.imul`, ToInt32/ToUint32) emulated on 64-bit ints. |
| `m4.gd` | `PlaythruM4` | 4x4 matrices as 16-double Arrays in column-major order (three.js `Matrix4.elements`): compose, Euler rotations, multiply, normal matrix. |
| `color3.gd` | `PlaythruColor3` | three.js `Color` semantics (sRGB hex to linear working space, HSL helpers, lerp) on `[r, g, b]` Arrays. |
| `geo.gd` | `PlaythruGeo` | BufferGeometry-style container (pos/nrm/uv/col/idx) with transforms, vertex normals, merge, and box/plane/cylinder/cone/sphere/circle/lathe/torus/polyhedron generators in three.js vertex order. `to_mesh()` flips winding to Godot's. |
| `shape.gd` | `PlaythruShape` | Shape/Path point extraction and straight (no-bevel) ExtrudeGeometry. Caps use Godot's ear clipping, so cap triangle layout can differ from three.js (earcut) while covering the same area. |
| `voxel_mesher.gd` | `PlaythruVoxelMesher` | Face-culled voxel mesher with per-vertex AO baked into vertex colours and Int8 normals. |

Typical use:

```gdscript
var g := PlaythruGeo.box(2, 1, 1)
g.translate(0, 0.5, 0)
var mesh := g.to_mesh()
var r := PlaythruRng.new(77)
var x := r.next()   # float in [0, 1), same sequence as the JS mulberry32
```

## Credits

The primitive generators, `Matrix4`/`Color` formulas, `Shape`/`Path` point extraction and `ExtrudeGeometry` layout are
ported from [three.js](https://github.com/mrdoob/three.js), MIT licence, Copyright (c) 2010-2024 three.js authors.
Full notice in `docs/ATTRIBUTION.md` and `NOTICE.md`. mulberry32 is a public-domain algorithm by Tommy Ettinger. No
earcut code is included (triangulation uses Godot's `Geometry2D`).
