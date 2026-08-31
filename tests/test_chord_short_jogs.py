#!/usr/bin/env python3
"""chord_short_jogs: hypotenuse-fill same-net short 135-deg jogs.

A grid jog's outer cap routinely lands EXACTLY tangent to adjacent same-net
copper; KiCad's connection_width checker then reports a sub-minimum web
around the float-dust micro-void (measured live: 0.079 mm on copper that is
provably >= 0.2 mm wide everywhere). The chord makes the jog convex so the
tangency class cannot form, and its sliver triangle cannot legally contain
foreign copper.

    python3 tests/test_chord_short_jogs.py
"""
import math
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kicad_parser import Pad, Segment, Via, Zone
from pcb_modification import chord_short_jogs

NET = 7


def _seg(x1, y1, x2, y2, net=NET, w=0.2, layer='F.Cu'):
    return Segment(start_x=x1, start_y=y1, end_x=x2, end_y=y2, width=w,
                   layer=layer, net_id=net)


def _pcb(segs, pads_by_net=None, zones=None):
    return SimpleNamespace(segments=list(segs), vias=[],
                           pads_by_net=pads_by_net or {}, zones=zones or [])


def run():
    passed = failed = 0

    def check(name, cond):
        nonlocal passed, failed
        passed += bool(cond)
        failed += not cond
        print(f"  {'PASS' if cond else 'FAIL'}  {name}")

    # The live ADCFE /VREF2 jog: long E approach, 0.2 straight + 0.2828
    # diagonal down to a via; the diagonal's cap sits exactly tangent to the
    # E approach's edge (KiCad flagged 0.079 mm there).
    east = _seg(31.5, 59.4, 27.7, 59.4)
    n_arm = _seg(27.7, 59.4, 27.7, 59.2)          # 1.0 w
    ne_arm = _seg(27.7, 59.2, 27.9, 59.0)         # 1.41 w
    pcb = _pcb([east, n_arm, ne_arm])
    results = [{'net_id': NET, 'new_segments': [n_arm, ne_arm], 'new_vias': []}]
    n = chord_short_jogs(results, pcb, {NET})
    check("one chord for the live jog", n == 1)
    check("all-this-run jog arms were contracted off the board",
          n_arm not in pcb.segments and ne_arm not in pcb.segments)
    check("all-this-run jog arms were contracted out of route results",
          results[0]['new_segments'] == [])
    g = [s for s in pcb.segments if s not in (east, n_arm, ne_arm)]
    check("chord joined the board", len(g) == 1)
    if g:
        g = g[0]
        eps = {(round(g.start_x, 3), round(g.start_y, 3)),
               (round(g.end_x, 3), round(g.end_y, 3))}
        check("chord spans the jog's far endpoints",
              eps == {(27.7, 59.4), (27.9, 59.0)})
        check("chord at the narrower arm's width", g.width == 0.2)
        check("chord on the jog's layer + net", g.layer == 'F.Cu' and g.net_id == NET)
    check("chord lands in the write-list as a cleanup result",
          any(r.get('cleanup') == 'jog_chord' for r in results))

    # The route front's pre-route identity set is the ownership authority.
    # A current-run segment can no longer appear in a live result after a
    # routing pass re-homes its result, but it remains safe to contract when
    # it was not present in the input board. The emitted chord is then the
    # only write-list copper, so no triangle can survive file output.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    pcb = _pcb([a, b])
    results = []
    check("pre-route ownership contracts current arms absent from results",
          chord_short_jogs(results, pcb, {NET}, original_segment_ids=set()) == 1 and
          a not in pcb.segments and b not in pcb.segments and
          len(pcb.segments) == 1 and
          results == [{'new_segments': pcb.segments, 'new_vias': [],
                       'cleanup': 'jog_chord'}])

    # The same geometry from the input board remains additive: source copper
    # is never silently deleted merely because it happens to form a short jog.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    pcb = _pcb([a, b])
    results = []
    check("pre-route ownership leaves input jog arms additive",
          chord_short_jogs(results, pcb, {NET},
                           original_segment_ids={id(a), id(b)}) == 0 and
          pcb.segments == [a, b] and results == [])

    # Bare-pad target swaps synthesize their writer-owned segments before
    # route.py snapshots its input identities. They must therefore be called
    # out explicitly: contract the triangle and remove its old arms from that
    # separate output channel, leaving the chord as the sole emitted copper.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    pcb = _pcb([a, b])
    results = []
    swap_output = [a, b]
    check("pre-route generated writer arms contract and leave their channel",
          chord_short_jogs(results, pcb, {NET},
                           original_segment_ids={id(a), id(b)},
                           generated_segment_lists=(swap_output,)) == 1 and
          a not in pcb.segments and b not in pcb.segments and
          len(pcb.segments) == 1 and swap_output == [] and
          results == [{'new_segments': pcb.segments, 'new_vias': [],
                       'cleanup': 'jog_chord'}])

    # A short 135-degree chain shares its centre arm.  Coordinate ordering
    # chooses the first corner, consumes that arm once, and leaves the second
    # corner physically connected through the replacement chord.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    c = _seg(0.34, -0.14, 0.54, -0.14)
    pcb = _pcb([a, b, c])
    results = [{'net_id': NET, 'new_segments': [a, b, c], 'new_vias': []}]
    check("chain contracts exactly one non-overlapping pair",
          chord_short_jogs(results, pcb, {NET}) == 1)
    check("chain keeps only its unconsumed arm plus replacement",
          len(pcb.segments) == 2 and c in pcb.segments and
          all(s not in pcb.segments for s in (a, b)))
    check("chain removal is mirrored into route results",
          results[0]['new_segments'] == [c])

    # Two independent jogs both contract, in stable board/result order.
    def disjoint_contractions():
        a1 = _seg(0, 0, 0.2, 0)
        b1 = _seg(0.2, 0, 0.34, -0.14)
        a2 = _seg(2, 0, 2.2, 0)
        b2 = _seg(2.2, 0, 2.34, -0.14)
        board = _pcb([a1, b1, a2, b2])
        res = [{'net_id': NET, 'new_segments': [a1, b1, a2, b2], 'new_vias': []}]
        count = chord_short_jogs(res, board, {NET})
        return count, [(s.start_x, s.start_y, s.end_x, s.end_y)
                       for s in board.segments], res[0]['new_segments']
    left = disjoint_contractions()
    right = disjoint_contractions()
    check("disjoint jogs both contract", left[0] == 2 and len(left[1]) == 2)
    check("disjoint contractions are deterministic", left[1:] == right[1:])

    # ADCFE regression: the two 0.4 mm grid arms are individually legal next
    # to U8/5, a rounded NC SMD pad. Their hypotenuse would land 0.2152 mm from
    # the pad after KiCad accounts for the track width, below POWER_HI's 0.25 mm
    # clearance. A chord is additive and must not manufacture that violation.
    nc_pad = Pad(component_ref='U8', pad_number='5', global_x=60.475,
                 global_y=48.905, local_x=0.0, local_y=0.0,
                 size_x=1.95, size_y=0.6, shape='roundrect',
                 layers=['F.Cu'], net_id=99,
                 net_name='unconnected-(U8-NC-Pad5)', drill=0.0,
                 roundrect_rratio=0.25)
    diag = _seg(61.8, 49.5, 61.6, 49.7, w=0.4)
    horizontal = _seg(61.6, 49.7, 61.1, 49.7, w=0.4)
    pcb = _pcb([diag, horizontal], {99: [nc_pad]})
    results = [{'net_id': NET, 'new_segments': [diag, horizontal], 'new_vias': []}]
    check("rounded NC pad rejects the otherwise-grazing power chord",
          chord_short_jogs(results, pcb, {NET}, clearance=0.25) == 0)
    check("rounded NC pad leaves no clearance-violating chord on the board",
          len(pcb.segments) == 2)

    # A REAL elbow (long arms at 135 deg) is untouched.
    a = _seg(0, 0, 3, 0)
    b = _seg(0, 0, -2.12, 2.12)
    pcb = _pcb([a, b])
    results = [{'net_id': NET, 'new_segments': [a, b], 'new_vias': []}]
    check("long-arm 135 elbow untouched", chord_short_jogs(results, pcb, {NET}) == 0)

    # 90-deg jogs are untouched (no tangency class there).
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.2, 0.2)
    pcb = _pcb([a, b])
    results = [{'net_id': NET, 'new_segments': [a, b], 'new_vias': []}]
    check("90-deg jog untouched", chord_short_jogs(results, pcb, {NET}) == 0)

    # A purely-input jog is left alone (this run did not make it).
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    pcb = _pcb([a, b])
    results = [{'net_id': NET, 'new_segments': [], 'new_vias': []}]
    check("input-only jog untouched", chord_short_jogs(results, pcb, {NET}) == 0)

    # Same-net anchors make the corner topologically meaningful: retain both
    # live arms and add only the independently-cleared chord.
    def anchored_jog(pads=None, vias=None, extra=None):
        a = _seg(0, 0, 0.2, 0)
        b = _seg(0.2, 0, 0.34, -0.14)
        board = _pcb([a, b] + (extra or []), pads)
        board.vias = vias or []
        res = [{'net_id': NET, 'new_segments': [a, b] + (extra or []),
                'new_vias': []}]
        return a, b, board, res

    # The vertex is off-centre but physically inside each anchor's copper.
    pad = Pad(component_ref='J1', pad_number='1', global_x=0.25, global_y=0.0,
              local_x=0.0, local_y=0.0, size_x=0.6, size_y=0.6,
              shape='circle', layers=['F.Cu'], net_id=NET, net_name='live')
    a, b, pcb, results = anchored_jog({NET: [pad]})
    check("off-centre same-net pad corner retains one arm, not a triangle",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          (a in pcb.segments) != (b in pcb.segments) and len(pcb.segments) == 2)
    check("off-centre same-net pad corner keeps one route-result arm",
          len(results[0]['new_segments']) == 1 and results[0]['new_segments'][0] in (a, b))

    via = Via(x=0.25, y=0.0, size=0.6, drill=0.3,
              layers=['F.Cu', 'B.Cu'], net_id=NET)
    a, b, pcb, results = anchored_jog(vias=[via])
    check("off-centre same-net via corner retains one arm, not a triangle",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          (a in pcb.segments) != (b in pcb.segments) and len(pcb.segments) == 2)

    # Keep the widest arm at an anchored width transition. The chord uses the
    # narrower width, so dropping the wider arm would invent a new bottleneck.
    a = _seg(0, 0, 0.2, 0, w=0.2)
    b = _seg(0.2, 0, 0.34, -0.14, w=0.3)
    pcb = _pcb([a, b], {NET: [pad]})
    results = [{'net_id': NET, 'new_segments': [a, b], 'new_vias': []}]
    check("anchored width transition keeps the wider arm",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          b in pcb.segments and a not in pcb.segments and len(pcb.segments) == 2)

    # At equal width, leave a far via on the chord and retain the other arm.
    # This serializes both anchors instead of moving the far via into a branch.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    pcb = _pcb([a, b], {NET: [pad]})
    pcb.vias = [Via(x=0.34, y=-0.14, size=0.6, drill=0.3,
                    layers=['F.Cu', 'B.Cu'], net_id=NET)]
    results = [{'net_id': NET, 'new_segments': [a, b], 'new_vias': []}]
    check("anchored tie keeps the non-anchor far-end arm",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          a in pcb.segments and b not in pcb.segments and len(pcb.segments) == 2)

    # Two individually short jogs can meet at an internal node.  Rewriting the
    # anchored one would add a chord at Q, where B-Q and Q-P already meet; the
    # later ordinary rewrite then preserves that new degree-three branch.  The
    # anchored candidate must therefore be skipped in full, while the unrelated
    # ordinary jog still contracts.  This is the exact shape seen on Board B.
    b_q = _seg(0.0, 0.0, 0.2, -0.2, w=0.25)
    b_c = _seg(0.0, 0.0, 0.0, 0.3, w=0.25)
    q_p = _seg(0.2, -0.2, 0.2, -0.3, w=0.25)
    p_r = _seg(0.2, -0.3, 0.4, -0.5, w=0.25)
    b_pad = Pad(component_ref='J2', pad_number='1', global_x=0.0, global_y=0.0,
                local_x=0.0, local_y=0.0, size_x=0.4, size_y=0.4,
                shape='circle', layers=['F.Cu'], net_id=NET, net_name='live')
    pcb = _pcb([b_q, b_c, q_p, p_r], {NET: [b_pad]})
    pcb.vias = [Via(x=0.0, y=0.3, size=0.6, drill=0.3,
                    layers=['F.Cu', 'B.Cu'], net_id=NET)]
    results = [{'net_id': NET, 'new_segments': [b_q, b_c, q_p, p_r],
                'new_vias': []}]
    check("anchored rewrite skips an internal retained far end",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          b_q in pcb.segments and b_c in pcb.segments and
          q_p not in pcb.segments and p_r not in pcb.segments and
          len(pcb.segments) == 3)
    q_degree = sum((round(s.start_x, 3), round(s.start_y, 3)) == (0.2, -0.2)
                   or (round(s.end_x, 3), round(s.end_y, 3)) == (0.2, -0.2)
                   for s in pcb.segments)
    check("adjacent cleanup keeps the shared node serial", q_degree == 2)

    # A through-track touches the vertex without ending there, so ``len(lst)``
    # remains two. It is nevertheless a third physical branch and must not be
    # contracted through.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    through = _seg(0.2, -0.3, 0.2, 0.3)
    pcb = _pcb([a, b, through])
    results = [{'net_id': NET, 'new_segments': [a, b, through], 'new_vias': []}]
    check("through-copper corner remains additive",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          a in pcb.segments and b in pcb.segments and through in pcb.segments and
          len(pcb.segments) == 4)

    # Filled same-net copper under the vertex is likewise a physical branch.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    zone = Zone(net_id=NET, net_name='live', layer='F.Cu',
                polygon=[(0.1, -0.1), (0.3, -0.1), (0.3, 0.1), (0.1, 0.1)])
    pcb = _pcb([a, b], zones=[zone])
    results = [{'net_id': NET, 'new_segments': [a, b], 'new_vias': []}]
    check("same-net zone corner remains additive",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          a in pcb.segments and b in pcb.segments and len(pcb.segments) == 3)

    tee = _seg(0.2, 0, 0.2, -0.2)
    a, b, pcb, results = anchored_jog(extra=[tee])
    check("T corner remains additive",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          a in pcb.segments and b in pcb.segments and tee in pcb.segments and
          len(pcb.segments) == 4)

    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    pcb = _pcb([a, b])
    results = [{'net_id': NET, 'new_segments': [b], 'new_vias': []}]
    check("mixed input/live jog remains additive",
          chord_short_jogs(results, pcb, {NET}) == 1 and
          a in pcb.segments and b in pcb.segments and len(pcb.segments) == 3)
    check("mixed input/live jog preserves the live result arm",
          results[0]['new_segments'] == [b])

    # If the hypotenuse already exists as copper, no duplicate is added.
    a = _seg(0, 0, 0.2, 0)
    b = _seg(0.2, 0, 0.34, -0.14)
    hyp = _seg(0, 0, 0.34, -0.14)
    pcb = _pcb([a, b, hyp])
    results = [{'net_id': NET, 'new_segments': [a, b, hyp], 'new_vias': []}]
    check("existing hypotenuse not duplicated",
          chord_short_jogs(results, pcb, {NET}) == 0)

    # Out-of-scope net untouched.
    a = _seg(0, 0, 0.2, 0, net=9)
    b = _seg(0.2, 0, 0.34, -0.14, net=9)
    pcb = _pcb([a, b])
    results = [{'net_id': 9, 'new_segments': [a, b], 'new_vias': []}]
    check("out-of-scope net untouched", chord_short_jogs(results, pcb, {NET}) == 0)

    # Determinism: same input -> same chords, twice.
    def build():
        a = _seg(31.5, 59.4, 27.7, 59.4)
        b = _seg(27.7, 59.4, 27.7, 59.2)
        c = _seg(27.7, 59.2, 27.9, 59.0)
        pcb = _pcb([a, b, c])
        res = [{'net_id': NET, 'new_segments': [b, c], 'new_vias': []}]
        chord_short_jogs(res, pcb, {NET})
        return sorted((s.start_x, s.start_y, s.end_x, s.end_y, s.width)
                      for s in pcb.segments)
    check("deterministic emission", build() == build())

    print(f"{passed}/{passed + failed} chord_short_jogs tests passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(run())
