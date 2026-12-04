#ifndef ACCEL_COMPARE_H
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
