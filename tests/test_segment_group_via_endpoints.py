"""A selected copper island's existing via must expose its real layer span."""
import os
import sys
import unittest
import json
import subprocess
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _directory in ('py_router', 'py_tools', 'rust_router'):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), _directory))
from connectivity import get_net_endpoints
from kicad_parser import BoardInfo, Pad, Segment, Via
from routing_config import GridRouteConfig


class SegmentGroupViaEndpoints(unittest.TestCase):
    def pad(self, x, y, layer='F.Cu'):
        return Pad(component_ref='U1', pad_number='1', global_x=x, global_y=y,
                   local_x=0, local_y=0, size_x=.4, size_y=.4, shape='rect',
                   layers=[layer], net_id=1, net_name='N', rotation=0)

    def endpoints(self, vias, free=False):
        board = SimpleNamespace(
            segments=[Segment(0, 0, 1, 0, .2, 'F.Cu', 1),
                      Segment(1, 0, 2, 0, .2, 'F.Cu', 1),
                      Segment(10, 0, 11, 0, .2, 'F.Cu', 1)],
            vias=vias, pads_by_net={}, zones=[], board_info=BoardInfo({}, []))
        board.board_info.copper_layers = ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']
        return get_net_endpoints(board, 1, GridRouteConfig(layers=board.board_info.copper_layers), free)

    def test_selected_island_via_exposes_back(self):
        src, dst, err = self.endpoints([Via(11, 0, .6, .3, ['F.Cu', 'B.Cu'], 1)])
        self.assertIsNone(err)
        self.assertIn((110, 0, 3, 11, 0), dst)
        self.assertNotIn((110, 0, 3, 11, 0), src)

    def test_unrelated_and_foreign_vias_not_exposed(self):
        src, dst, _ = self.endpoints([
            Via(20, 0, .6, .3, ['F.Cu', 'B.Cu'], 1),
            Via(11, .5, .6, .3, ['F.Cu', 'B.Cu'], 1),
            Via(11, 0, .6, .3, ['F.Cu', 'B.Cu'], 2)])
        self.assertFalse(any(e[2] != 0 for e in src + dst))

    def test_blind_span_and_no_contact_on_wrong_layer(self):
        _, dst, _ = self.endpoints([Via(11, 0, .6, .3, ['F.Cu', 'In2.Cu'], 1)])
        self.assertEqual({e[2] for e in dst}, {0, 1, 2})
        _, dst, _ = self.endpoints([Via(11, 0, .6, .3, ['In1.Cu', 'B.Cu'], 1)])
        self.assertEqual({e[2] for e in dst}, {0})

    def test_diff_free_end_policy_unchanged(self):
        src, dst, _ = self.endpoints([Via(11, 0, .6, .3, ['F.Cu', 'B.Cu'], 1)], free=True)
        self.assertFalse(any(e[2] != 0 for e in src + dst))

    def test_source_group_and_mid_segment_access(self):
        src, dst, _ = self.endpoints([Via(.5, 0, .6, .3, ['F.Cu', 'B.Cu'], 1)])
        self.assertIn((5, 0, 3, .5, 0), src)
        self.assertNotIn((5, 0, 3, .5, 0), dst)

    def test_shared_via_is_one_physical_component(self):
        board = SimpleNamespace(
            segments=[Segment(0, 0, 2, 0, .2, 'F.Cu', 1),
                      Segment(1, 0, 3, 0, .2, 'B.Cu', 1)],
            vias=[Via(1, 0, .6, .3, ['F.Cu', 'B.Cu'], 1)],
            pads_by_net={}, zones=[], board_info=BoardInfo({}, ['F.Cu', 'B.Cu']))
        src, dst, _ = get_net_endpoints(board, 1, GridRouteConfig())
        self.assertFalse(set(src) & set(dst), 'One connected via cannot be both ends of a new route')
        board.segments.append(Segment(10, 0, 11, 0, .2, 'F.Cu', 1))
        src, dst, err = get_net_endpoints(board, 1, GridRouteConfig())
        self.assertIsNone(err)
        self.assertTrue(all(e[3] >= 10 for e in dst))
        self.assertFalse(set(src) & set(dst))

    def test_t_junction_does_not_starve_third_orphan(self):
        board = SimpleNamespace(
            segments=[Segment(0, 0, 2, 0, .2, 'F.Cu', 1),
                      Segment(1, 0, 1, 2, .2, 'F.Cu', 1),
                      Segment(10, 0, 11, 0, .2, 'F.Cu', 1)],
            vias=[], pads_by_net={}, zones=[], board_info=BoardInfo({}, ['F.Cu', 'B.Cu']))
        src, dst, err = get_net_endpoints(board, 1, GridRouteConfig())
        self.assertIsNone(err)
        self.assertTrue(all(e[3] >= 10 for e in dst))

    def test_blind_mid_barrel_and_third_orphan(self):
        board = SimpleNamespace(
            segments=[Segment(0,0,2,0,.2,'F.Cu',1),
                      Segment(1,0,3,0,.2,'In1.Cu',1),
                      Segment(10,0,11,0,.2,'F.Cu',1)],
            vias=[Via(1,0,.6,.3,['F.Cu','In2.Cu'],1)],
            pads_by_net={},zones=[],board_info=BoardInfo({},['F.Cu','In1.Cu','In2.Cu','B.Cu']))
        src,dst,err=get_net_endpoints(board,1,GridRouteConfig(layers=board.board_info.copper_layers))
        self.assertIsNone(err)
        self.assertTrue(all(e[3]>=10 for e in dst))
        self.assertFalse(set(src)&set(dst))
        self.assertNotIn(3,{e[2] for e in src})

    def test_buried_mid_barrel_outside_span_is_separate(self):
        from connectivity import get_terminal_component_info
        board=SimpleNamespace(
            segments=[Segment(0,0,2,0,.2,'In1.Cu',1),
                      Segment(1,0,3,0,.2,'In2.Cu',1),
                      Segment(1,0,3,0,.2,'F.Cu',1)],
            vias=[Via(1,0,.6,.3,['In1.Cu','In3.Cu'],1)],
            pads_by_net={},zones=[],board_info=BoardInfo({},['F.Cu','In1.Cu','In2.Cu','In3.Cu','B.Cu']))
        _,_,groups,_=get_terminal_component_info(board,1,[])
        self.assertEqual(sorted(map(len,groups.values())),[1,2])

    def test_blind_via_does_not_hide_disconnected_pad_on_other_layer(self):
        pad = self.pad(10, 0)
        board = SimpleNamespace(
            segments=[Segment(10, 0, 11, 0, .2, 'B.Cu', 1)],
            vias=[Via(10, 0, .6, .3, ['F.Cu', 'In2.Cu'], 1)],
            pads_by_net={1: [pad]}, zones=[],
            board_info=BoardInfo({}, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']))
        src, dst, err = get_net_endpoints(board, 1, GridRouteConfig(
            layers=board.board_info.copper_layers))
        self.assertIsNone(err)
        self.assertEqual({e[2] for e in src}, {3})
        self.assertEqual({e[2] for e in dst}, {0, 1, 2})
        from connectivity import _pad_touches_copper_group
        self.assertFalse(_pad_touches_copper_group(
            pad, board.segments, board.vias, board.board_info.copper_layers))

    def test_single_group_does_not_expose_remote_or_wrong_layer_vias(self):
        board = SimpleNamespace(
            segments=[Segment(0, 0, 1, 0, .2, 'F.Cu', 1)],
            vias=[Via(8, 8, .6, .3, ['F.Cu', 'B.Cu'], 1),
                  Via(1, 0, .6, .3, ['In1.Cu', 'B.Cu'], 1)],
            pads_by_net={1: [self.pad(10, 0)]}, zones=[],
            board_info=BoardInfo({}, ['F.Cu', 'In1.Cu', 'B.Cu']))
        src, dst, err = get_net_endpoints(board, 1, GridRouteConfig(
            layers=board.board_info.copper_layers))
        self.assertIsNone(err)
        self.assertTrue(all(e[2] == 0 for e in src + dst))
        self.assertFalse(any(e[3:5] == (8, 8) for e in src + dst))

    def test_no_segment_via_contact_requires_shared_pad_layer(self):
        board = SimpleNamespace(
            segments=[], vias=[Via(0, 0, .6, .3, ['In1.Cu', 'B.Cu'], 1)],
            pads_by_net={1: [self.pad(0, 0), self.pad(10, 0)]}, zones=[],
            board_info=BoardInfo({}, ['F.Cu', 'In1.Cu', 'B.Cu']))
        src, dst, err = get_net_endpoints(board, 1, GridRouteConfig(
            layers=board.board_info.copper_layers))
        self.assertIsNone(err)
        self.assertTrue(all(e[2] == 0 for e in src + dst))

    def test_via_contact_uses_physical_layers_before_routing_subset(self):
        # F.Cu pads can launch on B.Cu through their existing barrels, even
        # when this routing pass is forbidden to place new copper on F.Cu.
        board = SimpleNamespace(
            segments=[], vias=[Via(x, 0, .6, .3, ['F.Cu', 'B.Cu'], 1)
                               for x in (0, 10)],
            pads_by_net={1: [self.pad(0, 0), self.pad(10, 0)]}, zones=[],
            board_info=BoardInfo({}, ['F.Cu', 'In1.Cu', 'B.Cu']))
        src, dst, err = get_net_endpoints(board, 1, GridRouteConfig(layers=['B.Cu']))
        self.assertIsNone(err)
        self.assertEqual(src, [(0, 0, 0, 0, 0)])
        self.assertEqual(dst, [(100, 0, 0, 10, 0)])
        # A buried barrel without F.Cu contact grants no such access.
        board.vias[0].layers = ['In1.Cu', 'B.Cu']
        src, _dst, err = get_net_endpoints(board, 1, GridRouteConfig(layers=['B.Cu']))
        self.assertEqual(src, [])
        self.assertIsNotNone(err)

    def test_anchor_split_is_stable_across_process_hash_seeds(self):
        code = '''import json, os
from types import SimpleNamespace
from connectivity import get_net_endpoints_anchor_split
from kicad_parser import BoardInfo, Via
from routing_config import GridRouteConfig
layers = ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']
board = SimpleNamespace(segments=[], pads_by_net={}, zones=[],
    vias=[Via(x, 0, .6, .3, ['F.Cu', 'B.Cu'], 1) for x in (0, 1, 10, 11)],
    board_info=BoardInfo({}, layers))
if os.environ['REVERSE_COPPER'] == '1':
    board.vias.reverse()
print(json.dumps(get_net_endpoints_anchor_split(
    board, 1, GridRouteConfig(layers=layers), (0, 0), (10, 0))))
'''
        outputs = []
        for seed, reverse in [('0', '0'), ('1', '0'), ('42', '0'), ('0', '1')]:
            result = subprocess.run([sys.executable, '-X', 'utf8', '-c', code],
                capture_output=True, text=True, encoding='utf-8', check=True,
                env={**os.environ, 'PYTHONHASHSEED': seed, 'REVERSE_COPPER': reverse,
                     'PYTHONPATH': os.pathsep.join(sys.path)})
            outputs.append(json.loads(result.stdout))
        self.assertTrue(all(out == outputs[0] for out in outputs), outputs)
        sources, targets, err = outputs[0]
        self.assertIsNone(err)
        self.assertEqual(sources, sorted(sources))
        self.assertEqual(targets, sorted(targets))
        self.assertEqual({p[2] for p in sources}, {0, 1, 2, 3})
        self.assertTrue(all(p[3] <= 1 for p in sources))
        self.assertTrue(all(p[3] >= 10 for p in targets))

        from connectivity import get_net_endpoints_anchor_split
        board = SimpleNamespace(segments=[], vias=[], pads_by_net={}, zones=[],
                                board_info=BoardInfo({}, ['F.Cu', 'B.Cu']))
        self.assertEqual(get_net_endpoints_anchor_split(
            board, 1, GridRouteConfig(), (0, 0), (10, 0)),
            ([], [], 'anchor split produced an empty side'))


if __name__ == '__main__':
    unittest.main()
