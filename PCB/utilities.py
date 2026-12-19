import sys
import os
import glob
import subprocess
from collections import defaultdict
from datetime import datetime
import wx

import pcbnew
import csv
import math
from functools import partial
import shutil
import re

##############################
## Board setup and geometry ##
##############################

def draw_csv_outline(
        csv_path,
        board,
        board_offset_x,
        board_offset_y,
        line_thickness=0.15
        ):
    '''
    (For Top and Bottom PCBs)
    Read PCB outline points from a CSV.

    Parameters
    ==========
    csv_path : str
        path to csv file with vertices. Columns should be
        ['Point', 'X_mm', 'Y_mm', 'Type']
    board : pcbnew.BOARD
        Current board
    board_offset_x, board_offset_y : float
        distance in mm from origin of canvas where edge cuts will be drawn
    line_thickness : float
        thickness of edge cuts line. Default is 0.15.

    Type behavior
    =============
        Line     -> draw from previous point to current point
        Midpoint -> save point but draw nothing
        Arc      -> use previous two points and current point
        Blank    -> save point but draw nothing
    '''

    edge_cuts = pcbnew.Edge_Cuts
    line_width = pcbnew.FromMM(line_thickness)

    previous_points = []
    with open(
            csv_path,
            mode="r",
            newline="",
            encoding="utf-8-sig"
            ) as csv_file:

        reader = csv.DictReader(csv_file, dialect=csv.excel)
        required_columns = ["X_mm", "Y_mm", "Type"]
        for column in required_columns:
            if column not in reader.fieldnames:
                raise ValueError(
                    f"CSV is missing column: "
                    f"{column}\n"
                    f"Found columns: "
                    f"{reader.fieldnames}"
                )

        for row_number, row in enumerate(reader, start=2):
            try:
                x = float(row["X_mm"])
                y = float(row["Y_mm"])
            except (ValueError, TypeError):
                raise ValueError(
                    f"Invalid X or Y value "
                    f"on row {row_number}:\n"
                    f"{row}"
                )

            point_type = (row.get("Type", "") or "")
            point_type = (point_type.strip().lower())

            # convert to KiCad's coordinate system
            kx = x + board_offset_x
            ky = -y + board_offset_y
            current_point = pcbnew.VECTOR2I_MM(kx, ky)

            if point_type == "line":
                if len(previous_points) < 1:
                    raise ValueError(
                        f"Line on row {row_number} "
                        f"has no previous point.")
                line = pcbnew.PCB_SHAPE(board)
                line.SetShape(pcbnew.SHAPE_T_SEGMENT)
                line.SetLayer(edge_cuts)
                line.SetWidth(line_width)
                line.SetStart(previous_points[-1])
                line.SetEnd(current_point)
                board.Add(line)

            elif point_type == "arc":
                if len(previous_points) < 2:
                    raise ValueError(
                        f"Arc on row {row_number} "
                        f"needs two previous points."
                    )
                arc = pcbnew.PCB_SHAPE(board)
                arc.SetShape(pcbnew.SHAPE_T_ARC)
                arc.SetLayer(edge_cuts)
                arc.SetWidth(line_width)
                arc.SetArcGeometry(
                    previous_points[-2],
                    previous_points[-1],
                    current_point
                )
                board.Add(arc)

            elif point_type in ("", "midpoint"):
                # save the point but do not draw (for arc)
                pass

            else:
                raise ValueError(
                    f"Unknown Type on row "
                    f"{row_number}: "
                    f"'{point_type}'\n"
                    f"Use Line, Midpoint, Arc, "
                    f"or leave it blank."
                )

            previous_points.append(current_point)


def init_board(
        board_rules,
        origin_x=50,
        origin_y=50,
        board_width=14,
        board_height=12,
        edge_cuts_csv='../Coordinates/EdgeCuts.csv',
        outer_holes_csv='../Coordinates/OuterHoles.csv',
        line_thickness=0.15,
        ):
    '''
    (For Top and Bottom PCBs)
    Initialize a 2-layer board with design rules, edge cuts, and outer PTH holes.
    Returns (board, board_offset_x, board_offset_y, outer_holes, ref_nc).
    '''
    board_offset_x = origin_x + (board_width / 2)
    board_offset_y = origin_y + (board_height / 2)

    board = pcbnew.GetBoard()
    board.SetCopperLayerCount(2)
    ref_nc = configure_board_rules(board, **board_rules)
    pcbnew.Refresh()

    draw_csv_outline(
        csv_path=edge_cuts_csv,
        board=board,
        board_offset_x=board_offset_x,
        board_offset_y=board_offset_y,
        line_thickness=line_thickness,
    )
    outer_holes = add_outer_holes(
        outer_holes_csv=outer_holes_csv,
        board=board,
        board_offset_x=board_offset_x,
        board_offset_y=board_offset_y,
    )
    return board, board_offset_x, board_offset_y, outer_holes, ref_nc


###############################
## Add inner and outer holes ##
###############################

def create_pth_pad_footprint(
        board,
        x,
        y,
        ch,
        ref_prefix,
        fp_name,
        pad_diameter_mm,
        drill_diameter_mm,
        ref_counts,
        set_value=False,
        add_courtyard=False,
        ):
    '''
    Internal helper to create a single-pad PTH footprint on the board.
    '''
    ref_counts[ch] = ref_counts.get(ch, 0) + 1
    ref_name = (
        f"{ref_prefix}_{ch}"
        if ref_counts[ch] == 1
        else f"{ref_prefix}_{ch}_{ref_counts[ch]}"
    )

    footprint = pcbnew.FOOTPRINT(board)
    footprint.SetFPID(pcbnew.LIB_ID("Generated", fp_name))
    footprint.SetPosition(pcbnew.VECTOR2I_MM(x, y))
    footprint.SetReference(ref_name)
    if set_value:
        footprint.SetValue(ch)

    pad = pcbnew.PAD(footprint)
    pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
    pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    pad.SetSize(pcbnew.VECTOR2I_MM(pad_diameter_mm, pad_diameter_mm))
    pad.SetDrillSize(pcbnew.VECTOR2I_MM(drill_diameter_mm, drill_diameter_mm))
    pad.SetPosition(pcbnew.VECTOR2I_MM(x, y))
    pad.SetLayerSet(pcbnew.PAD.PTHMask())
    pad.SetPadName(ch)
    footprint.Add(pad)

    if add_courtyard:
        courtyard_radius = pad_diameter_mm / 2 + 0.05
        courtyard = pcbnew.PCB_SHAPE(footprint)
        courtyard.SetShape(pcbnew.SHAPE_T_CIRCLE)
        courtyard.SetLayer(pcbnew.F_CrtYd)
        courtyard.SetWidth(pcbnew.FromMM(0.05))
        courtyard.SetCenter(pcbnew.VECTOR2I_MM(x, y))
        courtyard.SetStart(pcbnew.VECTOR2I_MM(x, y))
        courtyard.SetEnd(pcbnew.VECTOR2I_MM(x + courtyard_radius, y))
        footprint.Add(courtyard)

    board.Add(footprint)
    return pad


