/* Tiled-layer benchmark: one DORY-generated NE16 layer, DRAM to DRAM.
 *
 * The jobs (tiles) are recorded from DORY's generated loader before timing
 * (ne16-dory-suite/recorder.c), so the timed loop contains only MMIO and spin
 * waits. DORY_SUITE_SCHEDULE selects one fixed schedule per binary, so every
 * measurement starts with the layer data outside the caches:
 *
 *   0 serial      load k, compute k, store k; nothing overlaps.
 *   1 load-first  dispatch k, load k+1, store k-1, wait for k. DORY's per-tensor
 *                 double buffers make this safe: a transferred tensor of job
 *                 k+1 goes to the buffer job k is not using.
 *
 * The output is checked against DORY's reference after the run. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "dory_suite.h"
#include "dory_suite_layer.h"
#include "ne16_dma.h"
#include "ne16_driver.h"
#include "pulp_nnx.h"

#ifndef DORY_SUITE_SCHEDULE
#define DORY_SUITE_SCHEDULE 1
#endif
#define MAX_POLL UINT32_C(100000000)

static uint8_t output[DORY_SUITE_OUTPUT_BYTES] __attribute__((aligned(64)));
static dory_pipeline_job_t jobs[DORY_SUITE_MAX_JOBS];
static uint32_t job_count;

static uint64_t cycles(void) {
  uint64_t value;
  __asm__ volatile("rdcycle %0" : "=r"(value));
  return value;
}

static int pointer32(const void *pointer, uint32_t *address) {
  uintptr_t value = (uintptr_t)pointer;
  if (value < UINT32_C(0x80000000) || value > UINT32_MAX) return -1;
  *address = (uint32_t)value;
  return 0;
}

static int dma(const ne16_dma_config_t *config) {
  if (ne16_dma_submit(config) != 0) return -1;
  for (uint32_t i = 0; i < MAX_POLL; ++i) {
    int result = ne16_dma_poll();
    if (result != 0) return result == 1 ? 0 : -1;
  }
  return -1;
}

static int load(uint32_t job) {
  for (unsigned int i = 0; i < jobs[job].load_count; ++i)
    if (dma(&jobs[job].loads[i]) != 0) return -1;
  return 0;
}

static int dispatch(uint32_t job) {
  return ne16_submit((const ne16_task_t *)&jobs[job].task) == 0 ? 0 : -1;
}

static int compute_wait(void) {
  return ne16_wait_idle(MAX_POLL) == 0 ? 0 : -1;
}

static int run_serial(void) {
  for (uint32_t k = 0; k < job_count; ++k)
    if (load(k) != 0 || dispatch(k) != 0 || compute_wait() != 0 ||
        dma(&jobs[k].store) != 0)
      return -1;
  return 0;
}

static int run_load_first(void) {
  if (load(0) != 0) return -1;
  for (uint32_t k = 0; k < job_count; ++k) {
    if (dispatch(k) != 0) return -1;
    if (k + 1 < job_count && load(k + 1) != 0) return -1;
    if (k > 0 && dma(&jobs[k - 1].store) != 0) return -1;
    if (compute_wait() != 0) return -1;
  }
  return dma(&jobs[job_count - 1].store);
}

static uint32_t transfer_bytes(const ne16_dma_config_t *config) {
  return config->line_bytes * config->rows * config->planes;
}

int main(void) {
  uint32_t input_address, weights_address, output_address;
  if (pointer32(dory_suite_input, &input_address) != 0 ||
      pointer32(dory_suite_weights, &weights_address) != 0 ||
      pointer32(output, &output_address) != 0) {
    printf("SUITE %s: buffers outside the 32-bit DRAM window\n", DORY_SUITE_NAME);
    return 1;
  }
  const layer_args_t args = {
      .L2_input = input_address,
      .L2_weights = weights_address,
      .L2_output = output_address,
      .L1_buffer = NE16_SCRATCH_BASE + DORY_SUITE_L1_GUARD,
      .padding = NET_UTILS_PAD_TOP | NET_UTILS_PAD_RIGHT |
                 NET_UTILS_PAD_BOTTOM | NET_UTILS_PAD_LEFT,
  };
  dory_ne16_compat_reset_stats();
  int recorded = dory_suite_record(&args, jobs, DORY_SUITE_MAX_JOBS);
  if (recorded != (int)DORY_SUITE_JOBS) {
    printf("SUITE %s: recorded %d jobs, expected %u\n", DORY_SUITE_NAME,
           recorded, DORY_SUITE_JOBS);
    return 1;
  }
  job_count = (uint32_t)recorded;
  uint32_t loads = 0, load_bytes = 0, store_bytes = 0;
  for (uint32_t k = 0; k < job_count; ++k) {
    loads += jobs[k].load_count;
    for (unsigned int i = 0; i < jobs[k].load_count; ++i)
      load_bytes += transfer_bytes(&jobs[k].loads[i]);
    store_bytes += transfer_bytes(&jobs[k].store);
  }

  ne16_reset();
  nnx_init(8);
  ne16_memory_fence();
  uint32_t dma0 = ne16_dma_counter(NE16_DMA_BUSY_CYCLES);
  uint32_t ne160 = ne16_dma_counter(NE16_DMA_NE16_BUSY_CYCLES);
  uint32_t both0 = ne16_dma_counter(NE16_DMA_BOTH_BUSY_CYCLES);
  uint64_t start = cycles();
  int result = DORY_SUITE_SCHEDULE == 0 ? run_serial() : run_load_first();
  uint32_t run = (uint32_t)(cycles() - start);
  uint32_t dma_busy = ne16_dma_counter(NE16_DMA_BUSY_CYCLES) - dma0;
  uint32_t ne16_busy = ne16_dma_counter(NE16_DMA_NE16_BUSY_CYCLES) - ne160;
  uint32_t both = ne16_dma_counter(NE16_DMA_BOTH_BUSY_CYCLES) - both0;
  if (result != 0) {
    printf("SUITE %s failed: dma status=%u error=%u ne16 status=%u\n",
           DORY_SUITE_NAME, ne16_dma_status(), ne16_dma_error(), ne16_status());
    return 1;
  }

  uint32_t errors = 0, first = 0;
  for (uint32_t i = 0; i < sizeof(output); ++i)
    if (output[i] != dory_suite_expected[i] && errors++ == 0) first = i;
  if (errors)
    printf("SUITE %s: %u of %u outputs differ, first at %u: %u expected %u\n",
           DORY_SUITE_NAME, errors, (uint32_t)sizeof(output), first,
           output[first], dory_suite_expected[first]);
  printf("RESULT accel=ne16 layer=%s schedule=%s kernel=%u in=%u ki=%u ko=%u "
         "macs=%u jobs=%u loads=%u load_bytes=%u store_bytes=%u total=%u "
         "ne16_busy=%u dma_busy=%u both_busy=%u %s\n",
         DORY_SUITE_NAME, DORY_SUITE_SCHEDULE == 0 ? "serial" : "load-first",
         DORY_SUITE_KERNEL, DORY_SUITE_SIZE, DORY_SUITE_KI, DORY_SUITE_KO,
         DORY_SUITE_MACS, job_count, loads, load_bytes, store_bytes, run,
         ne16_busy, dma_busy, both, errors ? "FAIL" : "PASS");
  return errors != 0;
}
