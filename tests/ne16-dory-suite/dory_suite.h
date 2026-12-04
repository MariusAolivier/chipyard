#ifndef CHIPYARD_DORY_SUITE_H
#define CHIPYARD_DORY_SUITE_H

#include <stdint.h>

#include "dory_pipeline.h"
#include "net_utils.h"

#define DORY_SUITE_MAX_JOBS 64u
/* DORY's L1 starts DORY_SUITE_L1_GUARD bytes into the scratchpad, after a guard
 * for NE16's read-ahead; the importer sizes it per layer (dory_suite_layer.h). */

/* Runs DORY's generated loader for the linked layer and records one job per
 * tile: its NE16 task, the loads DORY issues for it (0 to 4) and its store.
 * Returns the number of jobs, or a negative error. */
int dory_suite_record(const layer_args_t *args, dory_pipeline_job_t *jobs,
                      uint32_t max_jobs);

#endif