def add_outer_holes(
    outer_holes_csv,
    board,
    board_offset_x,
    board_offset_y,
    pad_diameter_mm=0.9,
    drill_diameter_mm=0.5,  # for 0.3mm diameter header pins
):
    '''
    (For Top and Bottom PCBs)
    Given a path to a CSV file of outer pad coordinates, add a through-hole
    (PTH) pad sized for header pins for each coordinate to the board.
    '''
    outer_pads = []
    with open(
        outer_holes_csv,
        mode="r",
        newline="",
        encoding="utf-8-sig"
        ) as f:
        reader = csv.DictReader(f)
        ref_counts = {}
        for row in reader:
            ch = row['Channel']
            x = float(row['X']) + board_offset_x
            y = float(row['Y']) + board_offset_y
            pad = create_pth_pad_footprint(
                board=board,
                x=x,
                y=y,
                ch=ch,
                ref_prefix="Pad",
                fp_name="HeaderPad",
                pad_diameter_mm=pad_diameter_mm,
                drill_diameter_mm=drill_diameter_mm,
                ref_counts=ref_counts,
                set_value=True,
                add_courtyard=True,
            )
            outer_pads.append({'x': x, 'y': y, 'obj': pad, 'ch': ch})

    return outer_pads


def add_inner_vias(
        brain_regions_csv,
        board,
        board_offset_x,
        board_offset_y,
        pad_diameter_mm=0.60,
        drill_diameter_mm=0.3,
        max_ch=16
        ):
    '''
    (For Bottom PCB)
    Given a path to a CSV file of stereotaxic coordinates,
    add a via for each brain region to the board.
    '''
    inner_vias = []
    with open(
        brain_regions_csv,
        mode="r",
        newline="",
        encoding="utf-8-sig"
        ) as f:
        reader = csv.DictReader(f)
        print("Columns:", reader.fieldnames)
        ref_counts = {}
        for row in reader:
            ch = row['Region']
            ap, ml, dv, ch_type = row['AP'], row['ML'], row['DV'], row['Type']

            if ch_type.strip().upper() == 'EMG': # no via necessary for EMG
                inner_vias.append({'x':None, 'y':None, 'obj':None, 'ch':ch,
                                   'ap':ap, 'ml':ml, 'dv':dv, 'type':ch_type})
                continue

            x = float(row['ML']) + board_offset_x
            y = -float(row['AP']) + board_offset_y
            pad = create_pth_pad_footprint(
                board=board,
                x=x,
                y=y,
                ch=ch,
                ref_prefix="Via",
                fp_name="WireHole",
                pad_diameter_mm=pad_diameter_mm,
                drill_diameter_mm=drill_diameter_mm,
                ref_counts=ref_counts,
                set_value=False,
                add_courtyard=False,
            )
            inner_vias.append({
                'x': x,
                'y': y,
                'obj': pad,
                'ch': ch,
                'ap': ap,
                'ml': ml,
                'dv': dv,
                'type': ch_type
            })

        assert len([via for via in inner_vias if via['type'].upper() not in ['GND','REF']]) <= max_ch, \
            f"Number of signal channels (non-GND or REF) exceeds max_ch limit of {max_ch}"
        
    return inner_vias


#####################################
## Match inner and outer pins/vias ##
#####################################

def get_angle(item, cy, cx):
    return math.atan2(item['y'] - cy, item['x'] - cx)


def get_or_create_net(board, net_name):
    '''
    (For Top and Bottom PCB)
    Return an existing NETINFO_ITEM by name, or create and register it.
    '''
    net = board.FindNet(net_name)
    if net is None:
        net = pcbnew.NETINFO_ITEM(board, net_name)
        board.Add(net)
    return net


def best_cyclic_monotonic_pairs(vias_sorted, holes_sorted):
    '''
    (For Bottom PCB)
    Match angle-sorted vias (n) to angle-sorted outer holes (m >= n) preserving
    cyclic angular order while minimizing total Euclidean wire length across the
    -pi/+pi seam. Reduces to exact cyclic shift when n == m.
    '''
    n = len(vias_sorted)
    m = len(holes_sorted)
    if n == 0:
        return []
    if n > m:
        raise ValueError(
            f"Cannot match {n} signal vias to only {m} available outer holes."
        )

    best_cost = float("inf")
    best_pairs = None

    for shift in range(m):
        rotated = holes_sorted[shift:] + holes_sorted[:shift]

        if n == m:
            cost = sum(
                math.hypot(
                    vias_sorted[i]["x"] - rotated[i]["x"],
                    vias_sorted[i]["y"] - rotated[i]["y"],
                )
                for i in range(n)
            )
            if cost < best_cost:
                best_cost = cost
                best_pairs = [(vias_sorted[i], rotated[i]) for i in range(n)]
            continue

        # Order-preserving DP when there are spare outer holes (m > n)
        inf = float("inf")
        dp = [[inf] * (m + 1) for _ in range(n + 1)]
        take = [[False] * (m + 1) for _ in range(n + 1)]
        for j in range(m + 1):
            dp[0][j] = 0.0

        for i in range(1, n + 1):
            vx, vy = vias_sorted[i - 1]["x"], vias_sorted[i - 1]["y"]
            for j in range(i, m + 1):
                hx, hy = rotated[j - 1]["x"], rotated[j - 1]["y"]
                use_cost = dp[i - 1][j - 1] + math.hypot(vx - hx, vy - hy)
                skip_cost = dp[i][j - 1]
                if use_cost < skip_cost:
                    dp[i][j] = use_cost
                    take[i][j] = True
                else:
                    dp[i][j] = skip_cost

        if dp[n][m] < best_cost:
            best_cost = dp[n][m]
            chosen = []
            i, j = n, m
            while i > 0:
                if take[i][j]:
                    chosen.append((vias_sorted[i - 1], rotated[j - 1]))
                    i -= 1
                    j -= 1
                else:
                    j -= 1
            chosen.reverse()
            best_pairs = chosen

    return best_pairs


