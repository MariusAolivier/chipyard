########################################################################################################################
# file:  CMakeLists.txt
#
# usage: 
#   Edit "VARIABLES"-section to suit project requirements.
#   Build instructions:
#     cmake -S ./ -B ./build/ -D CMAKE_BUILD_TYPE=Debug
#     cmake --build ./build/ --target all
#   Cleaning:
#     cmake --build ./build/ --target clean
########################################################################################################################
cmake_minimum_required(VERSION 3.10)

project(chipyard-tests LANGUAGES C CXX)


#################################
# RISCV Toolchain
#################################

set(CMAKE_SYSTEM_NAME         "Generic" CACHE STRING "")
set(CMAKE_SYSTEM_PROCESSOR    "riscv"   CACHE STRING "")

set(TOOLCHAIN_PREFIX    "riscv64-unknown-elf-")

set(CMAKE_AR            "${TOOLCHAIN_PREFIX}ar")
set(CMAKE_ASM_COMPILER  "${TOOLCHAIN_PREFIX}gcc")
set(CMAKE_C_COMPILER    "${TOOLCHAIN_PREFIX}gcc")
set(CMAKE_CXX_COMPILER  "${TOOLCHAIN_PREFIX}g++")
set(CMAKE_LINKER        "${TOOLCHAIN_PREFIX}ld")
set(CMAKE_OBJCOPY       "${TOOLCHAIN_PREFIX}objcopy")
set(CMAKE_OBJDUMP       "${TOOLCHAIN_PREFIX}objdump")
set(CMAKE_SIZE          "${TOOLCHAIN_PREFIX}size")

set(CMAKE_EXECUTABLE_SUFFIX            ".riscv")


#################################
# Flags
#################################

# CPU architecture
set(ARCH                "rv64imafd")
set(ABI                 "lp64d")
set(CMODEL              "medany")
set(ARCH_FLAGS          -march=${ARCH} -mabi=${ABI} -mcmodel=${CMODEL})

# spec
set(SPECS               "htif_nano.specs")
set(SPEC_FLAGS          -specs=${SPECS})

# linker script
set(LINKER_SCRIPT       "htif.ld")

add_compile_options(-std=gnu99)
add_compile_options(-O2 -Wall -Wextra)
add_compile_options(-fno-common -fno-builtin-printf)
add_compile_options(${ARCH_FLAGS})
add_compile_options(${SPEC_FLAGS})

add_link_options(-static)
add_link_options(${SPEC_FLAGS})
add_link_options(-T ${LINKER_SCRIPT})


#################################
# Build
#################################

add_executable(pwm pwm.c)
add_executable(blkdev blkdev.c)
add_executable(accum accum.c)
add_executable(charcount charcount.c)
add_executable(cpp-hello cpp-hello.cpp)
add_executable(nic-loopback nic-loopback.c)
add_executable(big-blkdev big-blkdev.c)
add_executable(pingd pingd.c)
add_executable(streaming-passthrough streaming-passthrough.c)
add_executable(streaming-fir streaming-fir.c)
add_executable(nvdla nvdla.c)
add_executable(spiflashread spiflashread.c)
add_executable(spiflashwrite spiflashwrite.c)
add_executable(fft fft.c)
add_executable(gcd gcd.c)
add_executable(hello hello.c)
add_executable(mt-hello mt-hello.c)
# NE16 smoke tests: one 1x1 and one 3x3 convolution through the driver.
add_executable(ne16-conv ne16-conv.c ne16_driver.c)
add_executable(ne16-conv3x3 ne16-conv3x3.c ne16_driver.c)

# NE16 vs Gemmini layer suite. NE16 runs each layer through DORY's generated
# tiling (tests/ne16-dory-suite, imported by
# generators/ne16/scripts/import-dory-ne16-suite.py) as
# ne16-dory-suite-<layer>-serial (DMA idle while NE16 computes: compute time)
# and ne16-dory-suite-<layer>-load-first (overlapped: end to end). Gemmini runs
# the same layers with its own tiler as gemmini-compare-<layer>.
set(NE16_DORY_SUITE_LAYERS dory48 r8_conv1 r8_stack1 r8_stack2 r8_widen r8_stack3
    mn_pw2 mn_pw5 mn_pw7 ad_fc_in ad_fc_out fc_768)
