# LibreLane's scripts/openroad/sta/corner.tcl ends with a bare `report_power`. OpenSTA in OpenROAD 26Q4 refuses that when
# more than one corner is loaded (STA-0103), and PNR_CORNERS (src/config.json) loads all three. The script sources this
# file after it has chosen its corner, so give the command that corner.
if { [info commands ::esc_report_power] eq "" } {
    rename ::report_power ::esc_report_power
    proc ::report_power { args } {
        if { [lsearch -exact $args -scene] < 0 && [info exists ::corner_name] } {
            return [::esc_report_power -scene $::corner_name {*}$args]
        }
        return [::esc_report_power {*}$args]
    }
}
