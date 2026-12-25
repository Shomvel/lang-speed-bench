# Build from the repository root after building env/Dockerfile as lang-speed-bench:v1.
ARG BASE=lang-speed-bench:v1
FROM ${BASE}
USER root
COPY env/extras.py /opt/langbench/env/extras.py
COPY workloads/atomic/bfs/bench.py /opt/langbench/workloads/atomic/bfs/bench.py
COPY workloads/atomic/btree/bench.py /opt/langbench/workloads/atomic/btree/bench.py
COPY workloads/atomic/cdcl-sat/bench.py /opt/langbench/workloads/atomic/cdcl-sat/bench.py
COPY workloads/atomic/cdcl-sat/3col60_5_9.rup /opt/langbench/workloads/atomic/cdcl-sat/3col60_5_9.rup
COPY workloads/atomic/cdcl-sat/unsat_proofs.tar.xz /opt/langbench/workloads/atomic/cdcl-sat/unsat_proofs.tar.xz
COPY workloads/atomic/raster2d/bench.py /opt/langbench/workloads/atomic/raster2d/bench.py
COPY workloads/atomic/raster2d/svg_to_r2d1.py /opt/langbench/workloads/atomic/raster2d/svg_to_r2d1.py
COPY workloads/subsystems/mini-sql/bench.py /opt/langbench/workloads/subsystems/mini-sql/bench.py
COPY workloads/subsystems/mini-uv/bench.py /opt/langbench/workloads/subsystems/mini-uv/bench.py
COPY workloads/subsystems/mini-uv/snapshot.json.xz /opt/langbench/workloads/subsystems/mini-uv/snapshot.json.xz
COPY workloads/subsystems/mini-uv/pypi-100.json.xz /opt/langbench/workloads/subsystems/mini-uv/pypi-100.json.xz
COPY workloads/subsystems/mini-uv/pypi-backtrack.json.xz /opt/langbench/workloads/subsystems/mini-uv/pypi-backtrack.json.xz
COPY workloads/subsystems/mini-uv/oracle/boundary.lock /opt/langbench/workloads/subsystems/mini-uv/oracle/boundary.lock
COPY workloads/subsystems/mini-uv/oracle/crates-100.lock /opt/langbench/workloads/subsystems/mini-uv/oracle/crates-100.lock
COPY workloads/subsystems/mini-uv/oracle/pypi-100.lock /opt/langbench/workloads/subsystems/mini-uv/oracle/pypi-100.lock
COPY workloads/subsystems/mini-uv/oracle/pypi-backtrack.lock /opt/langbench/workloads/subsystems/mini-uv/oracle/pypi-backtrack.lock
COPY workloads/subsystems/mini-wasm/bench.py /opt/langbench/workloads/subsystems/mini-wasm/bench.py
COPY workloads/subsystems/mini-wasm/spec.mw.z /opt/langbench/workloads/subsystems/mini-wasm/spec.mw.z
COPY workloads/subsystems/mini-wasm/spec.expected.z /opt/langbench/workloads/subsystems/mini-wasm/spec.expected.z
COPY workloads/subsystems/mini-wasm/coremark.mw.z /opt/langbench/workloads/subsystems/mini-wasm/coremark.mw.z
COPY workloads/subsystems/mini-wasm/coremark.expected.z /opt/langbench/workloads/subsystems/mini-wasm/coremark.expected.z
COPY workloads/subsystems/mini-wasm/polybench-30.mw.z /opt/langbench/workloads/subsystems/mini-wasm/polybench-30.mw.z
COPY workloads/subsystems/mini-wasm/polybench-30.expected.z /opt/langbench/workloads/subsystems/mini-wasm/polybench-30.expected.z
COPY workloads/subsystems/mini-wasm/algorithms-45.mw.z /opt/langbench/workloads/subsystems/mini-wasm/algorithms-45.mw.z
COPY workloads/subsystems/mini-wasm/algorithms-45.expected.z /opt/langbench/workloads/subsystems/mini-wasm/algorithms-45.expected.z
COPY workloads/subsystems/mini-wasm/systems-25.mw.z /opt/langbench/workloads/subsystems/mini-wasm/systems-25.mw.z
COPY workloads/subsystems/mini-wasm/systems-25.expected.z /opt/langbench/workloads/subsystems/mini-wasm/systems-25.expected.z
RUN python3 /opt/langbench/env/extras.py prepare
USER user
WORKDIR /workspace