def match_vias_holes(
        outer_holes,
        inner_vias,
        board
        ):
    '''
    (For Bottom PCB)
    Connect all GND and REF vias/outer holes to Net_GND and Net_REF, then match
    remaining signal vias to outer PTH holes using seam-safe cyclic angular alignment
    '''
    pairs = []
    special_names = ("GND", "REF")

    # 1. Always tie ALL GND and REF vias/holes to their shared nets
    for special in special_names:
        net_name = f"Net_{special}"
        s_vias = [v for v in inner_vias if v["type"].strip().upper() == special]
        s_holes = [h for h in outer_holes if h["ch"].strip().upper() == special]

        if not s_vias and not s_holes:
            continue

        net = get_or_create_net(board, net_name)
        for v in s_vias:
            v["obj"].SetNet(net)
        for h in s_holes:
            h["obj"].SetNet(net)

        # record representative pairs for channel_map.csv (nearest outer hole per via)
        remaining_holes = list(s_holes)
        for v in s_vias:
            if remaining_holes:
                nearest = min(
                    remaining_holes,
                    key=lambda h: math.hypot(v["x"] - h["x"], v["y"] - h["y"]),
                )
                pairs.append((v, nearest, net_name))
                remaining_holes.remove(nearest)
            elif s_holes:
                nearest = min(
                    s_holes,
                    key=lambda h: math.hypot(v["x"] - h["x"], v["y"] - h["y"]),
                )
                pairs.append((v, nearest, net_name))

    # match remaining signal vias to remaining outer holes
    rem_vias = [
        v for v in inner_vias if v["type"].strip().upper() not in special_names+("EMG",)
    ]
    rem_holes = [
        h for h in outer_holes if h["ch"].strip().upper() not in special_names
    ]

    seen_signal_chs = set()
    for v in rem_vias:
        ch_clean = v["ch"].strip()
        if ch_clean in seen_signal_chs:
            raise ValueError(
                f"Duplicate signal channel '{ch_clean}' in brain regions CSV. "
                "Each recording channel must have a unique name."
            )
        seen_signal_chs.add(ch_clean)

    if not rem_vias:
        cx = sum(h["x"] for h in outer_holes) / len(outer_holes)
        cy = sum(h["y"] for h in outer_holes) / len(outer_holes)
        return cx, cy, pairs

    cx = sum(v["x"] for v in rem_vias) / len(rem_vias)
    cy = sum(v["y"] for v in rem_vias) / len(rem_vias)

    rem_vias.sort(key=partial(get_angle, cy=cy, cx=cx))
    rem_holes.sort(key=partial(get_angle, cy=cy, cx=cx))

    matched = best_cyclic_monotonic_pairs(rem_vias, rem_holes)
    for via, hole in matched:
        net_name = f"Net_{via['ch']}"
        net = get_or_create_net(board, net_name)
        via["obj"].SetNet(net)
        hole["obj"].SetNet(net)
        pairs.append((via, hole, net_name))
        print(f"Inner via '{via['ch']}' mapped to outer PTH '{hole['ch']}' -> {net_name}")

    return cx, cy, pairs


def match_emg_holes(outer_holes, inner_vias, matched_pairs):
    '''
    (For Bottom PCB)
    Assign each EMG channel (which has no inner via) to an outer hole left
    unused by signal matching, and append it to matched_pairs for channel_map.csv.
    '''
    emg_chs = [v for v in inner_vias if v["type"].strip().upper() == "EMG"]
    used = {id(hole) for _, hole, _ in matched_pairs}
    spare_holes = [
        h for h in outer_holes
        if id(h) not in used and h["ch"].strip().upper() not in ("GND", "REF")
    ]
    if len(emg_chs) > len(spare_holes):
        raise ValueError(
            f"{len(emg_chs)} EMG channels but only {len(spare_holes)} spare outer holes."
        )
    for emg, hole in zip(emg_chs, spare_holes):
        matched_pairs.append((emg, hole, f"Net_{emg['ch']}"))
        print(f"EMG channel '{emg['ch']}' assigned to spare outer PTH '{hole['ch']}'")
    return matched_pairs


def match_holes_connector(
        board,
        connector,
        outer_holes,
        matching_csv,
        ):
    '''
    (For Top PCB)
    Map connector pins to outer PTH holes via CSV, assign shared nets, tie
    unmapped mechanical/shield pads on the connector to Net_GND, and return
    (cx, cy, pairs).
    '''
    connector_pads = get_pad_location_info(connector)
    outer_holes_by_ch = defaultdict(list)
    for hole in outer_holes:
        raw_ch = hole["ch"].strip()
        key = raw_ch.upper() if raw_ch.upper() in ("GND", "REF") else raw_ch
        outer_holes_by_ch[key].append(hole)

    pairs = load_pin_to_hole_matching_csv(
        filename=matching_csv,
        holes=outer_holes_by_ch,
        pins=connector_pads,
    )
    for pin, hole, _ in pairs:
        raw_ch = hole["ch"].strip()
        ch_norm = raw_ch.upper() if raw_ch.upper() in ("GND", "REF") else raw_ch
        net_name = f"Net_{ch_norm}"
        net = get_or_create_net(board, net_name)
        pin['obj'].SetNet(net)
        hole['obj'].SetNet(net)
        print(
            f"Inner connector pin '{pin['ch']}' mapped to outer PTH "
            f"'{hole['ch']}' -> {net_name}"
        )

    # Tie metallic mounting/shield pads on J1 to Net_GND so they don't float
    gnd_net = get_or_create_net(board, "Net_GND")
    for pad in connector.Pads():
        if pad.GetNetCode() != 0 or pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
            continue

        pad_num = pad.GetNumber().strip()
        if pad_num == "" or not pad_num.isdigit():
            pad.SetNet(gnd_net)
            print(f"Connector mechanical/shield pad '{pad_num or '<unnumbered>'}' -> Net_GND")
        else:
            print(
                f"Note: Unmapped numeric pad '{pad_num}' on J1 left floating "
                "(if this is a mounting nail, map it to GND in the CSV or add it below)."
            )

    cx = sum(p["x"] for p in outer_holes) / len(outer_holes)
    cy = sum(p["y"] for p in outer_holes) / len(outer_holes)
    return cx, cy, pairs


def place_footprint(
        board,
        library_path,
        footprint_name,
        x_mm,
        y_mm,
        rotation_deg=0,
        reference="J1",
        value=None
        ):
    '''
    (For Top PCB)
    Place KiCad footprint for connector onto the top PCB.

    Parameters
    ==========
    board : pcbnew.BOARD
        Current board
    library_path : str
        Folder containing the .kicad_mod footprint
    footprint_name : str
        Name of the footprint (without .kicad_mod)
    x_mm, y_mm : float
        Position in mm
    rotation_deg : float
        Rotation in degrees
    reference : str
        Reference designator
    value : str
        Value text. Defaults to footprint name
    '''

    footprint = pcbnew.FootprintLoad(library_path, footprint_name)

    if footprint is None:
        raise RuntimeError(
            f"Could not load footprint '{footprint_name}' "
            f"from '{library_path}'."
        )

    footprint.SetReference(reference)

    if value is None:
        value = footprint_name
    footprint.SetValue(value)

    footprint.SetPosition(
        pcbnew.VECTOR2I(
            pcbnew.FromMM(x_mm),
            pcbnew.FromMM(y_mm)
        ))

    footprint.SetOrientationDegrees(rotation_deg)
    board.Add(footprint)

    return footprint


def get_pad_location_info(connector):
    '''
    (For Top PCB)
    Extract location and channel info for
    all pads from a connector footprint.
    '''

    pads = {}
    for pad in connector.Pads():

        pad_name = pad.GetNumber().strip()
        pos = pad.GetPosition()

        pads[pad_name] = {
            "ch": pad_name,
            "obj": pad,
            "x": pcbnew.ToMM(pos.x),
            "y": pcbnew.ToMM(pos.y)
        }

    return pads


