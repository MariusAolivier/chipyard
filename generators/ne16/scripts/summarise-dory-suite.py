#!/usr/bin/env python3
"""Tabulate the tiled-suite results: NE16 through DORY against Gemmini.

Reads RESULT lines from logs/dory-suite (NE16, both schedules) and
logs/accel-compare (Gemmini, per config); the newest result per key wins.
Prints end-to-end cycles, compute-only cycles (NE16 busy in the serial run,
Gemmini ex_busy) and MAC/cycle per layer.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LAYERS = ["dory48", "r8_conv1", "r8_stack1", "r8_stack2", "r8_widen", "r8_stack3",
          "mn_pw2", "mn_pw5", "mn_pw7", "ad_fc_in", "ad_fc_out", "fc_768"]
GEMMINI = {"SmallMemGemminiRocketConfig": "G128", "NarrowMemGemminiRocketConfig": "G64",
           "NarrowMem4GemminiRocketConfig": "G64/4"}


def results(paths):
    out = {}
    for path in sorted(paths, key=lambda p: p.stat().st_mtime):
        for line in path.read_text(errors="ignore").splitlines():
            if line.startswith("RESULT"):
                fields = dict(f.split("=", 1) for f in line.split()[1:] if "=" in f)
                fields["ok"] = line.split()[-1]
                yield path, fields


def main():
    ne16 = {}
    for _, r in results((ROOT / "logs/dory-suite").glob("*.out")):
        ne16[(r["layer"], r["schedule"])] = r
    gemmini = {}
    for path, r in results((ROOT / "logs/accel-compare").glob("gemmini-*.out")):
        config = next((c for c in GEMMINI if f"gemmini-{c}-" in path.name), None)
        if config is None and path.name.startswith("gemmini-default-"):
            config = "SmallMemGemminiRocketConfig"
        if config and r["layer"] in LAYERS:
            gemmini[(r["layer"], config)] = r
    print(f"{'layer':10} {'MACs':>9} | {'NE16 ser':>8} {'NE16 lf':>8} {'overlap':>7} "
          f"{'N busy':>7} {'N MAC/c':>7} | " +
          " ".join(f"{GEMMINI[c]:>7}" for c in GEMMINI) +
          f" {'G busy':>7} {'G MAC/c':>7} | {'e2e N/G64':>9} {'cmp N/G':>7}")
    for layer in LAYERS:
        s, lf = ne16.get((layer, "serial")), ne16.get((layer, "load-first"))
        ref = lf or s
        macs = int(ref["macs"]) if ref else None
        g = {c: gemmini.get((layer, c)) for c in GEMMINI}
        any_g = next((v for v in g.values() if v), None)
        macs = macs or (int(any_g["macs"]) if any_g else 0)
        row = f"{layer:10} {macs:>9} | "
        row += f"{s['total'] if s else '-':>8} {lf['total'] if lf else '-':>8} "
        row += (f"{int(s['total']) / int(lf['total']):6.2f}x " if s and lf else f"{'-':>7} ")
        # Compute-only from the serial run: there NE16 never shares the
        # scratchpad with the DMA, so its busy time has no contention stalls.
        nb = int(s["ne16_busy"]) if s else None
        row += f"{nb if nb else '-':>7} {macs / nb if nb else 0:7.1f} | "
        row += " ".join(f"{v['total'] if v else '-':>7}" for v in g.values())
        g128 = g["SmallMemGemminiRocketConfig"]
        # ex_busy: cycles Gemmini's execute unit has work (sum of its four
        # MAIN_*EX* counters), the counterpart of NE16's busy signal, which is
        # high for the whole task. EXE_ACTIVE (array fed) would be narrower.
        gb = int(g128["ex_busy"]) if g128 and "ex_busy" in g128 else None
        row += f" {gb if gb else '-':>7} {macs / gb if gb else 0:7.1f} | "
        g64 = g["NarrowMemGemminiRocketConfig"]
        row += (f"{int(lf['total']) / int(g64['total']):8.2f}x " if lf and g64 else f"{'-':>9} ")
        row += (f"{nb / gb:6.2f}x" if nb and gb else f"{'-':>7}")
        fails = [k for k, v in [("NE16 ser", s), ("NE16 lf", lf)] + list(g.items())
                 if v and v["ok"] != "PASS"]
        if fails:
            row += f"  FAIL: {fails}"
        print(row)


if __name__ == "__main__":
    main()
