#!/usr/bin/env python3
"""Summarize the hierarchical utilization reports written by area-synth.sh.

For every <config>-<mode> run under generators/ne16/build/area it prints the
whole ChipTop, the Rocket tile, the accelerator subtree and the accelerator's
direct children (compute, memories, DMA, ...).
"""
import pathlib
import sys

COLUMNS = ("Total LUTs", "FFs", "RAMB36", "RAMB18", "URAM", "DSP Blocks")


def rows(report: pathlib.Path):
    header = None
    for line in report.read_text().splitlines():
        if not line.startswith("|"):
            continue
        cells = line.split("|")[1:-1]
        names = [c.strip() for c in cells]
        if names[:2] == ["Instance", "Module"]:
            header = names
            continue
        if header is None:
            continue
        depth = (len(cells[0]) - len(cells[0].lstrip(" "))) // 2
        values = dict(zip(header, names))
        yield depth, values["Instance"], values["Module"], values


def summarize(report: pathlib.Path) -> None:
    print(f"\n== {report.parent.name}")
    print(f"{'instance':42} {'module':28} " + " ".join(f"{c:>10}" for c in COLUMNS))
    accelerator_depth = None
    for depth, instance, module, values in rows(report):
        if accelerator_depth is not None and depth <= accelerator_depth:
            accelerator_depth = None
        # NE16 sits in its own clock domain under DigitalTop; Gemmini in the tile.
        is_accelerator = module.startswith("Gemmini") or (
            instance == "accelerator" and module.startswith("ClockSinkDomain"))
        show = (depth == 0 or module == "RocketTile" or
                accelerator_depth is not None and depth == accelerator_depth + 1)
        if is_accelerator and accelerator_depth is None:
            accelerator_depth = depth
            show = True
        if show:
            label = "  " * depth + instance
            print(f"{label[:42]:42} {module[:28]:28} " +
                  " ".join(f"{values.get(c, ''):>10}" for c in COLUMNS))


def main() -> None:
    root = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else \
        pathlib.Path(__file__).resolve().parents[1] / "build" / "area"
    reports = sorted(root.glob("*/utilization_hier.rpt"))
    if not reports:
        sys.exit(f"no utilization_hier.rpt under {root}")
    for report in reports:
        summarize(report)


if __name__ == "__main__":
    main()
