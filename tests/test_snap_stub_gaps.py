#!/usr/bin/env python3
"""snap_stub_gaps closes a small same-net gap when clear, and refuses when the
connector would violate another net's clearance or the gap is too big (#84).

    python3 tests/test_snap_stub_gaps.py
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'py_router'))  # #522
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'py_tools'))  # #522

from kicad_parser import Segment, Via
from pcb_modification import snap_stub_gaps


def _seg(x1, y1, x2, y2, net=5, layer='F.Cu', w=0.1):
    return Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2, width=w, layer=layer, net_id=net)


def _pcb(segments, pads_by_net=None):
    nets = {}
    for s in segments:
        nets.setdefault(s.net_id, SimpleNamespace(pads=[]))
    pbn = pads_by_net or {}
    for nid, pads in pbn.items():
        nets.setdefault(nid, SimpleNamespace(pads=pads))
        nets[nid].pads = pads
    return SimpleNamespace(segments=list(segments), vias=[],
                           pads_by_net=pbn, nets=nets)


class Cfg:
    clearance = 0.1


def run():
    fails = []
    checks = 0

    def check(name, cond):
        nonlocal checks
        checks += 1
        if not cond:
            fails.append(name)

    # 1. A stub ends 0.12mm short of a same-net trace (gap < 1.5*0.1=0.15); no
    #    other nets -> snapped with one connector.
    trunk = _seg(0, 0, 10, 0)                 # horizontal trace at y=0
    stub = _seg(5, 2, 5, 0.12)                # vertical stub ending 0.12mm above trunk
    pcb = _pcb([trunk, stub])
    results = []
    n = snap_stub_gaps(results, pcb, {5}, Cfg())
    check("1 one connector added", n == 1)
    check("1 connector lands on trunk", results and
          abs(results[0]['new_segments'][0].end_y - 0.0) < 1e-6)

    # 2. Gap too big (0.4mm > 1.5*0.1) -> not snapped.
    pcb2 = _pcb([_seg(0, 0, 10, 0), _seg(5, 2, 5, 0.4)])
    r2 = []
    check("2 gap beyond limit not snapped", snap_stub_gaps(r2, pcb2, {5}, Cfg()) == 0)

    # 3. Another net's trace sits in the connector's path (within clearance) ->
    #    snap refused.
    trunk3 = _seg(0, 0, 10, 0, net=5)
    stub3 = _seg(5, 2, 5, 0.12, net=5)
    blocker = _seg(4, 0.06, 6, 0.06, net=9)   # net 9 right between stub end and trunk
    pcb3 = _pcb([trunk3, stub3, blocker])
    r3 = []
    check("3 blocked connector refused", snap_stub_gaps(r3, pcb3, {5}, Cfg()) == 0)

    # 4. Stub to a same-net pad just outside its copper -> snapped onto the pad.
    pad = SimpleNamespace(global_x=5.0, global_y=0.0, size_x=0.5, size_y=0.5,
                          layers=['F.Cu'], rotation=0.0)
    stub4 = _seg(5, 0.6, 5, 0.37, net=5)      # ends 0.12mm above pad copper edge (0.25)
    pcb4 = _pcb([stub4], pads_by_net={5: [pad]})
    r4 = []
    check("4 snap to pad copper", snap_stub_gaps(r4, pcb4, {5}, Cfg()) == 1)

    # 5. Another net's copper pour (zone) lies in the connector's path -> refused
    #    (the connector must not enter another net's plane).
    trunk5 = _seg(0, 0, 10, 0, net=5)
    stub5 = _seg(5, 2, 5, 0.12, net=5)
    zone = SimpleNamespace(net_id=9, net_name='GND', layer='F.Cu',
                           polygon=[(4, 0.02), (6, 0.02), (6, 0.1), (4, 0.1)])
    pcb5 = _pcb([trunk5, stub5])
    pcb5.zones = [zone]
    r5 = []
    check("5 connector into another net's pour refused", snap_stub_gaps(r5, pcb5, {5}, Cfg()) == 0)

    # 6. (#281) The connector would cross a board CUTOUT (reverse-mount LED
    #    window) -> refused, even though no foreign copper is in the way.
    trunk6 = _seg(0, 0, 10, 0, net=5)
    stub6 = _seg(5, 2, 5, 0.12, net=5)
    pcb6 = _pcb([trunk6, stub6])
    pcb6.board_info = SimpleNamespace(
        board_outline=[(-5, -5), (15, -5), (15, 10), (-5, 10)],
        board_cutouts=[[(4.5, 0.03), (5.5, 0.03), (5.5, 0.09), (4.5, 0.09)]])
    r6 = []
    check("6 connector across a cutout refused (#281)",
          snap_stub_gaps(r6, pcb6, {5}, Cfg()) == 0)
    # ...and with the cutout elsewhere the same snap succeeds.
    pcb6b = _pcb([_seg(0, 0, 10, 0, net=5), _seg(5, 2, 5, 0.12, net=5)])
    pcb6b.board_info = SimpleNamespace(
        board_outline=[(-5, -5), (15, -5), (15, 10), (-5, 10)],
        board_cutouts=[[(8, 5), (9, 5), (9, 6), (8, 6)]])
    r6b = []
    check("6b connector clear of cutout snapped",
          snap_stub_gaps(r6b, pcb6b, {5}, Cfg()) == 1)

    # 7. (#281) A 'custom'-shaped pad's size is only a bounding box; when a
    #    coincident non-custom anchor pad exists, the snap must target the
    #    anchor's (smaller, real-copper) extent -- here the custom bbox corner
    #    is within snap range but the anchor is not, so no connector.
    custom = SimpleNamespace(global_x=5.0, global_y=-1.0, size_x=0.5, size_y=2.2,
                             layers=['F.Cu'], rotation=0.0, shape='custom',
                             component_ref='LED1', pad_number='1')
    anchor = SimpleNamespace(global_x=5.0, global_y=-1.0, size_x=0.5, size_y=0.8,
                             layers=['F.Cu'], rotation=0.0, shape='roundrect',
                             component_ref='LED1', pad_number='1')
    stub7 = _seg(5, 0.5, 5, 0.22, net=5)   # 0.12 above custom bbox top (0.1)
    pcb7 = _pcb([stub7], pads_by_net={5: [custom, anchor]})
    r7 = []
    check("7 custom pad bbox not trusted when anchor exists",
          snap_stub_gaps(r7, pcb7, {5}, Cfg()) == 0)

    def c49_board(return_layer='F.Cu', return_net=5, corner_only=False):
        # ADCFE C49/1 and its already-routed via landing, in board mm. The
        # rounded corner is NOT the bounding-box target (23.13, 70.725).
        c49 = SimpleNamespace(global_x=22.63, global_y=70.0,
                              size_x=1.0, size_y=1.45, shape='roundrect',
                              roundrect_rratio=0.25, rect_rotation=0.0,
                              layers=['F.Cu'], pad_type='smd', drill=0.0,
                              component_ref='C49', pad_number='1')
        landing = _seg(23.2, 70.6, 23.2, 71.0, w=0.2)
        inner = (22.13, 70.725) if corner_only else (22.6, 70.0)
        ret = _seg(23.2, 70.6, *inner, layer=return_layer,
                   net=return_net, w=0.2)
        pcb = _pcb([landing, ret], {5: [c49]})
        pcb.vias = [Via(x=23.2, y=71.0, size=0.6, drill=0.3,
                        layers=['F.Cu', 'B.Cu'], net_id=5)]
        return pcb

    # 8. A via-anchored degree-one endpoint is already connected to the pad
    # through a longer same-layer path. The old pass adds the exact redundant
    # spur that creates the native connection_width microvoid beside C49.
    pcb8 = c49_board()
    original8 = list(pcb8.segments)
    r8 = []
    check("8 C49 redundant roundrect-corner spur suppressed",
          snap_stub_gaps(r8, pcb8, {5}, Cfg()) == 0)
    check("8 existing input copper unchanged", pcb8.segments == original8 and not r8)

    # Exact endpoint components must not conflate projected crossings on a
    # different layer, or a path with another net's identical coordinates.
    pcb9 = c49_board(return_layer='B.Cu')
    r9 = []
    check("9 opposite-layer return is not same-layer proof",
          snap_stub_gaps(r9, pcb9, {5}, Cfg()) > 0)
    pcb10 = c49_board(return_net=9)
    r10 = []
    # The foreign return blocks the snap; it must not be credited as a path.
    # Test the source component independently with the foreign path remote
    # from the connector but still sharing its other endpoint coordinates.
    pcb10.segments[1] = _seg(23.2, 70.6, 22.6, 70.0, net=9, layer='B.Cu', w=0.2)
    check("10 another net's return is not connectivity proof",
          snap_stub_gaps(r10, pcb10, {5}, Cfg()) > 0)
    pcb11 = c49_board(corner_only=True)
    r11 = []
    check("11 a roundrect bbox corner is not a pad-copper anchor",
          snap_stub_gaps(r11, pcb11, {5}, Cfg()) > 0)

    # 12. Do not skip a source just because a via anchors it. This via's
    # radius is 0.2; the real pad edge is 0.25 away, so the snap is needed.
    pad12 = SimpleNamespace(global_x=-0.5, global_y=0.0,
                            size_x=0.5, size_y=0.5, shape='rect',
                            rect_rotation=0.0, layers=['F.Cu'],
                            pad_type='smd', drill=0.0)
    pcb12 = _pcb([_seg(1, 0, 0, 0, w=0.2)], {5: [pad12]})
    pcb12.vias = [Via(x=0, y=0, size=0.4, drill=0.2,
                     layers=['F.Cu', 'B.Cu'], net_id=5)]
    r12 = []
    check("12 anchored via still snaps to disconnected pad",
          snap_stub_gaps(r12, pcb12, {5}, Cfg()) == 1)
    check("12 load-bearing pad snap lands on copper",
          bool(r12) and (r12[0]['new_segments'][0].end_x,
                         r12[0]['new_segments'][0].end_y) == (-0.25, 0.0))

    # 13. The same anchored-via positive case, targeting a disconnected trace.
    pcb13 = _pcb([_seg(1, 0, 0, 0, w=0.2),
                  _seg(-0.3, -1, -0.3, 1, w=0.1)])
    pcb13.vias = [Via(x=0, y=0, size=0.4, drill=0.2,
                     layers=['F.Cu', 'B.Cu'], net_id=5)]
    r13 = []
    check("13 anchored via still snaps to disconnected trace",
          snap_stub_gaps(r13, pcb13, {5}, Cfg()) == 1)

    # 14. A long exact U-path must not get a closing chord merely because its
    # two free endpoints are close. Conversely, a tiny literal break in that
    # return path cannot be rounded away as connectivity proof.
    chain14 = [_seg(0, 0, 0, 2), _seg(0, 2, 1, 2),
               _seg(1, 2, 1, 0), _seg(1, 0, 0.12, 0)]
    pcb14 = _pcb(chain14)
    check("14 exact trace path suppresses redundant loop",
          snap_stub_gaps([], pcb14, {5}, Cfg()) == 0)
    chain15 = [_seg(0, 0, 0, 2), _seg(0, 2.00001, 1, 2),
               _seg(1, 2, 1, 0), _seg(1, 0, 0.12, 0)]
    pcb15 = _pcb(chain15)
    check("15 near-coincident vertices do not prove an exact return path",
          snap_stub_gaps([], pcb15, {5}, Cfg()) > 0)

    # 16. A same-layer trace reaches the target via center already; the via
    # surface is nearer than its center but is not a new component to connect.
    pcb16 = _pcb([_seg(0, 0, 0, 2), _seg(0, 2, 1, 2),
                  _seg(1, 2, 1, 0), _seg(1, 0, 0.35, 0)])
    pcb16.vias = [Via(x=0.35, y=0, size=0.6, drill=0.3,
                     layers=['F.Cu', 'B.Cu'], net_id=5)]
    check("16 already-connected target via receives no chord",
          snap_stub_gaps([], pcb16, {5}, Cfg()) == 0)

    # Migration guards: a legitimate disconnected-target snap must still use
    # upstream's foreign-class and layer-rule clearances, not a flat scalar.
    def ruled_board(foreign_x):
        return _pcb([_seg(0, 0, 10, 0), _seg(5, 2, 5, 0.12),
                     _seg(foreign_x, -1, foreign_x, 1, net=9)])

    check("17 ordinary foreign clearance still permits the gap repair",
          snap_stub_gaps([], ruled_board(5.3), {5}, Cfg()) == 1)
    class_cfg = SimpleNamespace(clearance=0.1, net_clearances={9: 0.25})
    check("17 foreign wider class still blocks the gap repair",
          snap_stub_gaps([], ruled_board(5.3), {5}, class_cfg) == 0)
    seen_rules = []

    def layer_rule(layer, fallback):
        seen_rules.append((layer, fallback))
        return 0.1

    rule_cfg = SimpleNamespace(clearance=0.25,
                               obstacle_clearance=lambda net_id: 0.15,
                               layer_clearance=layer_rule)
    check("18 layer rule replaces the selected net's clearance",
          snap_stub_gaps([], ruled_board(5.22), {5}, rule_cfg) == 1 and
          seen_rules == [('F.Cu', 0.15)])
    rule_cfg.layer_clearance = lambda layer, fallback: 0.2
    check("18 tightened layer rule still blocks the same repair",
          snap_stub_gaps([], ruled_board(5.22), {5}, rule_cfg) == 0)

    print("=" * 60)
    if fails:
        for f in fails:
            print(f"  FAIL  {f}")
        print(f"\n{len(fails)} failure(s)")
        return 1
    print("  PASS  snaps a clear small gap (trace + pad), refuses a too-big gap,")
    print("        a connector blocked by another net / a pour / a board cutout,")
    print("        and suppresses only proven same-layer connected-target loops")
    print(f"\n{checks}/{checks} checks passed")
    return 0


if __name__ == '__main__':
    sys.exit(run())
