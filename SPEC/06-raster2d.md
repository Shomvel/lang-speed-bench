# 06 · CPU vector rasterization

[Implementation references](../workloads/atomic/raster2d/REFERENCES.md)

Run `raster2d fill FILE [FILE ...]` on one core. The measured implementation
decodes control points, subdivides cubics, sorts active edge crossings,
accumulates sample coverage and composites premultiplied RGBA tiles. It returns
complete frames in input order, without headers, padding, compression or digests.

## Inputs

* **tiger** (timed): the [Ghostscript Tiger](https://commons.wikimedia.org/wiki/File:Ghostscript_Tiger.svg)
  [SVG](https://upload.wikimedia.org/wikipedia/commons/f/fd/Ghostscript_Tiger.svg),
  SHA-256 `5211e169283f43ab8ad7ea7998d917d5fbb3c568ac85c1a0217e86792822684d`.
  Use all 227 explicitly filled paths in document order, including the empty
  move-close contour. Exclude strokes and the 13 stroke-only paths. This is
  a fill benchmark, not an SVG renderer. The [fixture builder](../workloads/atomic/raster2d/bench.py)
  resolves relative coordinates, smooth cubic controls, the source affine
  transform and implicit closing lines. It scales the 900-unit view box to
  960 pixels, adds 32 pixels of margin on each side, and rounds each coordinate
  to the nearest sixteenth of a pixel (ties to even). This keeps off-view-box
  control points intact on a 1024 × 1024 canvas. No curve is flattened in setup.
* **noto-emoji-50** and **resvg-alpha-50** (timed): two batches of 50 SVGs
  each, converted to 512 × 512 scenes from Noto Emoji and the resvg test suite.
* **vgcpu-dense** (timed): four 1024 × 1024 scenes from VGCPU-Benchmark
  (`boston`, `car`, `hawaii` and `paris`).
* **cross** (correctness only): a 32 × 32 scene with translucent layers, cubics,
  a self-intersection and vertices on sample rows.

The [SVG converter](../workloads/atomic/raster2d/svg_to_r2d1.py) prepares
the three batches before timing. Setup and the oracle check the SHA-256 of
each binary input. For offline setup, provide the pinned `.bin` files or
the source SVGs: `Ghostscript_Tiger.svg` in the workload data directory and
the batch files under `sources/<batch>/<upstream path>` as listed in
[`CORPORA`](../workloads/atomic/raster2d/bench.py).

### R2D1 stream

All multibyte fields are unsigned little-endian. A point is two u16 values
(x, y) in sixteenths of a pixel, inclusive from (0, 0) to (16W, 16H).

| Record | Fields |
|---|---|
| Header | ASCII `R2D1`, W and H as u16, path count as u32 |
| Path | Straight RGBA (4 bytes), segment count as u32, start point |
| Segment | Tag 1 then an endpoint, or tag 3 then two controls and an endpoint |

Dimensions are positive multiples of 16 up to 1024. Both counts are at most
65,535. Each path must end at its start; a zero-segment contour is valid.
Reject invalid tags, truncated records, out-of-range coordinates and extra bytes.

## Frozen kernel

1. Evaluate each cubic at t = k/8 for k = 1…8 with three levels of FP32
   de Casteljau interpolation, `a + (b - a) * t`. No fast math or reassociation.
   Each level adds at most three fractional bits; all intermediate coordinates
   still fit exactly in FP32. Round each result to Q4 by truncating after adding
   0.5. Join successive vertices with line segments.
2. Use 4 × 4 sample centers at Q4 offsets {2, 6, 10, 14} on both axes. An
   increasing-y edge has winding +1, decreasing −1. Orient storage from
   y0 to y1, y0 < y1. Drop edges with no sample rows. For sample row q,
   `y0 <= 4q + 2 < y1`: the active interval is
   `[(y0 + 1) / 4, (y1 + 1) / 4)` with integer divisions.
3. Use a 4H-entry u32 table of start-row heads, 1-based links, zero sentinel.
   Store edges contiguously as seven 32-bit fields (x0, y0, dx, dy, end row,
   winding, next). Append new IDs to a u32 active vector and compact survivors
   in place. Insertion-sort (x, winding) pairs by x for each sample row.
   The crossing index is
   `floor(((x0 + 2) * dy + (4q + 2 - y0) * dx) / (4 * dy))`.
   Exact signed 32-bit arithmetic suffices. Fill [previous index, current index)
   while the winding sum is nonzero; this takes centers strictly right of
   the left crossing and at or left of the right crossing.
4. Accumulate 0…16 hits per pixel in one tile-major band of 16W bytes.
   Every 64 sample rows and on the last partial band, visit only the tile
   range touched. Composite 16 × 16 tiles in path order, clearing touched
   coverage as it is read. Reuse all vectors across paths.
5. Start with a transparent black row-major RGBA8 frame. Compute
   `a = floor((opacity * hits + 8) / 16)` and each premultiplied output
   channel as `floor((src * a + dst * (255 - a) + 127) / 255)` using the
   straight source RGB and 255 for its alpha channel. No gamma conversion.

## Independent checks

The Python oracle uses integer Bernstein polynomials, intersects each edge
directly with its sample rows, sorts crossings with Python's sort and counts
individual samples into sparse pixels without tiles. It concatenates complete
frames in manifest order for each batch. Expected RGBA SHA-256 for the
two single-file cases:

| Scene | SHA-256 |
|---|---|
| tiger | `ff3591106f6c5fba6a2c37d80887435b321bad916c41de20804d429dc85a87dd` |
| cross | `ea0a7e340e8892813822dd2339256caad7642064048856c5979a5ec9e1ff7614` |

Run `python3 workloads/atomic/raster2d/verify.py BIN ...` outside timing.
This compares 150 fixed-seed scenes and six edge cases (empty, degenerate,
multiple winding, cancellation and maximum extents), and checks 15 malformed
streams for clean rejection.
