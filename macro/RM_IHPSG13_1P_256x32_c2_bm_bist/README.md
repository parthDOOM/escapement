# RM_IHPSG13_1P_256x32_c2_bm_bist

IHP's single-port SRAM of 256 words of 32 bits, with bit mask and built-in test ports. It is the tape, the memory the
contexts share for data and captures (`u_tape.sram`).

The views are copied from [IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK), so that a layout is built from a
fixed copy. They came from `ihp-sg13g2/libs.ref/sg13g2_sram/` at revision `2bbec755dc67ca3db0261c3d6163e15735d66710`
on 4 October 2026, where the CMOS5L kit's own folder was a link to that one. They are byte-identical in `e73adb4`, the
revision the flow uses now. Only `*_gap.lef` is ours: [`open_gap.py`](../open_gap.py) makes it from IHP's LEF by
leaving out a blockage where the GDS has no metal.

The `.v` wrapper needs `RM_IHPSG13_1P_core_behavioral_bm_bist.v` and `-DFUNCTIONAL`, and both are for simulation.
Synthesis sees a stub with the ports alone,
[`src/RM_IHPSG13_1P_256x32_c2_bm_bist.v`](../../src/RM_IHPSG13_1P_256x32_c2_bm_bist.v).

## Geometry, from the LEF

| | |
| --- | --- |
| Size | 416.64 × 118.78 µm, 49,488 µm² |
| Layers | Metal1 to Metal4, below the thick TopMetal1 of this process |
| Signal pins | 186, all on Metal2 at the bottom edge, x from 3.29 to 413.35 |
| Supplies | Metal4 columns 2.81 µm wide. VSS! runs the full height. VDD! ends at y = 38.825 and VDDARRAY! starts at 45.465 in the same column, except for four VDD! columns in the middle that run through |

[`src/pdn_cfg.tcl`](../../src/pdn_cfg.tcl) aligns the chip's power stripes to these columns.

## SHA-256

```text
f8989b3a4cc392c57cfafdf82985e27b1e6626b0948b6a926ca6ace2fe01531f *RM_IHPSG13_1P_256x32_c2_bm_bist.cdl
e77a4d177e02541fe6c58351008455f9a05a715b504f8e318599f3d41bf5f959 *RM_IHPSG13_1P_256x32_c2_bm_bist.gds
2f1e886f5c363d743da550c5d255b9f31dd62569dda1405a64e2c90b2278127f *RM_IHPSG13_1P_256x32_c2_bm_bist.lef
074beaf0e84f5ed4f770b2304cf1907a2252ac20d550b8a219c7df1278687bb2 *RM_IHPSG13_1P_256x32_c2_bm_bist.v
c46525af05ae9c0b99ee9dda0c43a9dffb17b90762e654d635c432d1ad89bb27 *RM_IHPSG13_1P_256x32_c2_bm_bist_fast_1p32V_m55C.lib
8ab1090ecf527bc71f0c4dc8db05b833e0f9960b4bdb94f3b0351533463b79a2 *RM_IHPSG13_1P_256x32_c2_bm_bist_slow_1p08V_125C.lib
5592828b5fbce6d368f870ce725ebe9e14d980061a535604e8ad9ada68b219c6 *RM_IHPSG13_1P_256x32_c2_bm_bist_typ_1p20V_25C.lib
d0a6258f8e9c93d1d5b1f78c0a1d66f30d28b1ad8037e5e07f53d1a4e3670b12 *RM_IHPSG13_1P_core_behavioral_bm_bist.v
```

Licence: Apache-2.0, as in each file's header and in IHP's `LICENSE`.
