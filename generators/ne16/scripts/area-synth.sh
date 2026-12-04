#!/usr/bin/env bash
# Out-of-context Vivado synthesis of NE16, Gemmini and a plain Rocket SoC for
# area comparisons. Run from a login node only as "submit"; the other
# subcommands run inside the Slurm jobs that "submit" creates.
#
#   area-synth.sh submit              generate RTL, then synthesize every config
#   area-synth.sh generate            elaborate every config to Verilog
#   area-synth.sh synth <config> <dsp|nodsp>
#
# RTL goes to sims/verilator/generated-src-area, so the simulator's
# generated-src is left alone. Reports go to generators/ne16/build/area.
set -euo pipefail

ne16_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
chipyard_root=$(cd "$ne16_root/../.." && pwd)
gen_name=generated-src-area
gen_root="$chipyard_root/sims/verilator/$gen_name"
out_root="$ne16_root/build/area"
vivado_root=/cluster/projects/itea_lille-ie-idi/opt/Xilinx-2024/Vivado/2024.2
slurm=(--partition=CPUQ --account=share-ie-idi)

configs=(RocketConfig NE16RocketConfig GemminiRocketConfig
         SmallMemGemminiRocketConfig)

collateral() {
  echo "$gen_root/chipyard.harness.TestHarness.$1/gen-collateral"
}

generate() {
  cd "$chipyard_root"
  # Conda must come before env.sh, and neither tolerates nounset.
  set +u
  source /cluster/work/mariusao/miniforge3/etc/profile.d/conda.sh
  source env.sh
  set -u
  # The login node's /run/user directory is not accessible on compute nodes.
  export XDG_RUNTIME_DIR=/tmp/$USER-runtime-${SLURM_JOB_ID:-$$}
  mkdir -p "$XDG_RUNTIME_DIR" && chmod 700 "$XDG_RUNTIME_DIR"
  # Elaborating Gemmini rewrites the software header; keep the one the
  # benchmarks are compiled against.
  header=generators/gemmini/software/gemmini-rocc-tests/include/gemmini_params.h
  cp "$header" "$out_root/gemmini_params.h.orig"
  trap 'cp "$out_root/gemmini_params.h.orig" "$chipyard_root/$header"' EXIT
  for config in "${configs[@]}"; do
    make -C sims/verilator verilog CONFIG="$config" generated_src_name=$gen_name
  done
  cp "$(bash "$ne16_root/scripts/prepare-rtl.sh" --vivado)" "$out_root/ne16-vivado.tcl"
}

synth() {
  local config=$1 mode=$2
  local dir; dir=$(collateral "$config")
  local filelist="$dir/../chipyard.harness.TestHarness.$config.top.f"
  local out="$out_root/$config-$mode"
  local manifest=""
  [[ $config == NE16* ]] && manifest="$out_root/ne16-vivado.tcl"
  source "$vivado_root/settings64.sh"
  mkdir -p "$out"
  cd "$out"
  vivado -mode batch -nojournal -log "$out/vivado.log" \
    -source "$ne16_root/scripts/area-synth.tcl" \
    -tclargs "$dir" "$filelist" "$out" "$mode" $manifest
}

submit() {
  mkdir -p "$out_root/logs"
  local gen
  gen=$(sbatch --parsable "${slurm[@]}" --time=04:00:00 --cpus-per-task=8 \
    --mem=48G --job-name=area-generate \
    --output="$out_root/logs/generate-%j.out" \
    --wrap="bash '$0' generate")
  echo "generate: $gen"
  for config in "${configs[@]}"; do
    for mode in dsp nodsp; do
      [[ $config == RocketConfig && $mode == nodsp ]] && continue
      local job
      job=$(sbatch --parsable "${slurm[@]}" --dependency=afterok:$gen \
        --time=08:00:00 --cpus-per-task=8 --mem=64G \
        --job-name="area-$config-$mode" \
        --output="$out_root/logs/$config-$mode-%j.out" \
        --wrap="bash '$0' synth $config $mode")
      echo "$config $mode: $job"
    done
  done
}

mkdir -p "$out_root"
case ${1:-} in
  submit) submit ;;
  generate) generate ;;
  synth) synth "$2" "$3" ;;
  *) sed -n 2,11p "$0"; exit 1 ;;
esac
