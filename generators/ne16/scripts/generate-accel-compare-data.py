#!/usr/bin/env python3
"""Generate the NE16 vs Gemmini layer suite (tests/accel-compare).

Every layer is a valid (unpadded) stride-1 convolution with 8-bit weights,
square output, small enough to fit NE16's 64 KiB scratchpad in one job. For
each layer this writes <layer>_ne16.c and <layer>_gemmini.c, each defining one
layer descriptor with its own data and bit-exact expected output:

* NE16: uint8 input, int8 weights offset by -128 and unrolled into bit planes,
  32-bit per-channel scale, int32 bias, ReLU, right shift, uint8 output (the
  pulp-nnx reference model).
* Gemmini: int8 input, int8 weights (HWIO), int32 bias, float power-of-two
  scale with round-to-nearest-even, int8 saturation and ReLU (gemmini_params.h
  ACC_SCALE semantics).

The output data is timing-independent; values only serve the correctness check.
"""

import argparse
from pathlib import Path

import numpy as np

# name, kernel, output size, input channels, output channels, why
LAYERS = [
    ("c3_ideal", 3, 12, 64, 64, "3x3 ideal for both: spatial multiple of 3, Ki/Ko multiples of 16/32/64"),
    ("c3_k32", 3, 12, 32, 32, "3x3 mid-size, all dimensions aligned"),
    ("c3_ko48", 3, 12, 16, 48, "3x3 shaped like the DORY layer: Ki=16, Ko=48 (NE16 second Ko block half used)"),
    ("c3_ko16", 3, 12, 32, 16, "3x3 with Ko=16: half of NE16's 32 output lanes, all of Gemmini's 16 columns"),
    ("c3_ko8", 3, 12, 32, 8, "3x3 with Ko=8: bad for both (NE16 8/32 lanes, Gemmini 8/16 columns)"),
    ("c3_rgb", 3, 24, 3, 32, "first layer: Ki=3 (NE16 3/16 input lanes, Gemmini K=27)"),
    ("c3_odd", 3, 10, 32, 64, "output 10x10: NE16 computes 12x12 in 3x3 blocks (69% spatial use)"),
    ("p1_ideal", 1, 12, 128, 128, "1x1 pointwise, wide channels: Gemmini's best case"),
    ("p1_k32", 1, 12, 32, 64, "1x1 pointwise, mid-size"),
    ("p1_thin", 1, 12, 16, 32, "1x1 thin: one input block, little reuse"),
    # Batch-1 matrix-vector (one output pixel): each weight is used once, so
    # these measure weight-streaming bandwidth, as in xLSTM inference.
    ("mv_128", 1, 1, 128, 128, "matrix-vector 128x128 (16 KiB weights, no reuse)"),
    ("mv_192", 1, 1, 192, 192, "matrix-vector 192x192 (36 KiB weights, no reuse)"),
    ("mv_tall", 1, 1, 128, 384, "matrix-vector 128 -> 384, like a gate projection (48 KiB weights)"),
    ("mv_768", 1, 1, 768, 768, "matrix-vector 768x768, an mLSTM projection (576 KiB weights; Gemmini only)"),
    ("mv_ffn", 1, 1, 768, 2112, "matrix-vector 768 -> 2112, the mLSTM FFN up-projection (1.5 MiB weights; Gemmini only)"),
]

# Tiled suite: the Gemmini side of tests/ne16-dory-suite, same shapes as the
# DORY-generated NE16 layers. 3x3 layers are same-padded; the last field is the
# padding. NE16 runs these through DORY (import-dory-ne16-suite.py).
SUITE_LAYERS = [
    ("dory48", 3, 32, 16, 48, "integration layer (DORY check)", 1),
    ("r8_conv1", 3, 64, 3, 16, "ResNet-8 first layer at 64x64", 1),
    ("r8_stack1", 3, 64, 16, 16, "ResNet-8 stage 1 at 64x64", 1),
    ("r8_stack2", 3, 32, 32, 32, "ResNet-8 stage 2 at 64x64", 1),
    ("r8_widen", 3, 32, 32, 64, "ResNet-8 stage 2, widened", 1),
    ("r8_stack3", 3, 16, 64, 64, "ResNet-8 stage 3 at 64x64", 1),
    ("mn_pw2", 1, 48, 32, 64, "MobileNetV1-0.5 pointwise, early", 0),
    ("mn_pw5", 1, 24, 128, 128, "MobileNetV1-0.5 pointwise, middle", 0),
    ("mn_pw7", 1, 12, 256, 256, "MobileNetV1-0.5 pointwise, late", 0),
    ("ad_fc_in", 1, 1, 640, 128, "anomaly-detection autoencoder input layer", 0),
    ("ad_fc_out", 1, 1, 128, 640, "anomaly-detection autoencoder output layer", 0),
    ("fc_768", 1, 1, 768, 768, "large fully connected layer", 0),
]
LAYERS = [layer + (0,) for layer in LAYERS] + SUITE_LAYERS

