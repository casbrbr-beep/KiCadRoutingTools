"""A selected copper island's existing via must expose its real layer span."""
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from connectivity import get_net_endpoints
from kicad_parser import BoardInfo, Segment, Via
from routing_config import GridRouteConfig


class SegmentGroupViaEndpoints(unittest.TestCase):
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


if __name__ == '__main__':
    unittest.main()
