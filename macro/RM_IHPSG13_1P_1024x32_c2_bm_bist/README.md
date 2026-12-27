# RM_IHPSG13_1P_1024x32_c2_bm_bist

IHP's single-port SRAM of 1,024 words of 32 bits, with bit mask and built-in test ports. It is the program store, all
four pages in one macro (`u_sram.sram` in [`escapement_sram_big.v`](../../src/escapement_sram_big.v)).

The views are copied from the PDK the shuttle flow installs, `ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/` of
[IHP-Open-PDK](https://github.com/IHP-GmbH/IHP-Open-PDK), so that a layout is built from a fixed copy. They came from
revision `89d42ee6d2fd9b50b86a1aada6fee6673c3e6008` on 12 November 2026 and are byte-identical in `e73adb4`, the
revision the flow uses now. Only `*_gap.lef` is ours: [`open_gap.py`](../open_gap.py) makes it from IHP's LEF by
leaving out a blockage where the GDS has no metal.

The `.v` file needs the behavioural core in the [256 × 32 macro's folder](../RM_IHPSG13_1P_256x32_c2_bm_bist) and
`-DFUNCTIONAL`.

## SHA-256

```text
58561ee0e35e4b77191318aa5ac7924e64550d9ae797c9b6d3f35ff25b540302 *RM_IHPSG13_1P_1024x32_c2_bm_bist.cdl
4d1178811e3b83a8f6fc85f017fdd8d9b43629f785929ad60dbbaa2a763b96b1 *RM_IHPSG13_1P_1024x32_c2_bm_bist.gds
b345b6c44defa630a7266fb1ee878b153e4b22b88461aa8216d3883592c18db2 *RM_IHPSG13_1P_1024x32_c2_bm_bist.lef
c3074bf684370a9196b6a38060b592df1d703bb2d1af99ef0e1d2a89c0ca0a49 *RM_IHPSG13_1P_1024x32_c2_bm_bist.txt
0775d362aafb4c375f37ebfc8820404c363aa60e5ab5cf67c28c4fd330ce095d *RM_IHPSG13_1P_1024x32_c2_bm_bist.v
d9102b5ca8be02e7d4837fde022f1a229f30d899d51a0e67ef09354c95a09adb *RM_IHPSG13_1P_1024x32_c2_bm_bist_fast_1p32V_m55C.lib
34497364ed23734a929454b451ee9d209b16923e03b80cba258379069af1908c *RM_IHPSG13_1P_1024x32_c2_bm_bist_slow_1p08V_125C.lib
4eba4f904ad61e1c0dbb78a6b636e486335be19803370048276438e41a0c26d3 *RM_IHPSG13_1P_1024x32_c2_bm_bist_typ_1p20V_25C.lib
```

Licence: Apache-2.0, as in each file's header.
