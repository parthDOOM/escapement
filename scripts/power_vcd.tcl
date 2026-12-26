# Power from real switching activity (D-29 evidence).
#
#   openroad -exit power_vcd.tcl   with env ODB, SDC, PDK_LIB, MACRO_DIR, SCRIPTS_DIR,
#                                  _TCL_ENV_IN (a step's _env.tcl), SET_RC, VCD, OUT,
#                                  POWER_PERIOD (ns, optional), SPEF (optional)
#
# Typical corner. Parasitics are estimated from placement, or with SPEF set (the signed-off
# layout's typical-corner extraction) read from the routed wires. With VCD unset, reports the default static activity estimate instead,
# which is what LibreLane's own power.rpt shows.

if { [info exists ::env(_TCL_ENV_IN)] } { source $::env(_TCL_ENV_IN) }
set pdk $::env(PDK_LIB)
set corner nom_typ_1p20V_25C
set uses_scenes [expr {[info commands define_corners] eq {}}]

set libs [list $pdk/sg13cmos5l_stdcell_typ_1p20V_25C.lib]
# every SRAM macro's liberty (v2: the 1024x32 store and the 256x32 tape; an unused one is harmless)
foreach mac [lsort [glob -type d $::env(MACRO_DIR)/RM_IHPSG13_1P_*]] {
    set name [file tail $mac]
    lappend libs $mac/${name}_typ_1p20V_25C.lib
}

if {$uses_scenes} {
    foreach lib $libs { read_liberty $lib }
    define_scene $corner -liberty $libs
} else {
    define_corners $corner
    foreach lib $libs { read_liberty -corner $corner $lib }
}

read_db $::env(ODB)
read_sdc $::env(SDC)
# At the 25 MHz rating whatever period the layout was signed off at (v1.5: 30 ns): OpenSTA
# takes the clock pins' activity from the constraints' clock, not from the VCD.
if { [info exists ::env(POWER_PERIOD)] && $::env(POWER_PERIOD) != "" } {
    create_clock -name clk -period $::env(POWER_PERIOD) [get_ports clk]
}
set_propagated_clock [all_clocks]
source $::env(SCRIPTS_DIR)/openroad/common/io.tcl
set ::db [ord::get_db]
set ::tech [$::db getTech]
set ::block [[$::db getChip] getBlock]
if { [info exists ::env(SPEF)] && $::env(SPEF) != "" } {
    # the routed layout: the parasitics extracted from its wires
    if {$uses_scenes} {
        read_spef -scene $corner $::env(SPEF)
    } else {
        read_spef $::env(SPEF)
    }
} else {
    source $::env(SET_RC)
    estimate_parasitics -placement
}

if { [info exists ::env(VCD)] && $::env(VCD) != "" } {
    read_vcd -scope tb/user_project $::env(VCD)
}
set power_args {}
if {$uses_scenes} { set power_args [list -scene $corner] }
report_power {*}$power_args > $::env(OUT)
if {[info commands sta::highest_power_instances] eq {} &&
    [info commands sta::report_power_highest_insts] ne {}} {
    # OpenROAD 26.4 (LibreLane 3.1.0): report_power's own option calls a command the build does not have, and it still
    # takes define_corners, so ask for the command itself, not for the scenes.
    sta::redirect_file_append_begin $::env(OUT)
    try {
        sta::report_power_highest_insts 15 [sta::find_scene $corner] 3
    } finally {
        sta::redirect_file_end
    }
} else {
    report_power {*}$power_args -highest_power_instances 15 >> $::env(OUT)
}
