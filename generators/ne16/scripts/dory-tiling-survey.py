#!/usr/bin/env python3
"""Run the pinned DORY GAP9_NE16 single-layer generator on the tiled layer suite.

For each layer this writes a DORY config, runs layer_generate_ne16.py in its
own directory, and keeps the generated application. Summarise the tilings
afterwards with --summarise. Run inside a Slurm allocation:

  dory-tiling-survey.py --dory-root DORY --out DIR [--only NAME ...]
  dory-tiling-survey.py --out DIR --summarise
"""

import argparse
import json
import re
import subprocess
from pathlib import Path

# name, layer_type, kernel, input H=W, Ki, Ko, padding
LAYERS = [
    # The four-tile integration layer, as a check of the suite flow.
    ("dory48", "Convolution", 3, 32, 16, 48, 1),
    ("r8_conv1", "Convolution", 3, 64, 3, 16, 1),
    ("r8_stack1", "Convolution", 3, 64, 16, 16, 1),
    ("r8_stack2", "Convolution", 3, 32, 32, 32, 1),
    ("r8_widen", "Convolution", 3, 32, 32, 64, 1),
    ("r8_stack3", "Convolution", 3, 16, 64, 64, 1),
    ("mn_pw2", "Convolution", 1, 48, 32, 64, 0),
    ("mn_pw5", "Convolution", 1, 24, 128, 128, 0),
    ("mn_pw7", "Convolution", 1, 12, 256, 256, 0),
    ("ad_fc_in", "FullyConnected", 1, 1, 640, 128, 0),
    ("ad_fc_out", "FullyConnected", 1, 1, 128, 640, 0),
    ("fc_768", "FullyConnected", 1, 1, 768, 768, 0),
    # The same FC layers expressed as 1x1 convolutions on a 1x1 input.
    ("ad_fc_in_conv", "Convolution", 1, 1, 640, 128, 0),
    ("ad_fc_out_conv", "Convolution", 1, 1, 128, 640, 0),
    ("fc_768_conv", "Convolution", 1, 1, 768, 768, 0),
]


def config(layer_type, kernel, size, ki, ko, pad):
    return {
        "layer_type": layer_type, "operation_type": layer_type,
        "BNRelu_bits": 32, "onnx_file": "../network/nonexistent.onnx",
        "code reserved space": 132000,
        "input_channels": ki, "output_channels": ko,
        "kernel_shape": [kernel, kernel], "input_dimensions": [size, size],
        "input_bits": 8, "input_type": "uint", "output_bits": 8, "output_type": "uint",
        "group": 1, "padding": [pad] * 4, "stride": [1, 1],
        "weight_bits": 8, "bias_bits": 32, "intermediate_bits": 32,
        "branch_in": 0, "branch_out": 1, "branch_change": 0, "batchnorm": True,
    }


def generate(args):
    for name, layer_type, k, size, ki, ko, pad in LAYERS:
        if args.only and name not in args.only:
            continue
        work = args.out / name
        (work / "config").mkdir(parents=True, exist_ok=True)
        cfg = work / "config" / "config.json"
        cfg.write_text(json.dumps(config(layer_type, k, size, ki, ko, pad), indent=2))
        result = subprocess.run(
            [str(args.dory_root / ".venv/bin/python"), str(args.dory_root / "layer_generate_ne16.py"),
             "PULP.GAP9_NE16", "--config_file", str(cfg), "--app_dir", str(work / "app"),
             "--optional", "8bit"],
            cwd=work, capture_output=True, text=True, timeout=1800)
        (work / "generate.log").write_text(result.stdout + "\n--- stderr ---\n" + result.stderr)
        print(f"{name}: exit {result.returncode}", flush=True)


def block(text, name):
    """Numbers of a 'static const <T> name = {...};' literal, in order."""
    match = re.search(rf"static const \w+ {name} = \{{(.*?)\}};", text, re.S)
    return [int(n) for n in re.findall(r"=\s*(\d+)", match.group(1))] if match else None


def summarise(args):
    for name, layer_type, k, size, ki, ko, pad in LAYERS:
        work = args.out / name
        log = work / "generate.log"
        if not log.exists():
            print(f"{name:15} not generated")
            continue
        sources = [s for s in (work / "app" / "src").glob("*.c")
                   if re.search(r"Convolution|FullyConnected", s.name)]
        if not sources:
            tail = log.read_text().strip().splitlines()[-3:]
            print(f"{name:15} FAILED: {' | '.join(tail)}")
            continue
        text = sources[0].read_text()
        end = block(text, "end_index")        # height, width, output_channel
        body = block(text, "body")            # in h, w, c, out h, w, c
        border = block(text, "border")
        reverse = re.search(r"tile_status_get_next\([^;]*?,\s*(\d)\s*,\s*kernel\)", text)
        buffers = dict(re.findall(r"l1_buffer_(\w+) = l1_buffer \+ (\d+)", text))
        tiles = end[0] * end[1] * end[2] if end else None
        flags = []
        if body and body[2] < ki:
            flags.append(f"INPUT-CHANNEL TILING ({body[2]} of {ki})")
        print(f"{name:15} {sources[0].name}: Ki {ki} Ko {ko} k{k} in {size}x{size}")
        print(f"    tiles {end} = {tiles}, body in/out {body}, border {border}, "
              f"reverse={reverse.group(1) if reverse else '?'}")
        print(f"    L1 offsets {buffers} {' '.join(flags)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dory-root", type=Path, default=Path("/cluster/work/mariusao/dory"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--summarise", action="store_true")
    args = parser.parse_args()
    args.out = args.out.resolve()
    summarise(args) if args.summarise else generate(args)


if __name__ == "__main__":
    main()
