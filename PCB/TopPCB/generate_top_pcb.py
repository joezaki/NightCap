import importlib
import sys

import pcbnew

sys.path.append('..')
import utilities
importlib.reload(utilities)

#%%
########################
## Specify Parameters ##
########################

which_connector = 'molex'  # one of 'molex' or 'omnetics'
project_name = "NightCap_TopPCB"
close_editor = True  # whether or not to close the PCB editor automatically at the end

CONNECTORS = {
    'molex': ("CON_513382474", 270),
    'omnetics': ("CONN-SMD_18P-P0.64_A79042-001", 90),
}
if which_connector not in CONNECTORS:
    raise ValueError(f"Invalid connector type: '{which_connector}'.")
footprint_name, rotation_deg = CONNECTORS[which_connector]

base_clearance = 0.18 if which_connector == 'omnetics' else 0.15
track_width = 0.12 if which_connector == 'omnetics' else 0.15
board_rules = dict(
    clearance_mm=base_clearance,
    track_width_mm=track_width,
    via_diameter_mm=0.40,
    via_drill_mm=0.30,
    edge_clearance_mm=0.35,
    board_thickness_mm=0.8,
    ref_net_name="Net_REF",
    ref_clearance_mm=base_clearance,
    ref_track_width_mm=0.20,
)

#%%
#################################
## Generate PCB and add labels ##
#################################

board, board_offset_x, board_offset_y, outer_holes, ref_nc = utilities.init_board(
    board_rules=board_rules,
)

# Place connector, map pins to outer PTH holes, and tie shield/mechanical pads to GND
connector_x = board_offset_x
connector_y = board_offset_y + 2.5
connector = utilities.place_footprint(
    board=board,
    library_path="./NightCap.pretty",
    footprint_name=footprint_name,
    x_mm=connector_x,
    y_mm=connector_y,
    rotation_deg=rotation_deg,
    reference="J1",
)
cx, cy, _ = utilities.match_holes_connector(
    board=board,
    connector=connector,
    outer_holes=outer_holes,
    matching_csv=f"../Coordinates/PTH_To_Pin_{which_connector.capitalize()}.csv",
)

# Add outer-hole silkscreen labels and bottom-layer magnet outlines/keepouts
utilities.label_outer_holes(outer_holes=outer_holes, cx=cx, cy=cy, board=board)
utilities.draw_all_magnet_circles(
    board=board,
    board_offset_x=board_offset_x,
    board_offset_y=board_offset_y,
    keepout_layers=[pcbnew.B_Cu],
)

# Route board, upgrade to 4 layers with pours and stitching vias, and run DRC
save_path, pcb_path = utilities.finalize_and_route_board(
    board=board,
    ref_nc=ref_nc,
    output_root='../../GeneratedFiles/TopPCB',
    project_name=project_name,
)

pour_clearance = 0.10
via_dia = 0.40
via_drill = 0.30
hole_clearance = 0.20
via_clearance = max(
    pour_clearance,
    hole_clearance - (via_dia - via_drill) / 2 + 0.005,
)
final_board_rules = {
    **board_rules,
    'clearance_mm': pour_clearance,
    'ref_clearance_mm': pour_clearance,
    'edge_clearance_mm': 0.30,
    'min_via_diameter_mm': via_dia,
    'hole_clearance_mm': hole_clearance,
}
final_board = utilities.upgrade_to_4_layer_and_fill(
    pcb_path=pcb_path,
    save_path=save_path,
    final_board_rules=final_board_rules,
    ref_pad_clearance_mm=board_rules["ref_clearance_mm"] + 0.02,
    inner_plane_clearance_mm=base_clearance,
    inner_pad_connection=pcbnew.ZONE_CONNECTION_FULL,
    add_outer_pours=True,
    pour_clearance_mm=pour_clearance,
    stitching_via_kwargs=dict(
        scan_step_mm=0.10,
        min_spacing_mm=0.95,
        via_dia_mm=via_dia,
        via_drill_mm=via_drill,
        clearance_mm=via_clearance,
    ),
)

#%%
#########################################
## Generate JLCPCB files and PCB plots ##
#########################################

utilities.generate_jlcpcb_files(
    final_board,
    save_path=save_path,
    project_name=project_name,
)
utilities.export_bom_and_positions(
    save_path=save_path,
    project_name=project_name,
    footprint_name=footprint_name,
    connector_x=connector_x,
    connector_y=connector_y,
    rotation_deg=rotation_deg,
)
utilities.plot_pcb(board=final_board, save_path=save_path)
utilities.cleanup_editor_and_prl(close_editor=close_editor)