def load_pin_to_hole_matching_csv(
        filename,
        holes,
        pins
        ):
    '''
    (For Top PCB)
    Loads matched channels between inner connector pins
    and outer through-holes on PCB.
    '''

    pairs = []
    with open(filename, newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            pin_name = row["Pin"].strip()
            raw_hole = row["PTH"].strip()
            hole_key = raw_hole.upper() if raw_hole.upper() in ("GND", "REF") else raw_hole

            if pin_name not in pins:
                print(f"Missing pin {pin_name}")
                continue

            matched_holes = holes.get(hole_key)
            if not matched_holes:
                print(f"Missing outer hole {raw_hole}")
                continue

            # Support both a list of holes (for repeated GND/REF) and a single hole dict
            if isinstance(matched_holes, dict):
                matched_holes = [matched_holes]

            for hole in matched_holes:
                pairs.append((
                    pins[pin_name],
                    hole,
                    pin_name
                ))
    return pairs


########################
## Silkscreen drawing ##
########################

def label_outer_holes(
        outer_holes,
        cx,
        cy,
        board
        ):
    '''
    (For Top and Bottom PCBs)
    Add channel number silkscreen labels to outer through-holes.
    '''
    f_silk = pcbnew.F_SilkS
    for pad_data in outer_holes:
        pad_obj = pad_data['obj']
        x, y = pad_data['x'], pad_data['y']
        ch_name = pad_obj.GetPadName()
        
        label = pcbnew.PCB_TEXT(board)
        label.SetText(ch_name)
        
        # nudge the label 1.0mm towards the center so it sits just inside the pad
        angle = math.atan2(cy - y, cx - x)
        lbl_x = x + (1.0 * math.cos(angle))
        lbl_y = y + (1.0 * math.sin(angle))
        
        label.SetPosition(pcbnew.VECTOR2I_MM(lbl_x, lbl_y))
        label.SetLayer(f_silk)
        label.SetTextSize(pcbnew.VECTOR2I_MM(0.5, 0.5))
        label.SetTextThickness(pcbnew.FromMM(0.15))
        board.Add(label)


def label_inner_vias(
        brain_regions_csv,
        board_offset_x,
        board_offset_y,
        board
        ):
    '''
    (For Bottom PCB)
    Given a path to a CSV file of brain region stereotaxic coordinates,
    label each region's name on the bottom silkscreen.
    '''
    b_silk = pcbnew.B_SilkS
    
    with open(
        brain_regions_csv,
        mode="r",
        newline="",
        encoding="utf-8-sig"
        ) as f:
        reader = csv.DictReader(f)
        for row in reader:
            region = row['Region']

            if row['Type'].strip().upper() == 'EMG':
                continue # no inner via for EMG

            # Calculate raw position identical to via placement
            raw_x = float(row['ML']) + board_offset_x
            raw_y = -float(row['AP']) + board_offset_y
            
            # Shift initial x position to left if on left hemisphere, right if right
            text_str = region.split('_')[0]
            offset_x = 0.4 + (0.28 * len(text_str))
            if region[-1] == 'L':
                x = raw_x - offset_x
            else: # if R or anything else, move right
                x = raw_x + offset_x
            y = raw_y
            
            via_label = pcbnew.PCB_TEXT(board)
            via_label.SetText(region.split('_')[0])
            via_label.SetPosition(pcbnew.VECTOR2I_MM(x, y))
            via_label.SetLayer(b_silk) # Placing on Bottom Silk
            via_label.SetTextSize(pcbnew.VECTOR2I_MM(0.5, 0.5))
            via_label.SetMirrored(True)
            via_label.SetTextThickness(pcbnew.FromMM(0.15))
            board.Add(via_label)


def draw_silk_line(start_mm, end_mm, layer, board):
    '''
    (For Bottom PCB)
    Draw line on bottom silkscreen (for bregma, lambda, and midline).
    '''
    line = pcbnew.PCB_SHAPE(board)
    line.SetShape(pcbnew.SHAPE_T_SEGMENT)
    line.SetLayer(layer)
    line.SetWidth(pcbnew.FromMM(0.15))
    line.SetStart(pcbnew.VECTOR2I_MM(start_mm[0], start_mm[1]))
    line.SetEnd(pcbnew.VECTOR2I_MM(end_mm[0], end_mm[1]))
    board.Add(line)


def draw_stereotaxic_landmarks(
        board,
        board_offset_x,
        board_offset_y,
        lambda_offset_mm=4.2,
        layer=pcbnew.B_SilkS,
        ):
    '''
    (For Bottom PCB)
    Draw midline, bregma, and lambda silkscreen reference lines.
    '''
    abs_bregma_y = board_offset_y
    abs_lambda_y = abs_bregma_y + lambda_offset_mm

    segments = [
        ((board_offset_x, abs_bregma_y - 2), (board_offset_x, abs_lambda_y + 2)),  # midline
        ((board_offset_x - 3, abs_bregma_y), (board_offset_x + 3, abs_bregma_y)),  # bregma
        ((board_offset_x - 3, abs_lambda_y), (board_offset_x + 3, abs_lambda_y)),  # lambda
    ]
    for start_mm, end_mm in segments:
        draw_silk_line(start_mm, end_mm, layer, board=board)


def draw_magnet_circle(
        center_x,
        center_y,
        radius,
        board,
        b_silk,
        add_keepout=True,
        keepout_margin_mm=0.05,
        keepout_layers=None,
        segments=32,
        ):
    '''
    (For Top and Bottom PCBs)
    Draw circle on bottom silkscreen for where magnets will go (if using).
    Optionally also add keepout areas there to prevent autorouting there.
    '''

    circle = pcbnew.PCB_SHAPE(board)
    circle.SetShape(pcbnew.SHAPE_T_CIRCLE)
    circle.SetLayer(b_silk)
    circle.SetWidth(pcbnew.FromMM(0.15))
    circle.SetCenter(pcbnew.VECTOR2I_MM(center_x, center_y))
    circle.SetStart(pcbnew.VECTOR2I_MM(center_x, center_y))
    circle.SetEnd(pcbnew.VECTOR2I_MM(center_x + radius, center_y))
    board.Add(circle)

    if add_keepout:
        ko = pcbnew.ZONE(board)
        ko.SetIsRuleArea(True)
        ko.SetDoNotAllowTracks(True)
        ko.SetDoNotAllowVias(True)
        ko.SetDoNotAllowPads(False)

        if keepout_layers is None:
            ko.SetLayer(pcbnew.F_Cu)
            ko.SetLayerSet(pcbnew.LSET.AllCuMask())
        else:
            ko.SetLayer(keepout_layers[0])
            lset = pcbnew.LSET()
            for layer_id in keepout_layers:
                lset.AddLayer(layer_id)
            ko.SetLayerSet(lset)

        ko_radius = radius + keepout_margin_mm
        outline = ko.Outline()
        outline.NewOutline()
        for i in range(segments):
            theta = 2.0 * math.pi * i / segments
            px = center_x + ko_radius * math.cos(theta)
            py = center_y + ko_radius * math.sin(theta)
            outline.Append(pcbnew.FromMM(px), pcbnew.FromMM(py))

        board.Add(ko)


def draw_all_magnet_circles(
        board,
        board_offset_x,
        board_offset_y,
        coords=((-3, -3.5), (-3, 7.5), (3, -3.5), (3, 7.5)),
        radius=1.5875,
        b_silk=pcbnew.B_SilkS,
        add_keepout=True,
        keepout_margin_mm=0.05,
        keepout_layers=None,
        ):
    '''
    (For Top and Bottom PCBs)
    Draw magnet silkscreen circles (and optional keepout zones) at each offset.
    '''
    for dx, dy in coords:
        draw_magnet_circle(
            center_x=board_offset_x + dx,
            center_y=board_offset_y + dy,
            radius=radius,
            board=board,
            b_silk=b_silk,
            add_keepout=add_keepout,
            keepout_margin_mm=keepout_margin_mm,
            keepout_layers=keepout_layers,
        )


####################################
## Configure board and auto-route ##
####################################

def configure_board_rules(
    board,
    clearance_mm=0.20,
    track_width_mm=0.15,
    via_diameter_mm=0.45,
    via_drill_mm=0.30,
    min_via_diameter_mm=None,
    hole_clearance_mm=0.20,
    edge_clearance_mm=0.35,
    board_thickness_mm=0.8,
    ref_net_name="Net_REF",
    ref_clearance_mm=0.30,
    ref_track_width_mm=0.20,
):
    '''
    (For Top and Bottom PCBs)
    Configure board-level clearances, compact via geometry, copper-to-edge
    clearance, and a dedicated wider-clearance 'REF' netclass.
    '''
    min_via_dia = min_via_diameter_mm if min_via_diameter_mm is not None else via_diameter_mm

    ds = board.GetDesignSettings()
    ds.m_MinClearance = pcbnew.FromMM(clearance_mm)
    ds.m_CopperEdgeClearance = pcbnew.FromMM(edge_clearance_mm)
    if hasattr(ds, "m_HoleClearance"):
        ds.m_HoleClearance = pcbnew.FromMM(hole_clearance_mm)
    ds.m_TrackMinWidth = pcbnew.FromMM(track_width_mm)
    ds.m_ViasMinSize = pcbnew.FromMM(min_via_dia)
    if hasattr(ds, "m_ViasMinAnnularWidth"):
        ds.m_ViasMinAnnularWidth = pcbnew.FromMM((min_via_dia - via_drill_mm) / 2 - 0.005)
    if hasattr(ds, "m_ViasMinDrill"):
        ds.m_ViasMinDrill = pcbnew.FromMM(via_drill_mm)
    if hasattr(ds, "m_MinThroughDrill"):
        ds.m_MinThroughDrill = pcbnew.FromMM(via_drill_mm)
    ds.SetBoardThickness(pcbnew.FromMM(board_thickness_mm))

    net_settings = ds.m_NetSettings
    default_nc = net_settings.GetDefaultNetclass()
    default_nc.SetClearance(pcbnew.FromMM(clearance_mm))
    default_nc.SetTrackWidth(pcbnew.FromMM(track_width_mm))
    default_nc.SetViaDiameter(pcbnew.FromMM(min_via_dia))
    default_nc.SetViaDrill(pcbnew.FromMM(via_drill_mm))

    # Dedicated REF netclass (wider clearance + slightly wider trace)
    ref_nc = pcbnew.NETCLASS("REF")
    ref_nc.SetClearance(pcbnew.FromMM(ref_clearance_mm))
    ref_nc.SetTrackWidth(pcbnew.FromMM(ref_track_width_mm))
    ref_nc.SetViaDiameter(pcbnew.FromMM(via_diameter_mm))
    ref_nc.SetViaDrill(pcbnew.FromMM(via_drill_mm))

    if hasattr(net_settings, "SetNetclass"):
        net_settings.SetNetclass("REF", ref_nc)
    if hasattr(net_settings, "SetNetclassPatternAssignment"):
        net_settings.SetNetclassPatternAssignment(ref_net_name, "REF")

    return ref_nc


def assign_ref_netclass(
        board,
        ref_net_name="Net_REF",
        ref_nc=None
        ):
    '''
    (For Top and Bottom PCB)
    Bind Net_REF to the 'REF' netclass after pads/nets have been created and
    before ExportSpecctraDSN() runs.
    '''
    net = board.FindNet(ref_net_name)
    if net is None:
        return

    net_settings = board.GetDesignSettings().m_NetSettings
    if hasattr(net_settings, "SetNetclassPatternAssignment"):
        net_settings.SetNetclassPatternAssignment(ref_net_name, "REF")

    if ref_nc is not None and hasattr(net, "SetNetClass"):
        net.SetNetClass(ref_nc)

    if hasattr(board, "SynchronizeNetsAndNetClasses"):
        board.SynchronizeNetsAndNetClasses(False)

    # if binding didn't work b/c names have changed across KiCad versions, error here
    expected_name = ref_nc.GetName() if ref_nc is not None else "REF"
    actual_name = net.GetNetClassName()
    if actual_name != expected_name:
        raise RuntimeError(
            f"Failed to bind '{ref_net_name}' to netclass '{expected_name}' "
            f"(resolved to '{actual_name}')."
        )


def auto_route_board(save_path):
    '''
    (For Top and Bottom PCB)
    Locate the installed Freerouting JAR, export the current board to a Specctra DSN, 
    run the autorouter headlessly, import the finished SES file, and save it.
    '''
    # find the freerouting.jar installed by KiCad PCM
    if sys.platform == 'win32':
        base_path = os.path.expandvars(r"%USERPROFILE%\Documents\KiCad\*\3rdparty\plugins")
    elif sys.platform == 'darwin':
        base_path = os.path.expanduser("~/Documents/KiCad/*/3rdparty/plugins")
    else: # linux
        base_path = os.path.expanduser("~/.local/share/kicad/*/3rdparty/plugins")
        
    search_pattern = os.path.join(base_path, "**", "freerouting*.jar")
    matches = glob.glob(search_pattern, recursive=True)
    
    if not matches:
        raise FileNotFoundError(
            f"Could not find freerouting*.jar under '{base_path}'. "
            "Install the Freerouting plugin via KiCad PCM before running."
        )

    matches.sort()
    jar_path = matches[-1]
    print(f"Found Freerouting JAR: {jar_path}")
    
    # define permanent paths for Specctra files in the project folder
    dsn_path = os.path.abspath(os.path.join(save_path, "autoroute.dsn"))
    ses_path = os.path.abspath(os.path.join(save_path, "autoroute.ses"))
    
    # export the current board state
    print(f"Exporting DSN to {dsn_path}.")
    pcbnew.ExportSpecctraDSN(dsn_path)
    
    # run freerouting
    print("Running Freerouting (KiCad may freeze while it routes).")
    cmd = [
        "java", "-jar", jar_path,
        "-de", dsn_path,
        "-do", ses_path,
        "-mp", "50" 
    ]
    subprocess.run(cmd, check=True)
        
    # import the routed copper paths back into KiCad
    print(f"Importing SES from {ses_path}.")
    pcbnew.ImportSpecctraSES(ses_path)

    # check if any connections were left unrouted and error if true
    board = pcbnew.GetBoard()
    board.BuildConnectivity()
    conn = board.GetConnectivity()
    conn.RecalculateRatsnest()
    unrouted = conn.GetUnconnectedCount(False)
    if unrouted > 0:
        raise RuntimeError(f"Autorouting incomplete: {unrouted} unconnected connection(s) remain.")

    print(f"Autorouting complete! Autorouting file saved at: {ses_path}")
    
    # clean up the input DSN file
    if os.path.exists(dsn_path):
        os.remove(dsn_path)


def finalize_and_route_board(
        board,
        ref_nc,
        output_root,
        project_name,
        ref_net_name="Net_REF",
        ):
    '''
    (For Top and Bottom PCBs)
    Hide footprint references, bind Net_REF, create a timestamped save folder,
    run Freerouting, and save the routed board. Returns (save_path, pcb_path).
    '''
    for module in board.Footprints():
        module.Reference().SetVisible(False)

    assign_ref_netclass(board, ref_net_name=ref_net_name, ref_nc=ref_nc)
    pcbnew.Refresh()

    current_time = datetime.now().strftime("%Y_%m_%d__%H_%M_%S")
    save_path = os.path.join(output_root, current_time)
    os.makedirs(save_path)

    auto_route_board(save_path=save_path)

    pcb_path = os.path.join(save_path, f"{project_name}.kicad_pcb")
    pcbnew.SaveBoard(pcb_path, board)
    return save_path, pcb_path


####################################################
## Ground plane pouring and adding stitching vias ##
####################################################

def add_ground_plane(
        board,
        layer_id,
        net_name="Net_GND",
        clearance_mm=0.12,
        pad_connection=pcbnew.ZONE_CONNECTION_THERMAL,
        thermal_gap_mm=0.15,
        spoke_width_mm=0.15,
        min_thickness_mm=0.10,
        island_removal_mode=pcbnew.ISLAND_REMOVAL_MODE_ALWAYS,
        ):
    '''
    (For Top and Bottom PCB)
    Add a filled ground plane zone spanning the board's EdgeCuts bounding box.
    '''
    net = board.FindNet(net_name)
    if net is None:
        raise ValueError(f"Net '{net_name}' not found on board.")

    bbox = board.GetBoardEdgesBoundingBox()
    x1, y1 = bbox.GetLeft(), bbox.GetTop()
    x2, y2 = bbox.GetRight(), bbox.GetBottom()

    zone = pcbnew.ZONE(board)
    zone.SetLayer(layer_id)
    zone.SetNet(net)

    outline = zone.Outline()
    outline.NewOutline()
    outline.Append(x1, y1)
    outline.Append(x2, y1)
    outline.Append(x2, y2)
    outline.Append(x1, y2)

    zone.SetLocalClearance(pcbnew.FromMM(clearance_mm))
    zone.SetMinThickness(pcbnew.FromMM(min_thickness_mm))
    zone.SetPadConnection(pad_connection)
    zone.SetThermalReliefGap(pcbnew.FromMM(thermal_gap_mm))
    zone.SetThermalReliefSpokeWidth(pcbnew.FromMM(spoke_width_mm))
    zone.SetIslandRemovalMode(island_removal_mode)

    board.Add(zone)
    return zone


def add_stitching_vias(
        board,
        ref_zone,
        target_zones=None,
        net_name="Net_GND",
        scan_step_mm=0.20,
        min_spacing_mm=0.85,
        via_dia_mm=0.45,
        via_drill_mm=0.30,
        clearance_mm=0.12,
        ):
    '''
    (For Top PCB)
    Scan on a fine grid to place through-hole GND stitching vias inside
    narrow ground pockets between traces as well as open pour areas,
    connecting F.Cu, In1.Cu, In2.Cu, and B.Cu together.
    '''
    net = board.FindNet(net_name)
    bbox = board.GetBoardEdgesBoundingBox()
    step = pcbnew.FromMM(scan_step_mm)
    min_spacing = pcbnew.FromMM(min_spacing_mm)
    r = pcbnew.FromMM(via_dia_mm / 2)
    clear = r + pcbnew.FromMM(clearance_mm)
    tracks, pads = list(board.GetTracks()), list(board.GetPads())
    keepouts = [z for z in board.Zones() if z.GetIsRuleArea() and z.GetDoNotAllowVias()]
    placed_positions = []

    def ring(x, y, rad, n_pts=16):
        pts = [pcbnew.VECTOR2I(x, y)]
        for i in range(n_pts):
            theta = 2.0 * math.pi * i / n_pts
            pts.append(pcbnew.VECTOR2I(
                x + int(rad * math.cos(theta)),
                y + int(rad * math.sin(theta)),
            ))
        return pts

    count = 0
    for x in range(bbox.GetLeft() + step, bbox.GetRight(), step):
        for y in range(bbox.GetTop() + step, bbox.GetBottom(), step):
            pos = pcbnew.VECTOR2I(x, y)

            if any(math.hypot(x - px, y - py) < min_spacing for px, py in placed_positions):
                continue

            via_ring = ring(x, y, r)
            clear_ring = ring(x, y, clear)

            # Verify the via sits inside the internal ground plane (and away from Edge_Cuts)
            if not all(ref_zone.HitTestFilledArea(pcbnew.In1_Cu, pt) for pt in via_ring):
                continue

            # Place vias only where F.Cu or B.Cu has filled pour
            if target_zones:
                in_outer_pour = any(
                    all(z.HitTestFilledArea(z.GetLayer(), pt) for pt in via_ring)
                    for z in target_zones
                )
                if not in_outer_pour:
                    continue

            if (not any(k.Outline().Contains(pt) for k in keepouts for pt in clear_ring)
                    and not any(t.HitTest(pos, clear) for t in tracks)
                    and not any(p.HitTest(pos, clear) for p in pads)):
                v = pcbnew.PCB_VIA(board)
                v.SetPosition(pos)
                v.SetWidth(pcbnew.FromMM(via_dia_mm))
                v.SetDrill(pcbnew.FromMM(via_drill_mm))
                v.SetViaType(pcbnew.VIATYPE_THROUGH)
                v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
                v.SetNet(net)
                board.Add(v)
                tracks.append(v)
                placed_positions.append((x, y))
                count += 1

    print(f"Added {count} GND stitching vias.")
    return count


def upgrade_to_4_layer_and_fill(
        pcb_path,
        save_path,
        final_board_rules,
        ref_net_name="Net_REF",
        ref_pad_clearance_mm=None,
        ref_pad_reference=None,
        inner_plane_clearance_mm=0.12,
        inner_pad_connection=pcbnew.ZONE_CONNECTION_THERMAL,
        add_outer_pours=False,
        pour_clearance_mm=0.12,
        stitching_via_kwargs=None,
        ):
    '''
    (For Top and Bottom PCBs)
    Reload a routed 2-layer board, upgrade it to 4 layers, add inner ground
    planes (and optional F.Cu/B.Cu pours with stitching vias), fill zones,
    save, and run DRC. Returns the finalized board.
    '''
    final_board = pcbnew.LoadBoard(pcb_path)
    final_board.SetCopperLayerCount(4)
    final_ref_nc = configure_board_rules(final_board, **final_board_rules)
    assign_ref_netclass(final_board, ref_net_name=ref_net_name, ref_nc=final_ref_nc)

    if ref_pad_clearance_mm is not None:
        clearance_iu = pcbnew.FromMM(ref_pad_clearance_mm)
        for fp in final_board.GetFootprints():
            if ref_pad_reference is not None:
                if fp.GetReference() == ref_pad_reference:
                    for pad in fp.Pads():
                        pad.SetLocalClearance(clearance_iu)
            else:
                for pad in fp.Pads():
                    if (
                        pad.GetNetname() == ref_net_name
                        and pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH
                    ):
                        pad.SetLocalClearance(clearance_iu)

    pcbnew.SaveBoard(pcb_path, final_board)

    in1_zone = add_ground_plane(
        final_board,
        pcbnew.In1_Cu,
        net_name="Net_GND",
        clearance_mm=inner_plane_clearance_mm,
        pad_connection=inner_pad_connection,
    )
    add_ground_plane(
        final_board,
        pcbnew.In2_Cu,
        net_name="Net_GND",
        clearance_mm=inner_plane_clearance_mm,
        pad_connection=inner_pad_connection,
    )

    outer_zones = []
    if add_outer_pours:
        f_zone = add_ground_plane(
            final_board,
            pcbnew.F_Cu,
            net_name="Net_GND",
            clearance_mm=pour_clearance_mm,
            pad_connection=pcbnew.ZONE_CONNECTION_THERMAL,
            island_removal_mode=pcbnew.ISLAND_REMOVAL_MODE_NEVER,
        )
        b_zone = add_ground_plane(
            final_board,
            pcbnew.B_Cu,
            net_name="Net_GND",
            clearance_mm=pour_clearance_mm,
            pad_connection=pcbnew.ZONE_CONNECTION_FULL,
            island_removal_mode=pcbnew.ISLAND_REMOVAL_MODE_NEVER,
        )
        outer_zones = [f_zone, b_zone]

    filler = pcbnew.ZONE_FILLER(final_board)
    filler.Fill(final_board.Zones())

    if outer_zones and stitching_via_kwargs is not None:
        add_stitching_vias(
            final_board,
            ref_zone=in1_zone,
            target_zones=outer_zones,
            net_name="Net_GND",
            **stitching_via_kwargs,
        )
        for zone in outer_zones:
            zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        filler.Fill(final_board.Zones())

    pcbnew.SaveBoard(pcb_path, final_board)
    pcbnew.Refresh()

    run_DRC(save_path=save_path, pcb_path=pcb_path)
    return final_board


##################################################
## Final checks, generate files, and save plots ##
##################################################

def run_DRC(
        save_path,
        pcb_path,
        ):
    '''
    (For Top and Bottom PCB)
    Run DRC using subprocess to ensure no errors prior to making JLCPCB files
    '''

    kicad_cli = shutil.which("kicad-cli")
    if kicad_cli is None:
        macos_cli = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
        if os.path.exists(macos_cli):
            kicad_cli = macos_cli
        else:
            raise FileNotFoundError(
                "Could not locate 'kicad-cli' on PATH or in /Applications/KiCad/KiCad.app/Contents/MacOS/."
            )

    subprocess.run([
        kicad_cli, "pcb", "drc",
        "--severity-error", "--exit-code-violations",
        "--output", os.path.join(save_path, "drc_report.txt"),
        pcb_path,
    ], check=True)


def export_channel_map(save_path, matched_pairs):
    '''
    (For Bottom PCB)
    Write channel_map.csv mapping inner via brain regions to outer PTH channels.
    '''
    rows = [['Region', 'Type', 'AP', 'ML', 'DV', 'Ch']]
    for region, ch, _ in matched_pairs:
        rows.append([region['ch'], region['type'], region['ap'], region['ml'], region['dv'], ch['ch']])

    csv_path = os.path.join(save_path, "channel_map.csv")
    with open(csv_path, mode="w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows(rows)


def export_bom_and_positions(
        save_path,
        project_name,
        footprint_name,
        connector_x,
        connector_y,
        rotation_deg,
        designator="J1",
        layer="Top",
        ):
    '''
    (For Top PCB)
    Write JLCPCB-compatible BOM and component placement CSV files for J1.
    '''
    bom_path = os.path.join(save_path, f"{project_name}_BOM.csv")
    with open(bom_path, mode="w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows([
            ['Comment', 'Designator', 'Footprint', 'LCSC Part #'],
            [footprint_name, designator, footprint_name, ''],
        ])

    pos_path = os.path.join(save_path, f"{project_name}_positions.csv")
    with open(pos_path, mode="w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows([
            ['Designator', 'Mid X', 'Mid Y', 'Rotation', 'Layer'],
            [designator, f"{connector_x:.4f}mm", f"{-connector_y:.4f}mm", rotation_deg % 360, layer],
        ])


