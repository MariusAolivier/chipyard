/* Records the job sequence of a DORY-generated NE16 layer.
 *
 * This file compiles DORY's generated BNReluConvolution0.c unchanged and runs
 * only its loader worker, with a few calls redirected by macros:
 *
 *   - the DMA calls record the transfer instead of queueing it, so the loads
 *     of every tile follow DORY's own transfer flags (weights only when the
 *     output-channel group changes, input only when the spatial tile does);
 *   - the monitors are no-ops, so the loader runs through all tiles without
 *     waiting for an executer or storer;
 *   - the end of each loader step records the NE16 task DORY built with
 *     execute_prepare and the store descriptor from store_prepare.
 *
 * The tile shapes, L1 buffer addresses, task configuration and DMA addresses
 * are therefore exactly DORY's. Only the mapping of a DORY transfer onto our
 * DMA descriptor is ours (suite_translate): strided on the DRAM side and packed
 * in L1, as on GAP9, with contiguous runs merged into longer lines. */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "pmsis.h"
#include "pulp_nnx.h"
#include "pulp_nnx_util.h"
#include "network.h"
#include "net_utils.h"
#include "dory_dma.h"
#include "dory_get_tile.h"
#include "tile_status.h"
#include "execute.h"
#include "monitor.h"
#include "dory_pipeline.h"
#include "dory_suite.h"

static dory_pipeline_job_t *suite_jobs;
static uint32_t suite_max, suite_count;
static int suite_error;

static void suite_load(DmaTransferConf conf, int one_d);
static void suite_mark(const char *which, int i_buff);

/* Only the loader runs: the fork calls the worker once, as core 0. */
#define pi_core_id() 0
#define pi_cl_team_fork(cores, entry, args) \
  ((void)(cores), ((void (*)(void *))(entry))(args))
#define monitor_init(monitor, size) 0
#define monitor_term(monitor) ((void)0)
#define monitor_produce_begin(monitor) ((void)0)
#define monitor_consume_begin(monitor) ((void)0)
#define monitor_consume_end(monitor) ((void)0)
#define monitor_produce_end(monitor) suite_mark(#monitor, i_buff)
#define dma_transfer_async(conf) suite_load(conf, 0)
#define dma_transfer_3d_async(conf) suite_load(conf, 0)
#define dma_transfer_2d_async(conf) suite_load(conf, 0)
#define dma_transfer_1d_async(conf) suite_load(conf, 1)
#define dma_transfer_create() ((DmaTransfer){0})
#define dma_transfer_wait(transfer) ((void)(transfer))
#define execute_async(task) ((void)(task))
#define execute_wait(task) ((void)(task))
#define nnx_init(max_stall) ((void)(max_stall))

#include "BNReluConvolution0.c"

static int suite_translate(const DmaTransferConf *c, int one_d,
                           ne16_dma_config_t *out) {
  if (c->length_1d_copy <= 0 ||
      (c->dir != DORY_DMA_DIR_EXT2LOC && c->dir != DORY_DMA_DIR_LOC2EXT))
    return NE16_DMA_EINVAL;
  uint32_t line = (uint32_t)c->length_1d_copy, rows = 1, planes = 1;
  uint32_t ext_row = line, ext_plane = line;
  if (!one_d) {
    rows = c->number_of_1d_copies > 0 ? (uint32_t)c->number_of_1d_copies : 1u;
    planes = c->number_of_2d_copies > 0 ? (uint32_t)c->number_of_2d_copies : 1u;
    ext_row = c->stride_1d > 0 ? (uint32_t)c->stride_1d : line;
    ext_plane = c->stride_2d > 0 ? (uint32_t)c->stride_2d : ext_row * rows;
  }
  /* L1 holds the tile packed; merge runs that are contiguous in DRAM too. */
  if (rows > 1 && ext_row == line) {
    line *= rows;
    rows = 1;
  }
  if (rows == 1 && planes > 1 && ext_plane == line) {
    line *= planes;
    planes = 1;
  }
  if (rows == 1) ext_row = line;
  if (planes == 1) ext_plane = line * rows;
  const uint32_t loc_row = line, loc_plane = line * rows;
  const int load = c->dir == DORY_DMA_DIR_EXT2LOC;
  *out = (ne16_dma_config_t){
      .src = load ? c->ext : c->loc, .dst = load ? c->loc : c->ext,
      .line_bytes = line, .rows = rows, .planes = planes,
      .src_row_stride = load ? ext_row : loc_row,
      .dst_row_stride = load ? loc_row : ext_row,
      .src_plane_stride = load ? ext_plane : loc_plane,
      .dst_plane_stride = load ? loc_plane : ext_plane};
  return ne16_dma_validate(out);
}

static void suite_load(DmaTransferConf conf, int one_d) {
  if (suite_error) return;
  if (suite_count >= suite_max) { suite_error = -1; return; }
  dory_pipeline_job_t *job = &suite_jobs[suite_count];
  if (job->load_count >= 4 || conf.dir != DORY_DMA_DIR_EXT2LOC) {
    suite_error = -2;
    return;
  }
  if (suite_translate(&conf, one_d, &job->loads[job->load_count]) != 0) {
    suite_error = -3;
    return;
  }
  job->load_count++;
}

/* The loader ends a tile with produce_end(input) after its loads and task,
 * then produce_end(store_conf) after store_prepare. */
static void suite_mark(const char *which, int i_buff) {
  if (suite_error || suite_count >= suite_max) return;
  if (strcmp(which, "monitor.input") == 0) {
    memcpy(&suite_jobs[suite_count].task, &nnx_tasks[i_buff],
           sizeof(suite_jobs[suite_count].task));
  } else if (strcmp(which, "monitor.store_conf") == 0) {
    if (suite_translate(&store_conf[i_buff], 0,
                        &suite_jobs[suite_count].store) != 0) {
      suite_error = -4;
      return;
    }
    suite_count++;
  }
}

int dory_suite_record(const layer_args_t *args, dory_pipeline_job_t *jobs,
                      uint32_t max_jobs) {
  suite_jobs = jobs;
  suite_max = max_jobs;
  suite_count = 0;
  suite_error = 0;
  memset(jobs, 0, sizeof(*jobs) * max_jobs);
  BNReluConvolution0((void *)args);
  if (suite_error) return suite_error;
  if (dory_ne16_compat_error() != 0) return -5;
  return (int)suite_count;
}
