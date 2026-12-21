# Reviewing a side-view run

Use an editable master with a single selected tag, or ordered, equal-size PNGs
with one positive integer duration in milliseconds per image. All paths are
workspace relative. Each example below shows arguments for one MCP call.

```python
clip = dict(filename="runner.aseprite", tag="run")
# For PNGs use dict(filenames=["a.png","b.png","c.png","d.png"], durations_ms=[100]*4)
poses = [
    dict(near=dict(ankle=[25,29]), far=dict(ankle=[7,19])),
    dict(near=dict(ankle=[17,29]), far=dict(ankle=[16,19])),
    dict(near=dict(ankle=[7,19]), far=dict(ankle=[25,29])),
    dict(near=dict(ankle=[16,19]), far=dict(ankle=[17,29])),
]
stride = dict(poses=poses, ankle_ground_y=29, contact_px=1, passing_px=2, facing="right")
ase_track_landmarks(clip=clip, stride=stride, jump_px=14)
ase_review_gait(clip=clip, stride=stride)
ase_check_foot_sliding(clip=clip, stride=stride, speed_px_s=80, scale=1, tolerance_px=1)
ase_preview_gameplay(clip=clip, background="stage.png", output_directory="review",
                     ground_y=56, sole_y=32, scale=1, speed_px_s=80, rates=[1, 0.25])
```

The example assumes four 32×32 frames of 100 ms each on a 128×64 stage.
Supply 2 to 128 poses in **playback order**, including reverse or repeated
slots. Match returned one-based slots to source frames with `frame_ids`.
Each pose accepts a shared `hip` and `near` and `far` objects with `knee`,
`ankle` and `wrist`. Use source canvas [x,y] from top left. Keep each side
attached to the same physical limb when it crosses the other.

- Inspect the overlay against the actual sprite. The tool measures supplied
  coordinates and flags large steps, including the final transition to slot 1.
  It cannot infer limb identity or verify the accuracy of annotations. Use
  empty pose objects for unlabelled frames. Missing ankles give unknown results.
- Contact starts when the ankle enters the vertical tolerance band around
  `ankle_ground_y`. Set this to ankle height during a plant, above the sole.
  The leading foot is the one farther forward at touchdown. A sampled pass
  requires horizontal ankle separation within `passing_px` between touchdowns.
  Coarse sampling can miss a pass. These assumptions suit looping runs on flat ground.
- Drift is the range of scaled ankle x plus signed constant travel since contact
  began. Right is positive. One sample cannot establish drift. Foot roll, camera
  motion, variable velocity and runtime frame scheduling need separate review.
- The preview aligns `sole_y` with the stage pixel row `ground_y`. Mirroring
  reverses travel and leaves the background fixed. Each traversal restarts at
  the loop boundary. Set speed to zero to inspect a stationary loop.
  Use a fresh directory and a stage large enough to contain the entire pass.
  Up to four rates are accepted. Each APNG is decoded and compared before
  publication. Some viewers clamp short frame delays. Check the returned
  millisecond timings when assessing cadence.