def generate_jlcpcb_files(
        board,
        save_path,
        project_name="pcb"
        ):
    '''
    (For Top and Bottom PCBs)
    Generate JLCPCB-compatible Gerber and Drill files, 
    and package them into a ZIP archive ready for upload.
    '''
    print("Generating Gerber and Drill files for JLCPCB.")
    
    # create output folder
    output_dir = os.path.join(save_path, f"{project_name}_Gerbers")
    if os.path.exists(output_dir):
        shutil.rmtree(output_dir)
    os.makedirs(output_dir)

    # set up Plot Controller for Gerbers
    pctl = pcbnew.PLOT_CONTROLLER(board)
    popt = pctl.GetPlotOptions()
    
    popt.SetOutputDirectory(output_dir)
    popt.SetPlotFrameRef(False)
    popt.SetSketchPadLineWidth(pcbnew.FromMM(0.1))
    popt.SetAutoScale(False)
    popt.SetScale(1)
    popt.SetMirror(False)
    popt.SetUseGerberAttributes(True)
    popt.SetUseGerberProtelExtensions(False)
    popt.SetUseAuxOrigin(False) 
    popt.SetSubtractMaskFromSilk(True) # Clears silkscreen off your copper pads
    popt.SetCreateGerberJobFile(True)
    
    # define all the layers JLCPCB needs except inner layers
    layers = [
        ("F_Cu", pcbnew.F_Cu, "Top Copper"),
        ("B_Cu", pcbnew.B_Cu, "Bottom Copper"),
        ("F_SilkS", pcbnew.F_SilkS, "Top Silkscreen"),
        ("B_SilkS", pcbnew.B_SilkS, "Bottom Silkscreen"),
        ("F_Mask", pcbnew.F_Mask, "Top Solder Mask"),
        ("B_Mask", pcbnew.B_Mask, "Bottom Solder Mask"),
        ("F_Paste", pcbnew.F_Paste, "Top Solder Paste"),
        ("B_Paste", pcbnew.B_Paste, "Bottom Solder Paste"),
        ("Edge_Cuts", pcbnew.Edge_Cuts, "Board Outline")
    ]

    # check if board used inner layers during autorouting. if so, make inner layers copper
    if board.GetCopperLayerCount() >= 4:
        layers.extend([
            ("In1_Cu", pcbnew.In1_Cu, "Inner 1 Copper"),
            ("In2_Cu", pcbnew.In2_Cu, "Inner 2 Copper"),
        ])
    
    # generate a .gbr file for each layer
    for name, layer_id, desc in layers:
        pctl.SetLayer(layer_id)
        pctl.OpenPlotfile(name, pcbnew.PLOT_FORMAT_GERBER, desc)
        pctl.PlotLayer()
    pctl.ClosePlot()
    
    # set up Excellon Writer for Drill files (.drl)
    drlwriter = pcbnew.EXCELLON_WRITER(board)
    
    mirror = False
    minimalHeader = False
    offset = pcbnew.VECTOR2I(0, 0) # Use absolute board coordinates
    mergeNPTH = False 
    
    drlwriter.SetOptions(mirror, minimalHeader, offset, mergeNPTH)
    drlwriter.SetFormat(True) # metric format
    
    # create the drill files in the same output directory
    drlwriter.CreateDrillandMapFilesSet(pctl.GetPlotDirName(), True, False)
    
    # zip the folder for JLCPCB Upload
    zip_filename = os.path.join(save_path, f"{project_name}_JLCPCB_Production")
    shutil.make_archive(zip_filename, 'zip', output_dir)
    print(f"JLCPCB file saved at: {zip_filename}.zip")