# Too large for NE16's 64 KiB scratchpad in one job, or run on NE16 through
# DORY: only Gemmini sources.
SUITE_NAMES = {layer[0] for layer in SUITE_LAYERS}
GEMMINI_ONLY = {"mv_768", "mv_ffn"} | {layer[0] for layer in SUITE_LAYERS}

NE16_SCRATCH = 64 * 1024
CIN_SUBTILE = 16


def weight_unroll(weight, bits=8):
    """(Cout, Cin, H, W) uint8 -> NE16 layout (Cout, Cin_major, Bits, H*W, 2 bytes)."""
    cout, cin, h, w = weight.shape
    cin_major = -(-cin // CIN_SUBTILE)
    weight = np.pad(weight, ((0, 0), (0, cin_major * CIN_SUBTILE - cin), (0, 0), (0, 0)))
    weight = weight.reshape(cout, cin_major, CIN_SUBTILE, h * w, 1)
    weight = np.unpackbits(weight, axis=-1, count=bits, bitorder="little")
    weight = weight.transpose(0, 1, 4, 3, 2)
    weight = np.stack(np.split(weight, CIN_SUBTILE // 8, axis=-1), axis=-2)
    return np.packbits(weight, axis=-1, bitorder="little").reshape(-1)


def conv(inputs, weight, out):
    """inputs (Hi, Wi, Ki), weight (Ko, Ki, K, K) -> int64 (out, out, Ko)."""
    k = weight.shape[2]
    acc = np.zeros((out, out, weight.shape[0]), dtype=np.int64)
    x = inputs.astype(np.int64)
    for ky in range(k):
        for kx in range(k):
            acc += x[ky:ky + out, kx:kx + out, :] @ weight[:, :, ky, kx].T.astype(np.int64)
    return acc


def pick_shift(values, target_bits):
    positive = values[values > 0]
    if positive.size == 0:
        return 0
    return max(0, int(np.ceil(np.log2(positive.std() / 2 ** (target_bits - 1)))))


def c_array(ctype, name, values):
    lines = [f"static const {ctype} {name}[{len(values)}] __attribute__((aligned(64))) = {{"]
    for start in range(0, len(values), 16):
        lines.append("    " + ", ".join(str(int(v)) for v in values[start:start + 16]) + ",")
    lines.append("};")
    return "\n".join(lines)


def align(value, alignment=64):
    return (value + alignment - 1) // alignment * alignment


def ne16_source(name, k, out, ki, ko, rng):
    hi = out + k - 1
    inputs = rng.integers(0, 256, size=(hi, hi, ki), dtype=np.int64)
    weight = rng.integers(-128, 128, size=(ko, ki, k, k), dtype=np.int64)
    scale = rng.integers(1, 16, size=ko, dtype=np.int64)
    bias = rng.integers(-(2**12), 2**12, size=ko, dtype=np.int64)

    acc = conv(inputs, weight, out)
    acc = ((acc + 2**31) % 2**32) - 2**31
    scaled = np.clip(acc * scale, -(2**31), 2**31 - 1)
    relu = np.maximum(((scaled + bias + 2**31) % 2**32) - 2**31, 0)
    shift = pick_shift(relu, 8)
    expected = np.clip(relu >> shift, 0, 255)

    packed = weight_unroll((weight + 128).astype(np.uint8))
    params = np.concatenate([scale, bias])  # 32-bit scale then bias, one DMA
    offsets = {}
    cursor = 0
    for part, size in (("input", inputs.size), ("weights", packed.size),
                       ("params", 8 * ko), ("output", expected.size)):
        offsets[part] = cursor
        cursor = align(cursor + size)
    assert cursor <= NE16_SCRATCH, f"{name} needs {cursor} B of scratchpad"

    return "\n".join([
        '#include "accel_compare.h"', "",
        c_array("uint8_t", "input", inputs.reshape(-1)),
        c_array("uint8_t", "weights", packed),
        c_array("int32_t", "params", params),
        c_array("uint8_t", "expected", expected.reshape(-1)),
        "",
        "const ne16_compare_layer_t ne16_compare_layer = {",
        f'    "{name}", {k}, {out}, {ki}, {ko}, {shift},',
        "    input, sizeof(input), weights, sizeof(weights), params, sizeof(params), expected,",
        f"    {offsets['input']}, {offsets['weights']}, {offsets['params']}, {offsets['output']},",
        "};", ""])


def gemmini_source(name, k, out, ki, ko, rng, pad=0):
    hi = out + k - 1 - 2 * pad
    inputs = rng.integers(-128, 128, size=(hi, hi, ki), dtype=np.int64)
    weight = rng.integers(-128, 128, size=(ko, ki, k, k), dtype=np.int64)
    bias = rng.integers(-(2**12), 2**12, size=ko, dtype=np.int64)

    padded = np.pad(inputs, ((pad, pad), (pad, pad), (0, 0)))
    acc = conv(padded, weight, out) + bias
    shift = pick_shift(np.maximum(acc, 0), 8)
    scaled = np.rint(acc.astype(np.float64) / 2**shift)  # exact for power-of-two scales
    expected = np.maximum(np.clip(scaled, -128, 127), 0)

    hwio = weight.transpose(2, 3, 1, 0)  # (K, K, Ki, Ko): Gemmini's [patch][out]
    return "\n".join([
        '#include "accel_compare.h"', "",
        c_array("int8_t", "input", inputs.reshape(-1)),
        c_array("int8_t", "weights", hwio.reshape(-1)),
        c_array("int32_t", "bias", bias),
        c_array("int8_t", "expected", expected.reshape(-1)),
        "",
        "const gemmini_compare_layer_t gemmini_compare_layer = {",
        f'    "{name}", {k}, {out}, {ki}, {ko}, {shift},',
        f"    input, weights, bias, expected, {pad},",
        "};", ""])


HEADER = """#ifndef ACCEL_COMPARE_H
#define ACCEL_COMPARE_H

#include <stddef.h>
#include <stdint.h>

/* One NE16 job: uint8 activations, 8-bit weights in NE16's bit-plane layout,
 * params = 32-bit scale[ko] followed by int32 bias[ko]. Offsets are scratchpad
 * byte offsets chosen by the generator. */
typedef struct {
  const char *name;
  uint32_t kernel, out, ki, ko, shift;
  const uint8_t *input;
  size_t input_bytes;
  const uint8_t *weights;
  size_t weight_bytes;
  const int32_t *params;
  size_t param_bytes;
  const uint8_t *expected;
  uint32_t input_offset, weights_offset, params_offset, output_offset;
} ne16_compare_layer_t;

/* One Gemmini layer: int8 NHWC input, int8 HWIO weights, int32 bias. */
typedef struct {
  const char *name;
  uint32_t kernel, out, ki, ko, shift;
  const int8_t *input;
  const int8_t *weights;
  const int32_t *bias;
  const int8_t *expected;
  uint32_t padding; /* zero padding on each side; input is out + kernel - 1 - 2*padding */
} gemmini_compare_layer_t;

extern const ne16_compare_layer_t ne16_compare_layer;
extern const gemmini_compare_layer_t gemmini_compare_layer;

#endif
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "accel_compare.h").write_text(HEADER)
    lines = []
    for index, (name, k, out, ki, ko, why, pad) in enumerate(LAYERS):
        rng = np.random.default_rng(index)
        if name not in SUITE_NAMES:
            continue  # earlier single-job layers; kept so the seeds stay the same
        if name not in GEMMINI_ONLY:
            (args.output_dir / f"{name}_ne16.c").write_text(ne16_source(name, k, out, ki, ko, rng))
        (args.output_dir / f"{name}_gemmini.c").write_text(
            gemmini_source(name, k, out, ki, ko, rng, pad))
        lines.append(f"{name}\t{k}x{k}\tout={out}x{out}\tki={ki}\tko={ko}\t{why}")
    (args.output_dir / "layers.txt").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
