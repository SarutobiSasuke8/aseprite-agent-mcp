# Skeletons and pixel transforms

Use `ase_solve_rig` to inspect joint positions before baking. Pass the same
rig to `ase_transform_pixels` with transparent workspace PNGs ordered from
back to front. Supply a pose for every output frame. The rig is reusable
across outfits with matching attachment points.

```python
rig = dict(
    bones=[
        dict(name="upper", length=12),
        dict(name="lower", parent="upper", length=10),
    ],
    frames=[
        dict(root=[24, 20], duration_ms=90, angles=dict(upper=45, lower=50)),
        dict(root=[24, 21], duration_ms=80,
             targets=dict(lower=dict(at=[38, 34], bend="positive"))),
    ],
)
ase_solve_rig(rig=rig)
ase_transform_pixels(
    rig=rig, width=64, height=64, tag="reach", output_directory="reach-01",
    parts=[
        dict(layer="upper", bone="upper", filename="upper.png", pivot=[3, 3], angle=-90),
        dict(layer="lower", bone="lower", filename="lower.png", pivot=[3, 3], angle=-90),
    ],
)
```

- List parents first. Every unparented bone starts at the frame root.
  Children start at their parent's endpoint. Angles increase clockwise from
  right. A frame angle replaces the bone's default local angle.
- Target the distal bone to solve a two-bone chain. Positive bends turn
  clockwise from parent to child. Solve only disjoint chains with positive
  lengths and no competing angle overrides. Unreachable or coincident
  targets fail before export. Use zero-length bones for free pivots.
- Match the artwork's painted joint spacing to the bone lengths. The example
  assumes parts painted downwards. Set angle to zero for parts pointing right.
  Pivot coordinates are measured from the top left of each PNG, with the
  centre of the first pixel at (0.5, 0.5). Mirrors act around that pivot
  before rotation. Each frame samples the original PNG.
- `method="edge"` doubles the grid using matching orthogonal neighbours,
  then inverse-samples rotated pixels. Quarter turns use the original grid.
  `method="nearest"` skips edge reconstruction. Both preserve source RGBA
  values per part. Overlapping translucent layers can blend in the composite.
  Compare fine lines and highlights at playback size before choosing a method.
- Use up to 32 bones, 32 parts and 128 frames with a 1024 px maximum canvas
  dimension. The tool limits total cel and transform area. Clipping, empty
  cels or an occupied destination fail without replacing existing output.

The output directory contains an editable layered `master.aseprite`, timed
`loop.png` (still PNG for a single pose) and `rig.json`. Keep the source PNGs
at their original workspace paths. To revise a pose, edit the recipe and
submit it with a new output directory. Bones live in the recipe. Aseprite
stores the baked cels. The exporter reopens the master and verifies layer
names, timing and cel pixels before publication. Use [stride review](STRIDE.md)
for tagged gameplay previews.

## In-betweening and secondary motion

Attach a free ribbon bone to the upper arm in the example above. Each call
returns a rig you can pass to the next tool. Bake the final rig with
`ase_transform_pixels` and your painted parts.

```python
rig["bones"].append(dict(name="ribbon", parent="upper", length=8))
sampled = ase_inbetween_rig(rig=rig, steps=4, loop=False)
animated = ase_secondary_motion(
    rig=sampled["rig"], loop=False,
    tracks=[dict(bone="ribbon", driver="upper", axis="y",
                 degrees_per_pixel=-2, response_ms=35, max_degrees=18)],
)
```

Each key's duration is the time to the next key. Four steps create the
original pose and three intermediate poses. Integer millisecond durations
sum to the input time. A non-loop keeps the final key as a single hold.
Loops include the return span. Use at most 128 output samples.

Smooth mode uses monotone cubic curves and the shorter rotation arc.
Use intermediate keys to specify full turns. Use linear mode for constant
travel or hold for stepped blocking. List IK target names in `linear_targets`
to keep their motion linear throughout an otherwise smooth clip. Keep IK
chains and bend signs consistent. If an intermediate target cannot be reached,
insert another key or adjust the target. No bone stretching is applied.

Secondary motion follows the original driver endpoint along a canvas axis using
a critically damped spring. Each track adds an angle proportional to the lag
in pixels, limited by `max_degrees`. The sign sets the direction. Longer
response times increase lag. Loop sampling warms the spring to avoid a start
transient. One-shots start at rest. Add stationary end samples to show settling.
Tracks read the same input pose. For cascading effects, run a second pass.
Use the original rig to retune a pass without accumulating previous offsets.
Check for intersections and clipping visually. There is no cloth collision solver.
