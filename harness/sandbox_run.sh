#!/usr/bin/env bash
# Run exactly one committed revision and collect into a new local directory.
set -euo pipefail

# Parse the complete launch and verification path before the long-running
# command. A checkout can change while that command is running.
main() {
    if (( $# < 1 )); then
        echo 'usage: harness/sandbox_run.sh DIRECTORY [ROUNDS] [WORKLOAD ...]' >&2
        exit 2
    fi
    repo=$(git rev-parse --show-toplevel)
    checkout=$(git -C "$repo" rev-parse --verify HEAD)
    revision=$(git -C "$repo" rev-parse --verify --end-of-options "${LANGBENCH_REVISION:-$checkout}^{commit}")
    out=$1
    shift
    rounds=${1:-25}
    if (( $# )); then shift; fi
    [[ ! -e $out ]] || { echo "Destination exists: $out" >&2; exit 2; }
    mkdir -p -- "$(dirname -- "$out")"
    snapshot=$(mktemp -d)
    id=
    trap 'if [[ -n $id ]]; then docker rm -f "$id" >/dev/null || true; fi; rm -rf -- "$snapshot"' EXIT
    replay=$revision
    # The first pilot predates the standalone verifier.
    if [[ -z $(git -C "$repo" ls-tree --name-only "$replay" harness/verify_results.py) ]]; then
        replay=$checkout
    fi
    git -C "$repo" archive "$replay" harness | LC_ALL=C tar -xf - -C "$snapshot"
    [[ -f $snapshot/harness/verify_results.py ]]
    if [[ -n ${LANGBENCH_ADAPTER:-} ]]; then
        "$LANGBENCH_ADAPTER" "$repo" "$revision" "$out" "$rounds" "$@"
    else
        tag=${LANGBENCH_IMAGE:-}
        if [[ -z $tag ]]; then
            if docker image inspect lang-speed-bench:full >/dev/null 2>&1; then
                tag=lang-speed-bench:full
            elif docker image inspect ghcr.io/shomvel/lang-speed-bench:full >/dev/null 2>&1; then
                tag=ghcr.io/shomvel/lang-speed-bench:full
            else
                echo "No benchmark image found locally. Run './bench image pull' or './bench image build' first." >&2
                exit 1
            fi
        fi
        image=$(docker image inspect -f '{{.Id}}' "$tag")
        if [[ -n ${LANGBENCH_IMAGE_ID:-} && "$image" != "$LANGBENCH_IMAGE_ID" ]]; then
            echo "Unexpected image ID: $image" >&2
            exit 1
        fi
        args=(python3 -Bu harness/run_all.py --revision "$revision" --rounds "$rounds")
        if [[ ${LANGBENCH_RUNTIMES:-0} == 1 ]]; then args+=(--runtimes); fi
        if (( $# )); then args+=(--workloads "$@"); fi
        id=$(docker create --platform linux/amd64 --network none --cpuset-cpus 0-7 \
             --memory 16g --memory-swap 16g --env LANGBENCH_NETWORK=offline \
             --workdir /workspace "$image" "${args[@]}")
        [[ $(docker inspect -f '{{.HostConfig.NetworkMode}}' "$id") == none ]]
        git -C "$repo" archive "$revision" | docker cp - "$id:/workspace"
        docker start -a "$id"
        [[ $(docker inspect -f '{{.State.ExitCode}}' "$id") == 0 ]]
        docker cp "$id:/workspace/out" "$out"
        docker rm "$id" >/dev/null
        id=
    fi
    python3 -B "$snapshot/harness/verify_results.py" "$out" --revision "$revision" --rounds "$rounds"
    # Do not attempt another read at the old EOF if the file grew in place.
    exit 0
}

main "$@"
