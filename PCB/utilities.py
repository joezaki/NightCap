import sys
import os
import glob
import subprocess

import pcbnew
import csv
import math
from functools import partial
import shutil
import re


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


def add_outer_holes(
    outer_holes_csv,
    board,
    board_offset_x,
    board_offset_y,
    pad_diameter_mm=0.9,
    drill_diameter_mm=0.5, # for a 0.3mm diameter header pins
):
    '''
    (For Top and Bottom PCBs)
    Given a path to a CSV file of outer pad coordinates, add a through-hole
    (PTH) pad sized for header pins for each coordinate to the board.
    '''
    outer_pads = []
    with open(outer_holes_csv, 'r') as f:
        reader = csv.reader(f)
        header = next(reader)  # columns are Ch, X, Y
        ref_counts = {}
        for row in reader:
            ch, x, y = row[0], float(row[1]), float(row[2])
            x += board_offset_x
            y += board_offset_y

            ref_counts[ch] = ref_counts.get(ch, 0) + 1
            ref_name = f"Pad_{ch}" if ref_counts[ch] == 1 else f"Pad_{ch}_{ref_counts[ch]}"

            footprint = pcbnew.FOOTPRINT(board)
            footprint.SetFPID(pcbnew.LIB_ID("Generated", "HeaderPad"))
            footprint.SetPosition(pcbnew.VECTOR2I_MM(x, y))
            footprint.SetReference(ref_name)
            footprint.SetValue(ch)

            # add pad, configure as PTH, and translate
            pad = pcbnew.PAD(footprint)
            pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetSize(pcbnew.VECTOR2I_MM(pad_diameter_mm, pad_diameter_mm))
            pad.SetDrillSize(pcbnew.VECTOR2I_MM(drill_diameter_mm, drill_diameter_mm))
            pad.SetPosition(pcbnew.VECTOR2I_MM(x, y))
            pad.SetLayerSet(pcbnew.PAD.PTHMask())
            pad.SetPadName(ch)
            footprint.Add(pad)

            # courtyard sized to actual pad radius
            courtyard_radius = pad_diameter_mm / 2 + 0.05
            courtyard = pcbnew.PCB_SHAPE(footprint)
            courtyard.SetShape(pcbnew.SHAPE_T_CIRCLE)
            courtyard.SetLayer(pcbnew.F_CrtYd)
            courtyard.SetWidth(pcbnew.FromMM(0.05))
            courtyard.SetCenter(pcbnew.VECTOR2I_MM(x, y))
            courtyard.SetStart(pcbnew.VECTOR2I_MM(x, y))
            courtyard.SetEnd(pcbnew.VECTOR2I_MM(x + courtyard_radius, y))
            footprint.Add(courtyard)

            outer_pads.append({'x': x, 'y': y, 'obj': pad, 'ch': ch})
            board.Add(footprint)

    return outer_pads


def add_inner_vias(
        brain_regions_csv,
        board,
        board_offset_x,
        board_offset_y,
        pad_diameter_mm=0.65,
        drill_diameter_mm=0.3
        ):
    '''
    (For Bottom PCB)
    Given a path to a CSV file of stereotaxic coordinates,
    add a via for each brain region to the board.
    '''

    inner_vias = []
    with open(brain_regions_csv, 'r') as f:
        reader = csv.reader(f)
        header = next(reader) # skip header
        ref_counts = {}
        for row in reader:
            ch, x, y = row[0], float(row[1]), -float(row[2])
            ap, ml, dv = row[2], row[1], row[3]
            x += board_offset_x
            y += board_offset_y

            ref_counts[ch] = ref_counts.get(ch, 0) + 1
            ref_name = f"Via_{ch}" if ref_counts[ch] == 1 else f"Via_{ch}_{ref_counts[ch]}"

            # create footprint wrapper for the wire hole
            footprint = pcbnew.FOOTPRINT(board)
            footprint.SetFPID(pcbnew.LIB_ID("Generated", "WireHole"))
            footprint.SetPosition(pcbnew.VECTOR2I_MM(x, y))
            footprint.SetReference(ref_name)

            # create plated through-hole (PTH) pad
            pad = pcbnew.PAD(footprint)
            pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)

            # size and position
            pad.SetSize(pcbnew.VECTOR2I_MM(pad_diameter_mm, pad_diameter_mm))
            pad.SetDrillSize(pcbnew.VECTOR2I_MM(drill_diameter_mm, drill_diameter_mm))
            pad.SetPosition(pcbnew.VECTOR2I_MM(x, y))
            pad.SetLayerSet(pad.PTHMask()) 
            pad.SetPadName(ch)
            footprint.Add(pad)
            board.Add(footprint)

            inner_vias.append({
                'x': x,
                'y': y,
                'obj': pad,
                'ch': ch,
                'ap':ap,
                'ml':ml,
                'dv':dv
                })
    return inner_vias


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
        s_vias = [v for v in inner_vias if v["ch"].strip().upper() == special]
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
        v for v in inner_vias if v["ch"].strip().upper() not in special_names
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
    
    with open(brain_regions_csv, 'r') as f:
        reader = csv.reader(f)
        header = next(reader)
        for row in reader:
            region = row[0]
            # Calculate raw position identical to via placement
            raw_x = float(row[1]) + board_offset_x
            raw_y = -float(row[2]) + board_offset_y
            
            # Shift initial x position to left if on left hemisphere, right if right
            text_str = region.split('_')[0]
            offset_x = 0.55 + (0.28 * len(text_str))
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


