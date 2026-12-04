# Out-of-context Vivado synthesis of a Chipyard ChipTop, for area comparisons.
#
# Usage: vivado -mode batch -source area-synth.tcl -tclargs \
#          <gen-collateral-dir> <top.f> <out-dir> <dsp|nodsp> [ne16-vivado.tcl]
#
# The hierarchy is kept (-flatten_hierarchy rebuilt), so the hierarchical
# utilization report gives each accelerator subtree separately.

lassign $argv collateral filelist out_dir mode ne16_manifest
set part xcu250-figd2104-2l-e
file mkdir $out_dir

create_project -in_memory -part $part
set_property verilog_define {SYNTHESIS} [current_fileset]

set sources {}
foreach line [split [read [open $filelist]] "\n"] {
  set line [string trim $line]
  if {$line eq "" || [string match "+*" $line] || [string match "-*" $line]} continue
  if {[regexp {\.(sv|v)$} $line]} { lappend sources $line }
}
foreach mems [glob -nocomplain $collateral/*.top.mems.v] { lappend sources $mems }
add_files -norecurse $sources

if {$ne16_manifest ne ""} { source $ne16_manifest }

set options [list -top ChipTop -part $part -mode out_of_context \
                 -flatten_hierarchy rebuilt]
if {$mode eq "nodsp"} { lappend options -max_dsp 0 }
synth_design {*}$options

# Only clock_uncore drives the accelerators; the debug and serial clocks are
# constrained so timing estimates are not reported as unconstrained.
create_clock -name uncore -period 10.0 [get_ports clock_uncore]
foreach port {jtag_TCK serial_tl_0_clock_in} {
  if {[llength [get_ports -quiet $port]]} {
    create_clock -name $port -period 50.0 [get_ports $port]
  }
}
set_clock_groups -asynchronous -group uncore \
    -group [get_clocks -quiet {jtag_TCK serial_tl_0_clock_in}]

report_utilization -file $out_dir/utilization.rpt
report_utilization -hierarchical -hierarchical_depth 8 \
    -file $out_dir/utilization_hier.rpt
report_timing_summary -max_paths 10 -file $out_dir/timing_summary.rpt
write_checkpoint -force $out_dir/post_synth.dcp