def plot_pcb(
        board,
        save_path
        ):
    '''
    (For Top and Bottom PCBs)
    Plot and save SVGs of the top and bottom view of the PCB.
    '''
    fig_path = os.path.join(save_path, 'figures')
    os.makedirs(fig_path, exist_ok=True)

    # Calculate board bounding box (using edge cuts) for tight cropping
    bbox = board.GetBoardEdgesBoundingBox()
    margin = 2.0  # in mm
    x = pcbnew.ToMM(bbox.GetX()) - margin
    y = pcbnew.ToMM(bbox.GetY()) - margin
    w = pcbnew.ToMM(bbox.GetWidth()) + margin * 2
    h = pcbnew.ToMM(bbox.GetHeight()) + margin * 2

    pctl = pcbnew.PLOT_CONTROLLER(board)
    popt = pctl.GetPlotOptions()
    popt.SetOutputDirectory(fig_path)
    popt.SetPlotFrameRef(False)
    popt.SetAutoScale(False)
    popt.SetScale(1)
    popt.SetMirror(False)
    popt.SetDrillMarksType(pcbnew.DRILL_MARKS_FULL_DRILL_SHAPE)
    popt.SetSkipPlotNPTH_Pads(False)
    pctl.SetColorMode(True)

    try:
        settings_manager = pcbnew.GetSettingsManager()
        popt.SetColorSettings(settings_manager.GetColorSettings("kicad-default"))
    except AttributeError:
        pass

    def crop_and_style_svg(filepath, mirror_x=False, bg_color='#2b2b2b'):
        with open(filepath, 'r', encoding='utf-8') as f:
            svg_data = f.read()

        vb_x = -x - w if mirror_x else x
        svg_data = re.sub(r'(<svg[^>]*?)viewBox="[^"]*"', rf'\1viewBox="{vb_x} {y} {w} {h}"', svg_data, count=1)
        svg_data = re.sub(r'(<svg[^>]*?)width="[^"]*"', rf'\1width="{w}mm"', svg_data, count=1)
        svg_data = re.sub(r'(<svg[^>]*?)height="[^"]*"', rf'\1height="{h}mm"', svg_data, count=1)

        bg_rect = f'<rect x="{vb_x - 1}" y="{y - 1}" width="{w + 2}" height="{h + 2}" fill="{bg_color}"/>'
        if mirror_x:
            svg_data = re.sub(r'(<svg[^>]*>)', rf'\1\n{bg_rect}\n<g transform="scale(-1, 1)">', svg_data, count=1)
            svg_data = re.sub(r'(</svg>)', r'</g>\n\1', svg_data)
        else:
            svg_data = re.sub(r'(<svg[^>]*>)', rf'\1\n{bg_rect}', svg_data, count=1)

        if 'style="background-color' not in svg_data:
            svg_data = re.sub(r'(<svg[^>]*)>', fr'\1 style="background-color: {bg_color};">', svg_data, count=1)

        with open(filepath, 'w', encoding='utf-8') as f:
            f.write(svg_data)

    has_inner_layers = board.GetCopperLayerCount() > 2
    views = [
        (
            "top_view",
            "Top View",
            [pcbnew.Edge_Cuts, *([pcbnew.In2_Cu, pcbnew.In1_Cu] if has_inner_layers else []), pcbnew.F_Cu, pcbnew.F_SilkS],
            False,
        ),
        (
            "bottom_view",
            "Bottom View",
            [pcbnew.Edge_Cuts, *([pcbnew.In1_Cu, pcbnew.In2_Cu] if has_inner_layers else []), pcbnew.B_Cu, pcbnew.B_SilkS],
            True,
        ),
    ]

    for filename, desc, layers, mirror_x in views:
        pctl.OpenPlotfile(filename, pcbnew.PLOT_FORMAT_SVG, desc)
        pctl.SetColorMode(True)
        for layer in layers:
            pctl.SetLayer(layer)
            pctl.PlotLayer()
        pctl.ClosePlot()
        crop_and_style_svg(pctl.GetPlotFileName(), mirror_x=mirror_x)

    print(f"Top and bottom view SVGs saved to {fig_path}")


def cleanup_editor_and_prl(close_editor=True):
    '''
    (For Top and Bottom PCBs)
    Optionally close the KiCad PCB Editor window and remove any local .kicad_prl file.
    '''
    if close_editor:
        for window in wx.GetTopLevelWindows():
            title = window.GetTitle()
            if "PCB Editor" in title or "pcbnew" in title.lower():
                window.Destroy()
    pcbnew.Refresh()

    for filename in os.listdir(os.getcwd()):
        if filename.endswith('kicad_prl'):
            os.remove(os.path.join(os.getcwd(), filename))
            break
