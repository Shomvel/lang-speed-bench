# Build from the repository root after building env/Dockerfile as lang-speed-bench:v1.
ARG BASE=lang-speed-bench:v1
FROM ${BASE}
USER root
COPY env/extras.py /opt/langbench/env/extras.py
COPY workloads/atomic/bfs/bench.py /opt/langbench/workloads/atomic/bfs/bench.py
COPY workloads/atomic/btree/bench.py /opt/langbench/workloads/atomic/btree/bench.py
COPY workloads/atomic/cdcl-sat/bench.py /opt/langbench/workloads/atomic/cdcl-sat/bench.py
COPY workloads/atomic/cdcl-sat/3col60_5_9.rup /opt/langbench/workloads/atomic/cdcl-sat/3col60_5_9.rup
COPY workloads/atomic/raster2d/bench.py /opt/langbench/workloads/atomic/raster2d/bench.py
RUN python3 /opt/langbench/env/extras.py prepare
USER user
WORKDIR /workspace
