package chipyard

import org.chipsalliance.cde.config.{Config}

// ------------------------------
// Configs with RoCC Accelerators
// ------------------------------

class ReRoCCTestConfig extends Config(
  new rerocc.WithReRoCC ++
  new chipyard.config.WithCharacterCountRoCC ++                // rerocc tile4 is charcnt
  new chipyard.config.WithAccumulatorRoCC ++                   // rerocc tile3 is accum
  new chipyard.config.WithAccumulatorRoCC ++                   // rerocc tile2 is accum
  new chipyard.config.WithAccumulatorRoCC ++                   // rerocc tile1 is accum
  new chipyard.config.WithAccumulatorRoCC ++                   // rerocc tile0 is accum
  new freechips.rocketchip.rocket.WithNHugeCores(1) ++
  new chipyard.config.AbstractConfig)

// Gemmini used in the NE16 comparison: default 16x16 array with its local
// memory cut to NE16's 64 KiB scratchpad (32 KiB scratchpad + 32 KiB
// accumulator) and a 128-bit system bus.
class SmallMemGemminiRocketConfig extends Config(
  new gemmini.DefaultGemminiConfig(gemmini.GemminiConfigs.defaultConfig.copy(
    sp_capacity = gemmini.CapacityInKilobytes(32),
    acc_capacity = gemmini.CapacityInKilobytes(32))) ++
  new freechips.rocketchip.rocket.WithNHugeCores(1) ++
  new chipyard.config.WithSystemBusWidth(128) ++
  new chipyard.config.AbstractConfig)