foreach(layer ${NE16_DORY_SUITE_LAYERS})
  foreach(schedule_pair "serial;0" "load-first;1")
    list(GET schedule_pair 0 schedule)
    list(GET schedule_pair 1 schedule_id)
    set(target ne16-dory-suite-${layer}-${schedule})
    add_executable(${target}
        ne16-dory-suite.c
        ne16-dory-suite/recorder.c
        ne16-dory-suite/${layer}/layer_data.c
        ne16_driver.c
        ne16_dma.c
        dory_ne16_compat/pulp_nnx.c
        dory_ne16_compat/pulp_nnx_util.c
        dory_ne16_compat/dory_dma.c
        dory_ne16_compat/dory_pipeline.c)
    target_include_directories(${target} BEFORE PRIVATE
        dory_ne16_compat
        ne16-dory-suite/${layer}
        ne16-dory-suite
        ${CMAKE_CURRENT_SOURCE_DIR})
    target_include_directories(${target} SYSTEM PRIVATE
        ne16-dory-generated-layer/upstream/inc)
    target_compile_definitions(${target} PRIVATE DORY_SUITE_SCHEDULE=${schedule_id})
    target_compile_options(${target} PRIVATE -include stdio.h)
  endforeach()
  add_executable(gemmini-compare-${layer}
      gemmini-compare.c
      accel-compare/${layer}_gemmini.c)
  target_include_directories(gemmini-compare-${layer} PRIVATE
      accel-compare
      ${CMAKE_CURRENT_SOURCE_DIR}/../generators/gemmini/software/gemmini-rocc-tests)
  target_compile_definitions(gemmini-compare-${layer} PRIVATE BAREMETAL)
  target_compile_options(gemmini-compare-${layer} PRIVATE -w)
  target_link_libraries(gemmini-compare-${layer} m)
endforeach()
add_executable(symmetric symmetric.c)
add_executable(ctc-test ctc-test.c)
add_executable(multi-ctc-test multi-ctc-test.c)
add_executable(triple-chiplet triple-chiplet.c)

#################################
# Disassembly
#################################

# Add a target to generate all disassemblies
add_custom_target(dump ALL)

# Function to add disassembly target for an executable
function(add_dump_target target_name)
    add_custom_target(${target_name}-dump
        BYPRODUCTS ${CMAKE_BINARY_DIR}/${target_name}.dump
        COMMAND ${CMAKE_OBJDUMP} -D $<TARGET_FILE:${target_name}> > ${CMAKE_BINARY_DIR}/${target_name}.dump
        DEPENDS ${target_name}
        COMMENT "Generating disassembly for ${target_name}"
    )
    add_dependencies(${target_name}-dump ${target_name})
    add_dependencies(dump ${target_name}-dump)
endfunction()

add_dump_target(pwm)
add_dump_target(blkdev)
add_dump_target(accum)
add_dump_target(charcount)
add_dump_target(cpp-hello)
add_dump_target(nic-loopback)
add_dump_target(big-blkdev)
add_dump_target(pingd)
add_dump_target(streaming-passthrough)
add_dump_target(streaming-fir)
add_dump_target(nvdla)
add_dump_target(spiflashread)
add_dump_target(spiflashwrite)
add_dump_target(fft)
add_dump_target(gcd)
add_dump_target(hello)
add_dump_target(mt-hello)
add_dump_target(symmetric)
add_dump_target(ctc-test)
add_dump_target(multi-ctc-test)
add_dump_target(triple-chiplet)
add_dump_target(ne16-conv)
add_dump_target(ne16-conv3x3)


# Add custom command to generate spiflash.img from spiflash.py
add_custom_command(
    OUTPUT ${CMAKE_BINARY_DIR}/spiflash.img
    COMMAND python3 ${CMAKE_SOURCE_DIR}/spiflash.py --outfile ${CMAKE_SOURCE_DIR}/spiflash.img
    DEPENDS ${CMAKE_SOURCE_DIR}/spiflash.py
    COMMENT "Generating spiflash.img"
)

# Add a target for spiflash.img
add_custom_target(spiflash_img ALL
    DEPENDS ${CMAKE_BINARY_DIR}/spiflash.img
)
