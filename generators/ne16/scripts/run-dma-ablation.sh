#!/usr/bin/env bash
# NE16 DMA ablation on Slurm: runs ne16-dory-suite-dory48-load-first (the
# four-tile 32x32x48 DORY layer, double buffered) on simulators that differ only
# in the DMA engine.
#
#   [CONFIGS="NE16Beat1Out1RocketConfig ..."] [BUILD=0] run-dma-ablation.sh
#
#   NE16Beat1Out1RocketConfig    single-beat transfers, one request in flight
#   NE16Burst64Out1RocketConfig  64-byte bursts, one request in flight
#   NE16Beat1Out4RocketConfig    single-beat transfers, four in flight
#   NE16Burst64Out4RocketConfig  64-byte bursts, four in flight (default)
#
# The first job builds the test binary and the first simulator, which also
# assembles the shared Chisel jar; the other simulators then build in
# parallel. BUILD=0 reuses existing simulators. Results land in
# logs/dma-ablation-suite/; summarise them with grep RESULT logs/dma-ablation-suite/*.out.
set -euo pipefail

chipyard_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
configs=(${CONFIGS:-NE16Beat1Out1RocketConfig NE16Burst64Out1RocketConfig NE16Beat1Out4RocketConfig NE16Burst64Out4RocketConfig})
logs=$chipyard_root/logs/dma-ablation-suite
test=ne16-dory-suite-dory48-load-first
mkdir -p "$logs"
env_setup="export XDG_RUNTIME_DIR=$chipyard_root/.java_tmp/xdg && mkdir -p \$XDG_RUNTIME_DIR && source /cluster/work/mariusao/miniforge3/etc/profile.d/conda.sh && cd $chipyard_root && source ./env.sh"
build_sim="CONFIG=\$config MAKEFLAGS=-j16 bash generators/ne16/scripts/build-chipyard-sim.sh"
build_test="cmake -S tests -B tests/build -D CMAKE_BUILD_TYPE=Debug >/dev/null && cmake --build tests/build --target $test --parallel 8"

submit_build() { # config [dependency] [build the test too]
  local config=$1 after=${2:-} test=${3:-}
  sbatch --parsable ${after:+--dependency=afterok:$after} \
    --time=03:00:00 --cpus-per-task=16 --mem=32G --job-name=ne16-dma-build \
    --output="$logs/build-$config-%j.out" \
    --wrap="bash -c '$env_setup && config=$config && ${test:+$build_test && }$build_sim'"
}

submit_run() { # config dependency
  local config=$1 after=${2:-}
  sbatch --parsable ${after:+--dependency=afterok:$after} \
    --time=02:00:00 --cpus-per-task=2 --mem=16G --job-name=ne16-dma-run \
    --output="$logs/run-$config-%j.out" \
    --wrap="bash -c 'cd $chipyard_root && echo CONFIG=$config && timeout 115m sims/verilator/simulator-chipyard.harness-$config +permissive +loadmem=tests/build/$test.riscv +permissive-off tests/build/$test.riscv'"
}

if [ "${BUILD:-1}" = 0 ]; then
  for config in "${configs[@]}"; do echo "$config run=$(submit_run "$config")"; done
  exit 0
fi

first=$(submit_build "${configs[0]}" "" test)
echo "${configs[0]} build=$first run=$(submit_run "${configs[0]}" "$first")"
for config in "${configs[@]:1}"; do
  build=$(submit_build "$config" "$first")
  echo "$config build=$build run=$(submit_run "$config" "$build")"
done