def configure_board_rules(
    board,
    clearance_mm=0.20,
    track_width_mm=0.15,
    via_diameter_mm=0.45,
    via_drill_mm=0.20,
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


def add_ground_plane(
        board,
        layer_id,
        net_name="Net_GND",
        clearance_mm=0.12,
        pad_connection=pcbnew.ZONE_CONNECTION_THERMAL,
        thermal_gap_mm=0.15,
        spoke_width_mm=0.15,
        min_thickness_mm=0.09,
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
        via_dia_mm=0.40,
        via_drill_mm=0.20,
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
    os.makedirs(fig_path)

    # calculate board bounding box (using edge cuts) for tight cropping
    bbox = None
    for item in board.GetDrawings():
        if item.GetLayer() == pcbnew.Edge_Cuts:
            item_bbox = item.GetBoundingBox()
            if bbox is None:
                bbox = item_bbox
            else:
                bbox.Merge(item_bbox)
    x = bbox.GetX() / 1e6
    y = bbox.GetY() / 1e6
    w = bbox.GetWidth() / 1e6
    h = bbox.GetHeight() / 1e6
    
    # add margin around the board
    margin = 2.0 # in mm
    x -= margin
    y -= margin
    w += margin * 2
    h += margin * 2

    # initialize and configure plot controller
    pctl = pcbnew.PLOT_CONTROLLER(board)
    popt = pctl.GetPlotOptions()
    popt.SetOutputDirectory(fig_path)
    popt.SetPlotFrameRef(False)
    popt.SetAutoScale(False)
    popt.SetScale(1)
    popt.SetMirror(False) # to make absolute coordinates match the bounding box
    popt.SetDrillMarksType(pcbnew.DRILL_MARKS_FULL_DRILL_SHAPE)
    popt.SetSkipPlotNPTH_Pads(False)
    pctl.SetColorMode(True)
    
    # apply modern KiCad color settings (KiCad 7+), otherwise pass
    try:
        settings_manager = pcbnew.GetSettingsManager()
        popt.SetColorSettings(settings_manager.GetColorSettings("kicad-default"))
    except AttributeError:
        pass

    def crop_and_style_svg(filepath, mirror_x=False, bg_color='#2b2b2b'):
        '''
        Helper to crop the canvas, apply mirroring, and add dark mode background.
        '''
        with open(filepath, 'r', encoding='utf-8') as f:
            svg_data = f.read()
            
        if mirror_x: # if bottom view, apply mirror and inject background
            vb_x = -x - w
        else: # top view
            vb_x = x

        svg_data = re.sub(r'(<svg[^>]*?)viewBox="[^"]*"', rf'\1viewBox="{vb_x} {y} {w} {h}"', svg_data, count=1)
        svg_data = re.sub(r'(<svg[^>]*?)width="[^"]*"', rf'\1width="{w}mm"', svg_data, count=1)
        svg_data = re.sub(r'(<svg[^>]*?)height="[^"]*"', rf'\1height="{h}mm"', svg_data, count=1)

        # add pixels to bg to prevent empty edge pixels
        bg_x = vb_x - 1
        bg_y = y - 1
        bg_w = w + 2
        bg_h = h + 2
        bg_rect = f'<rect x="{bg_x}" y="{bg_y}" width="{bg_w}" height="{bg_h}" fill="{bg_color}"/>'
        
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

    # draw top view
    pctl.OpenPlotfile("top_view", pcbnew.PLOT_FORMAT_SVG, "Top View")
    pctl.SetColorMode(True)
    top_layers = [pcbnew.Edge_Cuts]
    if has_inner_layers:
        top_layers.extend([pcbnew.In2_Cu, pcbnew.In1_Cu])
    top_layers.extend([pcbnew.F_Cu, pcbnew.F_SilkS])
    for layer in top_layers:
        pctl.SetLayer(layer)
        pctl.PlotLayer()
    pctl.ClosePlot()
    
    top_filepath = pctl.GetPlotFileName()
    crop_and_style_svg(top_filepath, mirror_x=False)

    # draw bottom view
    pctl.OpenPlotfile("bottom_view", pcbnew.PLOT_FORMAT_SVG, "Bottom View")
    pctl.SetColorMode(True)
    bot_layers = [pcbnew.Edge_Cuts]
    if has_inner_layers:
        bot_layers.extend([pcbnew.In1_Cu, pcbnew.In2_Cu])
    bot_layers.extend([pcbnew.B_Cu, pcbnew.B_SilkS])
    for layer in bot_layers:
        pctl.SetLayer(layer)
        pctl.PlotLayer()
    pctl.ClosePlot()
    
    bot_filepath = pctl.GetPlotFileName()
    crop_and_style_svg(bot_filepath, mirror_x=True)
    
    print(f"Top and bottom view SVGs saved to {fig_path}")