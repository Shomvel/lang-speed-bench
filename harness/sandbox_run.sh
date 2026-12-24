#!/usr/bin/env bash
# Run exactly one committed revision and collect into a new local directory.
set -euo pipefail
if (( $# < 1 )); then
    echo 'usage: harness/sandbox_run.sh DIRECTORY [ROUNDS] [WORKLOAD ...]' >&2
    exit 2
fi
repo=$(git rev-parse --show-toplevel)
revision=$(git -C "$repo" rev-parse --verify HEAD)
out=$1
shift
rounds=${1:-25}
if (( $# )); then shift; fi
[[ ! -e $out ]] || { echo "Destination exists: $out" >&2; exit 2; }
mkdir -p -- "$(dirname -- "$out")"
if [[ -n ${LANGBENCH_ADAPTER:-} ]]; then
    "$LANGBENCH_ADAPTER" "$repo" "$revision" "$out" "$rounds" "$@"
else
    tag=${LANGBENCH_IMAGE:-lang-speed-bench:full}
    image=$(docker image inspect -f '{{.Id}}' "$tag")
    if [[ -n ${LANGBENCH_IMAGE_ID:-} && "$image" != "$LANGBENCH_IMAGE_ID" ]]; then
        echo "Unexpected image ID: $image" >&2
        exit 1
    fi
    args=(python3 -Bu harness/run_all.py --revision "$revision" --rounds "$rounds")
    if (( $# )); then args+=(--workloads "$@"); fi
    id=$(docker create --platform linux/amd64 --network none --cpuset-cpus 0-7 \
         --memory 16g --memory-swap 16g --env LANGBENCH_NETWORK=offline \
         --workdir /workspace "$image" "${args[@]}")
    trap 'docker rm -f "$id" >/dev/null' EXIT
    [[ $(docker inspect -f '{{.HostConfig.NetworkMode}}' "$id") == none ]]
    git -C "$repo" archive "$revision" | docker cp - "$id:/workspace"
    docker start -a "$id"
    [[ $(docker inspect -f '{{.State.ExitCode}}' "$id") == 0 ]]
    docker cp "$id:/workspace/out" "$out"
    docker rm "$id" >/dev/null
    trap - EXIT
fi
python3 -B "$repo/harness/verify_results.py" "$out" --revision "$revision" --rounds "$rounds"
