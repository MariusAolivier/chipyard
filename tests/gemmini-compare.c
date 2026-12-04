/*
 * Gemmini side of the NE16 vs Gemmini layer suite (tests/accel-compare). Runs
 * one layer DRAM to DRAM with Gemmini's own tiler (weight-stationary):
 * tiled_conv_auto for 3x3, tiled_matmul_auto for 1x1 (pixels x Ki times
 * Ki x Ko, as conv_perf.c maps 1x1 layers). The output is checked bit-exactly.
 *
 * Gemmini's performance counters split the run: exe_active counts cycles the
 * execute controller feeds rows into the array (strict compute time), ex_busy
 * counts every cycle it holds a command (compute plus gaps between commands),
 * and the DMA counters give bytes moved and read-DMA active cycles.
 */
#include <stdint.h>
#include <stdio.h>

#include "accel_compare.h"
#include "include/gemmini_testutils.h"

static elem_t output[256 * 1024] __attribute__((aligned(64)));

int main(void) {
  const gemmini_compare_layer_t *layer = &gemmini_compare_layer;
  const uint32_t in = layer->out + layer->kernel - 1u - 2u * layer->padding;
  const uint32_t pixels = layer->out * layer->out;
  const uint32_t output_elems = pixels * layer->ko;
  const acc_scale_t scale = 1.0f / (float)(1u << layer->shift);

  static const size_t events[8] = {
      EXE_ACTIVE_CYCLE,  MAIN_EX_CYCLES,    MAIN_LD_EX_CYCLES,
      MAIN_ST_EX_CYCLES, MAIN_LD_ST_EX_CYCLES, RDMA_BYTES_REC,
      WDMA_BYTES_SENT,   RDMA_ACTIVE_CYCLE};
  gemmini_flush(0);
  for (size_t i = 0; i < 8; ++i) counter_configure(i, events[i]);
  counter_reset();
  uint64_t start = read_cycles();
  if (layer->kernel == 1) {
    tiled_matmul_auto(pixels, layer->ko, layer->ki, layer->input,
                      layer->weights, layer->bias, output, layer->ki,
                      layer->ko, layer->ko, layer->ko, MVIN_SCALE_IDENTITY,
                      MVIN_SCALE_IDENTITY, MVIN_SCALE_IDENTITY, RELU, scale, 0,
                      true, false, false, false, false, 0, WS);
  } else {
    tiled_conv_auto(1, in, in, layer->ki, layer->ko, layer->out, layer->out, 1,
                    1, 1, layer->padding, layer->kernel, false, false, false, false, false,
                    layer->input, layer->weights, layer->bias, output, RELU,
                    scale, 0, 0, 0, WS);
  }
  gemmini_fence();
  uint64_t end = read_cycles();
  uint32_t counts[8];
  for (size_t i = 0; i < 8; ++i) counts[i] = counter_read(i);
  const uint32_t ex_busy = counts[1] + counts[2] + counts[3] + counts[4];

  uint32_t errors = 0;
  for (uint32_t i = 0; i < output_elems; ++i) {
    if (output[i] != layer->expected[i]) {
      if (errors < 4) {
        printf("%s: output[%u] hardware=%d expected=%d\n", layer->name, i,
               output[i], layer->expected[i]);
      }
      ++errors;
    }
  }

  const uint32_t macs = pixels * layer->ko * layer->ki * layer->kernel *
                        layer->kernel;
  printf("RESULT accel=gemmini layer=%s kernel=%u out=%u ki=%u ko=%u macs=%u "
         "total=%u exe_active=%u ex_busy=%u rdma_bytes=%u wdma_bytes=%u "
         "rdma_active=%u %s\n",
         layer->name, layer->kernel, layer->out, layer->ki, layer->ko, macs,
         (uint32_t)(end - start), counts[0], ex_busy, counts[5], counts[6],
         counts[7], errors ? "FAIL" : "PASS");
  if (errors) printf("%s: %u of %u outputs differ\n", layer->name, errors,
                     output_elems);
  return errors != 0;
}
