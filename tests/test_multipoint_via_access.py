"""ADC-style off-grid F.Cu stub representatives must reach their B.Cu vias.

Mock only the search and copper converter: assert the production Phase1/3
hands the converter the chosen physical via, never the synthetic stub.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _directory in ('py_router', 'py_tools', 'rust_router'):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), _directory))
from kicad_parser import BoardInfo, PCBData, Segment, Via
from routing_config import GridRouteConfig, GridCoord
from connectivity import _make_endpoint_stub, get_terminal_component_info
import single_ended_routing as routing


class Converted(Exception):
    pass


class MultipointViaAccess(unittest.TestCase):
    def setUp(self):
        self.cfg = GridRouteConfig(track_width=.2, clearance=.2, layers=['F.Cu','B.Cu'])
        self.board = PCBData(BoardInfo({}, ['F.Cu','B.Cu']), {}, {}, [], [], {})
        self.info=[]
        for vx, vy, tx, ty in [(60.0,40.0,60.2,40.0),
                              (72.875,50.3,73.075,50.3),
                              (78.8125,64.285,78.8125,64.085)]:
            self.board.segments.append(Segment(vx,vy,tx,ty,.2,'F.Cu',1))
            self.board.vias.append(Via(vx,vy,.6,.3,['F.Cu','B.Cu'],1))
            gx,gy=GridCoord(.1).to_grid(tx,ty)
            self.info.append((gx,gy,0,tx,ty,_make_endpoint_stub(tx,ty,'F.Cu')))
        self.obstacles=MagicMock()
        self.obstacles.get_stub_proximity_cost.return_value=0
        self.obstacles.is_in_bga_proximity.return_value=False

    def test_access_keeps_component_and_original_coordinate(self):
        # Upstream's island maps retain the fork's component and owner contract.
        components, _, segments, vias = get_terminal_component_info(self.board, 1, self.info)
        maps = []
        for i in range(len(self.info)):
            component = components[i]
            points = routing.get_all_segment_tap_points(
                segments.get(component, []), GridCoord(self.cfg.grid_step),
                self.cfg.layers, vias.get(component, []))
            maps.append({p[:3]: (p[3], p[4], self.cfg.layers[p[2]]) for p in points})
        self.assertIn((729,503,1),maps[1])
        self.assertEqual(maps[1][(729,503,1)],(72.875,50.3,'B.Cu'))
        self.assertNotIn((788,643,1),maps[1])
        self.assertIn((788,643,1),maps[2])

    def verify_conversion(self, phase, reverse=False):
        chosen=[]
        def search(router, obstacles, config, sources, targets, *args, **kwargs):
            start=next(p for p in sources if p[2]==1)
            end=next(p for p in targets if p[2]==1)
            if reverse:
                start,end=end,start
            chosen.extend([tuple(start),tuple(end)])
            return [start,end],1,[],[],reverse,1,0,False,None,[],[]
        with patch.object(routing,'GridRouter',MagicMock()), \
             patch.object(routing,'_route_with_via_unblock',side_effect=search), \
             patch.object(routing,'_path_to_segments_vias',side_effect=Converted) as convert:
            with self.assertRaises(Converted):
                if phase==1:
                    routing.route_multipoint_main(self.board,1,self.cfg,self.obstacles,self.info)
                else:
                    main={'multipoint_pad_info':self.info,'routed_pad_indices':{0},
                          'pad_components':{0:0,1:1,2:2},'mst_edges':[(0,0,0),(0,1,20)],
                          'new_segments':[self.board.segments[0]],'new_vias':[self.board.vias[0]],
                          'iterations':0}
                    routing.route_multipoint_taps(self.board,1,self.cfg,self.obstacles,main)
        args=convert.call_args.args
        originals={tuple(GridCoord(.1).to_grid(v.x,v.y))+(1,):(v.x,v.y,'B.Cu') for v in self.board.vias}
        self.assertEqual(args[5],originals[chosen[0]])
        self.assertEqual(args[6],originals[chosen[1]])

    def test_phase1_chosen_access_conversion(self):
        self.verify_conversion(1)

    def test_phase3_chosen_access_conversion(self):
        self.verify_conversion(3)

    def test_phase1_reverse_chosen_access_conversion(self):
        self.verify_conversion(1, reverse=True)

    def test_tap_sources_respect_barrel_span_with_subset_layers(self):
        via=Via(2,3,.6,.3,['F.Cu','In2.Cu'],1)
        points=routing.get_all_segment_tap_points([],GridCoord(.1),['F.Cu','B.Cu'],[via])
        self.assertEqual({p[2] for p in points},{0})
        points=routing.get_all_segment_tap_points([],GridCoord(.1),['F.Cu','In1.Cu','In2.Cu','B.Cu'],[via])
        self.assertEqual({p[2] for p in points},{0,1,2})
        via.layers=['In1.Cu','In3.Cu']
        points=routing.get_all_segment_tap_points([],GridCoord(.1),['F.Cu','In1.Cu','In2.Cu','In3.Cu','B.Cu'],[via])
        self.assertEqual({p[2] for p in points},{1,2,3})
        via.layers=['F.Cu','B.Cu']
        points=routing.get_all_segment_tap_points([],GridCoord(.1),['F.Cu','In1.Cu','In2.Cu','B.Cu'],[via])
        self.assertEqual({p[2] for p in points},{0,1,2,3})

    def test_missing_and_unknown_span_never_exposes_all_layers(self):
        from connectivity import via_copper_layers
        via = self.board.vias[0]
        for endpoints, expected in [([], set()),
                                    (['F.Cu', 'unknown'], {'F.Cu'}),
                                    (['In1.Cu'], {'In1.Cu'})]:
            with self.subTest(endpoints=endpoints):
                via.layers = endpoints
                self.assertEqual(via_copper_layers(
                    via, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']), expected)

    def test_span_uses_physical_numbers_and_preserves_empty_selection(self):
        from connectivity import via_copper_layers
        via = self.board.vias[0]
        via.layers = ['In10.Cu', 'In2.Cu']
        self.assertEqual(via_copper_layers(
            via, ['B.Cu', 'In9.Cu', 'In1.Cu', 'In5.Cu', 'F.Cu']),
            {'In5.Cu', 'In9.Cu'})
        self.assertEqual(via_copper_layers(via, []), set())

    def test_terminal_on_blind_or_unconnected_buried_via_is_not_all_layer(self):
        stub = _make_endpoint_stub(60, 40, 'F.Cu', net_id=1)
        self.board.vias[0].layers = ['F.Cu', 'In2.Cu']
        self.assertFalse(routing._pad_all_layer_reach(self.board, stub))
        self.assertEqual(routing._pad_reachable_layers(
            self.board, stub, ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']),
            {'F.Cu', 'In1.Cu', 'In2.Cu'})
        self.assertEqual(routing._pad_reachable_layers(
            self.board, stub, ['In1.Cu', 'B.Cu']), {'In1.Cu'})
        self.assertTrue(routing._terminal_copper_on_layer(
            self.board, 1, 60, 40, 'In1.Cu'))
        self.assertFalse(routing._terminal_copper_on_layer(
            self.board, 1, 60, 40, 'B.Cu'))
        self.board.vias[0].layers = ['In1.Cu', 'B.Cu']
        self.assertFalse(routing._pad_all_layer_reach(self.board, stub))
        self.assertEqual(routing._pad_reachable_layers(
            self.board, stub, ['F.Cu', 'In1.Cu', 'B.Cu']), {'F.Cu'})


if __name__=='__main__':
    unittest.main()
