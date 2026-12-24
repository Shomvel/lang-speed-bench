# Build context: repository root.
FROM ubuntu:24.04@sha256:2cdbdced2e493da98397988c0b9d4da21e8d4e4294a9bda51ee17d2df95e246a AS tools
COPY env/install-tools.sh /opt/langbench/install-tools.sh
COPY workloads/atomic/http/rust/Cargo.toml /opt/langbench/http/Cargo.toml
COPY workloads/atomic/http/rust/Cargo.lock /opt/langbench/http/Cargo.lock
RUN bash /opt/langbench/install-tools.sh
ENV CARGO_HOME=/opt/cargo CARGO_NET_OFFLINE=true BLOOD_TOOLCHAIN_AUTO=0 BLOOD_TOOLCHAIN=local
USER user
WORKDIR /workspace

FROM tools AS bench
USER root
COPY env/Dockerfile /opt/langbench/env/Dockerfile
COPY env/verify.py /opt/langbench/env/verify.py
COPY env/tools.lock.json /opt/langbench/env/tools.lock.json
RUN python3 /opt/langbench/env/verify.py --capture | cmp - /opt/langbench/env/tools.lock.json
COPY harness/datasets.py /opt/langbench/harness/datasets.py
COPY harness/datasets.lock.json /opt/langbench/harness/datasets.lock.json
RUN python3 /opt/langbench/harness/datasets.py prepare --root /opt/langbench/data
USER user
WORKDIR /workspace
