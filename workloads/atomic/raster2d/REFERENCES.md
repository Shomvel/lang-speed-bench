# raster2d — implementation references

The [frozen kernel](../../../SPEC/06-raster2d.md#frozen-kernel) evaluates each
cubic in eight FP32 steps, fills by nonzero winding on a 4 × 4 sample grid
and composites 16 × 16 tiles into a premultiplied RGBA8 frame in path order.

## Upstream examples

These are points of comparison for the fill kernel. The source links identify
specific techniques without asserting that the ports descended from them.

| Source | What to compare | Boundary |
|---|---|---|
| [tiny-skia 0.11.4 · `SuperBlitter::blit_h`](https://github.com/linebender/tiny-skia/blob/ce3fe9bab0659fb928d6c22c03b74e009a8a2b77/src/scan/path_aa.rs#L218-L276) | Split a supersampled span into fractional ends and a run of whole pixels. Handle both ends in one pixel separately. | tiny-skia adds alpha to runs. Here each complete pixel gains four hits per sample row, and a run stops at the tile edge. |
| [raqote 0.8.5 · `Rasterizer::rasterize`](https://github.com/jrmuizel/raqote/blob/64716c8d68436451ca151bb0c70ba300fd964f42/src/rasterizer.rs#L608-L629) and [`scan_edges`](https://github.com/jrmuizel/raqote/blob/64716c8d68436451ca151bb0c70ba300fd964f42/src/rasterizer.rs#L521-L561) | Scan four subrows per pixel row. Emit spans between consecutive active edges when the winding rule says the span is inside. | raqote steps a linked list and supports even-odd fill too. Here a vector holds active edge IDs and each subrow gets freshly sorted crossings. |
| [AGG · `rasterizer_scanline_aa::sweep_scanline`](https://github.com/ghaerr/agg-2.6/blob/c4f36b4432142f22c0bf82c6fbdb41567a236be2/agg-src/include/agg_rasterizer_scanline_aa.h#L185-L258) | Compare `add_cell` at a boundary with `add_span` for uniform coverage between cells. | AGG accumulates area and cover and applies a gamma table. The benchmark counts sample centers and performs no gamma conversion. |
| [Skia · `SkMulDiv255Round`](https://github.com/google/skia/blob/e2def78fa232884d4aedcf3ad92d4a0dd673b898/include/private/SkMath.h#L61-L75) and [`SkDiv255Round`](https://github.com/google/skia/blob/e2def78fa232884d4aedcf3ad92d4a0dd673b898/src/core/SkMathPriv.h#L131-L136) | Add 128, fold in the high byte, then shift right eight bits. | The second helper matches the local one-argument operation. Rounding each product separately would change the blend. |

## In this repository

All four ports convert the control coordinates to FP32 before the
[eight-step loop](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/rust/main.rs#L128-L141).
They keep signed edge deltas and winding, then use unsigned division for the
[nonnegative crossing numerator](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/zig/main.zig#L168-L197).
Each span uses partial hits at its ends and adds four to contiguous bytes
in the interior. Each band holds 16 rows of coverage in tile order.

| Language | Source | Implementation choice |
|---|---|---|
| C++ | [`span`, `div255`, `over`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/cpp/main.cpp#L166-L203) and [`blend_tiles_impl`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/cpp/main.cpp#L205-L247) | Use `std::span::subspan` for each interior run and fixed extents for the coverage and destination rows. A template parameter selects the opaque path. |
| Rust | [`blend_tiles_impl`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/rust/main.rs#L243-L287) | Compare a 16-byte array with zero, then zip mutable samples with disjoint four-byte pixel chunks. A const generic selects the opaque path. |
| Zig | [`span`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/zig/main.zig#L199-L230) and [`blend_tiles_impl`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/zig/main.zig#L236-L273) | Increment a bounded slice, test a row with `std.mem.allEqual`, and specialize the blend with `comptime opaque_src`. |
| Blood | [`add_full_span`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/blood/main.blood#L185-L221) and [`blend_row_opaque`, `blend_row_alpha`, `row_empty`](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/blood/main.blood#L223-L289) | Pass mutable slices to separate row functions. Test for an empty row by ORing four 32-bit words. |

Both opacity paths skip empty coverage rows. Only an opaque source with
all 16 samples covered can overwrite the pixel directly. Otherwise, each
channel rounds the **sum** of the source and destination contributions once.
The weights sum to 255, so the numerator cannot exceed 65,025.

## Checks and evidence

The [case list](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/bench.py#L317-L336) times Tiger and three SVG collections;
`cross` is a translucent correctness case. SVG conversion happens before timing.
The [Python oracle](https://github.com/Shomvel/lang-speed-bench/blob/508f8769cb67ebdcffcac03409f16735f93a296f/workloads/atomic/raster2d/bench.py#L339-L409) uses integer Bernstein polynomials,
intersects each edge directly and counts individual samples without tiles.
[Additional checks](verify.py) include cancellation, maximum coordinates
and malformed streams.

The [paired-v4 report](../../../results/20261225-linux-x86_64-v3-paired-v4/report.md)
measures complete cases at `d89f5ced`. It does not isolate the cost of span
splitting or establish whether a compiler vectorized the inner loop.
