import importlib
import os
import sys

sys.path.append('..')
import utilities
importlib.reload(utilities)

#%%
########################
## Specify parameters ##
########################

brain_regions_csv = 'CTX_TH_HPC_Bilateral_16Ch'
brain_regions_path = f'../../StereotaxCoords/{brain_regions_csv}.csv'
project_name = "NightCap_BottomPCB"
close_editor = True  # whether or not to close the PCB editor automatically at the end

board_rules = dict(
    clearance_mm=0.13,
    track_width_mm=0.20,
    via_diameter_mm=0.45,
    via_drill_mm=0.30,
    edge_clearance_mm=0.30,
    board_thickness_mm=0.8,
    ref_net_name="Net_REF",
    ref_clearance_mm=0.30,
    ref_track_width_mm=0.12,
)

#%%
#################################
## Generate PCB and add labels ##
#################################

board, board_offset_x, board_offset_y, outer_holes, ref_nc = utilities.init_board(
    board_rules=board_rules,
)

# Add inner vias for stereotaxic coordinates and match them to outer through-holes (excluding any EMG channels)
inner_vias = utilities.add_inner_vias(
    brain_regions_csv=brain_regions_path,
    board=board,
    board_offset_x=board_offset_x,
    board_offset_y=board_offset_y,
)
cx, cy, matched_pairs = utilities.match_vias_holes(
    outer_holes=outer_holes,
    inner_vias=inner_vias,
    board=board,
)

# Add silkscreen labels, stereotaxic landmarks, and corner magnet outlines
utilities.label_outer_holes(outer_holes=outer_holes, cx=cx, cy=cy, board=board)
utilities.label_inner_vias(
    brain_regions_csv=brain_regions_path,
    board_offset_x=board_offset_x,
    board_offset_y=board_offset_y,
    board=board,
)
utilities.draw_stereotaxic_landmarks(
    board=board,
    board_offset_x=board_offset_x,
    board_offset_y=board_offset_y,
)
utilities.draw_all_magnet_circles(
    board=board,
    board_offset_x=board_offset_x,
    board_offset_y=board_offset_y,
)

# Route board, upgrade to 4 layers with internal ground planes, and run DRC
save_path, pcb_path = utilities.finalize_and_route_board(
    board=board,
    ref_nc=ref_nc,
    output_root='../../GeneratedFiles/BottomPCB',
    project_name=project_name,
)
final_board = utilities.upgrade_to_4_layer_and_fill(
    pcb_path=pcb_path,
    save_path=save_path,
    final_board_rules=board_rules,
    ref_pad_clearance_mm=0.36,
    ref_pad_reference="Pad_REF",
)

# Match any existing EMG channels with unmatched outer holes
matched_pairs = utilities.match_emg_holes(
    outer_holes=outer_holes,
    inner_vias=inner_vias,
    matched_pairs=matched_pairs,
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
utilities.plot_pcb(board=final_board, save_path=save_path)
utilities.export_channel_map(save_path=save_path, matched_pairs=matched_pairs)
utilities.cleanup_editor_and_prl(close_editor=close_editor)