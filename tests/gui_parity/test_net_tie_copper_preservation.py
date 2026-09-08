"""Both writer fronts preserve real net-tie bridges and move adjacent artwork.

Run with KiCad's bundled Python. Missing pcbnew is an error, never a pass.
"""
from pathlib import Path
import sys
import tempfile

import pcbnew

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'py_router'))
sys.path.insert(0, str(ROOT / 'kicad_routing_plugin'))
from kicad_writer import move_copper_graphics_to_silkscreen
from gui_utils import move_copper_graphics_to_silkscreen_board


def layers(board):
    return {fp.GetReference(): sorted(item.GetLayer() for item in fp.GraphicalItems()
                                     if isinstance(item, pcbnew.PCB_SHAPE))
            for fp in board.GetFootprints()}


def fixture(copper):
    board = pcbnew.BOARD()
    for ref, is_tie in [('ART1', False), ('NT1', True), ('ART2', False)]:
        fp = pcbnew.FOOTPRINT(board)
        fp.SetReference(ref)
        fp.SetLayer(copper)
        board.Add(fp)
        for number, x in [('1', 10), ('2', 11)]:
            pad = pcbnew.PAD(fp)
            pad.SetNumber(number)
            pad.SetAttribute(pcbnew.PAD_ATTRIB_SMD)
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetSize(pcbnew.VECTOR2I(pcbnew.FromMM(.5), pcbnew.FromMM(.5)))
            pad.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(10)))
            pad_layers = pcbnew.LSET()
            pad_layers.AddLayer(copper)
            pad.SetLayerSet(pad_layers)
            fp.Add(pad)
        bridge = pcbnew.PCB_SHAPE(fp)
        bridge.SetShape(pcbnew.SHAPE_T_SEGMENT)
        bridge.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(10), pcbnew.FromMM(10)))
        bridge.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(11), pcbnew.FromMM(10)))
        bridge.SetWidth(pcbnew.FromMM(.25))
        bridge.SetLayer(copper)
        fp.Add(bridge)
        if is_tie:
            fp.AddNetTiePadGroup('1,2')
        assert bool(fp.IsNetTie()) == is_tie, 'fixture did not declare the intended group'
    return board


def main():
    for copper, silk in [(pcbnew.F_Cu, pcbnew.F_SilkS),
                         (pcbnew.B_Cu, pcbnew.B_SilkS)]:
        board = fixture(copper)
        assert layers(board) == {'ART1': [copper], 'NT1': [copper], 'ART2': [copper]}
        with tempfile.TemporaryDirectory() as name:
            original = Path(name) / 'original.kicad_pcb'
            cli_file = Path(name) / 'cli.kicad_pcb'
            assert pcbnew.SaveBoard(str(original), board), 'could not serialize fixture'
            cli_file.write_text(move_copper_graphics_to_silkscreen(
                original.read_text(encoding='utf-8')), encoding='utf-8')
            cli = pcbnew.LoadBoard(str(cli_file))
            expected = {'ART1': [silk], 'NT1': [copper], 'ART2': [silk]}
            assert layers(cli) == expected, ('CLI changed functional copper', layers(cli))
            moved = move_copper_graphics_to_silkscreen_board(board)
            assert layers(board) == expected, ('GUI changed functional copper', layers(board))
            assert moved == 2, moved
            assert move_copper_graphics_to_silkscreen_board(board) == 0, 'not idempotent'
            assert layers(board) == layers(cli), 'writer fronts disagree'
    print('PASS: native front/back net-tie copper, adjacent artwork, CLI/GUI parity and idempotence')


if __name__ == '__main__':
    main()
