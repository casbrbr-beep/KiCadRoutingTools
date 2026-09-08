#!/usr/bin/env python3
"""`route.py --json-out` writes the MERGED tally, once, even when the
reconciliation sub-run fires.

Two things can go wrong and both are silent:

1. The sub-run overwrites the parent's file. `batch_route` forwards its whole
   parameter snapshot to the reconciliation self-invoke (`dict(locals())`), so a
   new parameter is auto-forwarded unless it is explicitly popped -- and the
   sub-run would then write ITS summary, which is scoped to the retried nets, over
   the parent's whole-board one. A reader gets `pad_pairs_total: 3` for a 58-pair
   board and never knows.
2. The file carries an unmerged summary. Scraping either emission alone is wrong
   in a different direction each time: the first counts every reconciliation
   recovery as a failure, the second narrows the whole-board denominator.

The merge itself is `route_summary.merge_summaries`, shared with
place_route_loop so the two cannot drift.
"""
import ast
import inspect
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

sys.path.insert(0, os.path.join(ROOT, 'py_tools'))  # placement split
sys.path.insert(0, os.path.join(ROOT, 'py_router'))  # placement split
sys.path.insert(0, os.path.join(ROOT, 'py_placer'))  # placement split
from route_summary import merge_summaries, merge_route_summaries  # noqa: E402


def _final_file_block():
    # Execute the production publication block without running the router.
    # Its placement after the real gate is checked separately below.
    with open(os.path.join(ROOT, 'py_router', 'route.py'), encoding='utf-8') as fh:
        tree = ast.parse(fh.read())
    batch = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == 'batch_route')
    blocks = [n for n in batch.body if isinstance(n, ast.If)
              and isinstance(n.test, ast.Name) and n.test.id == 'json_out']
    assert len(blocks) == 1, 'one normal final JSON publication is required'
    gate = next(n for n in batch.body if isinstance(n, ast.If)
                and isinstance(n.test, ast.Name) and n.test.id == '_gate_ok')
    return blocks[0], gate


def test_final_file_records_disposition_and_incompleteness():
    block, _gate = _final_file_block()
    code = compile(ast.Module(body=[block], type_ignores=[]), '<publication>', 'exec')
    base = {'scope': 'reconciliation-subset', 'failed_single': [],
            'total_iterations': 7, 'complete': True}
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, 'result.json')
        for report, aborted, complete, expected in (
                ({'verdict': 'reject'}, False, True, 'reverted'),
                ({'verdict': 'accept'}, False, True, 'routed'),
                (None, False, False, 'incomplete'),
                (None, True, True, 'incomplete'),
                ({'verdict': 'error', 'detail': 'gate unavailable'}, False, True, 'error')):
            inputs = [dict(base, complete=complete)]
            exec(code, {'json_out': path, '_SUMMARY_SINK': inputs,
                        '_RECONCILE_RAISED': [aborted], '_gate_report': report})
            with open(path, encoding='utf-8') as fh:
                doc = json.load(fh)
            assert doc.get('status') == expected, (expected, doc)
            assert doc.get('scope') == 'merged', doc
            assert doc['total_iterations'] == 7, 'retain attempted-work diagnostics'
            if expected in ('error', 'incomplete'):
                assert doc['complete'] is False, doc
            assert inputs == [dict(base, complete=complete)], 'do not mutate source tallies'


def test_final_file_publication_follows_improvement_gate():
    block, gate = _final_file_block()
    assert block.lineno > gate.end_lineno, (
        '--json-out must be written AFTER the improvement gate can revert the board')


def test_missing_summary_cannot_leave_previous_success():
    from contextlib import redirect_stdout
    from io import StringIO
    from unittest.mock import patch

    block, _gate = _final_file_block()
    code = compile(ast.Module(body=[block], type_ignores=[]), '<publication>', 'exec')
    old_success = {'status': 'routed', 'complete': True, 'failed_single': [],
                   'old_run': True}
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, 'result.json')
        for replace_fails in (False, True):
            with open(path, 'w', encoding='utf-8') as fh:
                json.dump(old_success, fh)
            log = StringIO()
            # Exercise both the publisher's normal empty-summary behavior and
            # its existing stale-file cleanup when atomic publication fails.
            with patch('route_summary.os.replace', wraps=os.replace,
                       side_effect=OSError('replace denied') if replace_fails else None):
                with redirect_stdout(log):
                    exec(code, {'json_out': path, '_SUMMARY_SINK': [],
                                '_RECONCILE_RAISED': [False], '_gate_report': None})
            assert 'WARNING: could not write --json-out' in log.getvalue(), log.getvalue()
            if replace_fails:
                assert 'replace denied' in log.getvalue(), log.getvalue()
                assert not os.path.exists(path), 'stale success survived failed publication'
            else:
                assert 'normal route finished without a summary' in log.getvalue(), log.getvalue()
                with open(path, encoding='utf-8') as fh:
                    assert json.load(fh) == {}, 'stale success survived missing summary'
            assert not os.path.exists(f'{path}.{os.getpid()}.tmp'), 'publisher left a temp file'


def test_json_out_is_popped_from_the_reconcile_snapshot():
    """The one-line guard that stops the sub-run clobbering the parent's file."""
    import route
    src = inspect.getsource(route.batch_route)
    m = re.search(r"for _k in \(([^)]*)\):", src, re.S)
    assert m, "batch_route no longer pops anything from its reconcile snapshot"
    popped = m.group(1)
    assert "'json_out'" in popped, (
        "json_out must be popped from _reconcile_kwargs, or the reconciliation "
        "sub-run writes its own reconcile-subset summary over the parent's file")
    assert 'json_out' in inspect.signature(route.batch_route).parameters
    print("  PASS: json_out is a batch_route param and is popped before forwarding")


def test_merge_keeps_whole_board_denominator_and_sums_effort():
    """The two-summary reduction, which is what --json-out writes."""
    first = {'failed_single': ['A', 'B'], 'failed_multipoint': [],
             'multipoint_pads_total': 10, 'multipoint_pads_connected': 6,
             'total_iterations': 1000, 'total_vias': 4, 'total_time': 2.0,
             'pad_pairs_total': 58, 'pad_pairs_connected': 50,
             'pad_pairs_open': [{'net': 'A', 'pairs_total': 4, 'pairs_connected': 0},
                                {'net': 'B', 'pairs_total': 4, 'pairs_connected': 0}],
             'blockers': [{'net': 'A', 'blocked_by': [{'net': 'Z'}]},
                          {'net': 'B', 'blocked_by': [{'net': 'Y'}]}]}
    # The sub-run recovered A, and is scoped to the retry set only.
    sub = {'failed_single': ['B'], 'failed_multipoint': [],
           'multipoint_pads_total': 4, 'multipoint_pads_connected': 2,
           'total_iterations': 250, 'total_vias': 1, 'total_time': 0.5,
           'pad_pairs_total': 8, 'pad_pairs_connected': 4,
           'pad_pairs_open': [{'net': 'B', 'pairs_total': 4, 'pairs_connected': 0}]}

    m = merge_summaries([first, sub])
    assert m['failed_single'] == ['B'], "failure state is last-wins (A recovered)"
    assert m['total_iterations'] == 1250, "effort SUMS across passes"
    assert m['total_vias'] == 5 and m['total_time'] == 2.5
    assert m['pad_pairs_total'] == 58, (
        "the denominator must stay whole-board, not narrow to the retry subset")
    assert m['pad_pairs_connected'] == 54, (
        "connected = whole-board total minus what is STILL open (B's 4)")
    print("  PASS: last-wins state, summed effort, whole-board denominator")


def test_aborted_reconciliation_falls_back_to_what_is_on_disk():
    """A sub-run that raised AFTER printing claims recoveries the board write
    may never have committed."""
    first = {'failed_single': ['A'], 'total_iterations': 10}
    sub = {'failed_single': [], 'total_iterations': 5}
    assert merge_summaries([first, sub], aborted=False)['failed_single'] == []
    assert merge_summaries([first, sub], aborted=True)['failed_single'] == ['A'], (
        "an aborted reconciliation must not advertise its recoveries")
    print("  PASS: aborted reconciliation falls back to pass 1")


def test_single_summary_degrades_unchanged():
    one = {'failed_single': [], 'total_iterations': 7, 'pad_pairs_total': 3}
    assert merge_summaries([one]) == dict(one, total_iterations=7,
                                          total_vias=0, total_time=0)
    assert merge_summaries([]) is None
    print("  PASS: single-summary and empty cases")


def test_disturbed_unowned_nets_survive_the_merge():
    """#622 yw1: reconcile rip-victims OUTSIDE the sub-run's --nets scope
    shipped open (one at ZERO copper) while the merged MIN said deficit 0 --
    a later, narrower sub-run's summary carried none of the disclosure keys
    and last-wins erased them. The victims must stay counted unless a later
    pass CLASSIFIES them (routed = recovered; failed/open = owned there)."""
    main = {'routed_single': ['X', 'V1', 'V2'], 'failed_single': ['Y'],
            'total_iterations': 10}
    reconcile = {'routed_single': ['Y'], 'failed_single': [],
                 'coverage_gate_nets': ['V1'],
                 'ripped_open_uncounted': ['V1', 'V2'],
                 'terminal_restores': {'V1': 'stub', 'V2': 'stub'},
                 'total_iterations': 5}
    narrow_final = {'routed_single': [], 'failed_single': ['Z'],
                    'total_iterations': 2}
    m = merge_summaries([main, reconcile, narrow_final])
    assert sorted(m['coverage_gate_nets']) == ['V1', 'V2'], m.get(
        'coverage_gate_nets')
    assert m['terminal_restores'] == {'V1': 'stub', 'V2': 'stub'}
    assert m['multipoint_pads_total'] == 2, (
        "each unowned victim must widen the deficit denominator by 1")
    # a victim a LATER pass re-routed is recovered, not broken
    recovered = merge_summaries(
        [main, reconcile, dict(narrow_final, routed_single=['V2'])])
    assert sorted(recovered['coverage_gate_nets']) == ['V1']
    assert recovered['terminal_restores'] == {'V1': 'stub'}
    # SAME-pass supersession, single-summary form (yv3: mark stub yet the
    # pass-end routed_single, re-derived from the union-find, has the net)
    solo = {'routed_single': ['W'], 'failed_single': [],
            'terminal_restores': {'W': 'stub'}, 'total_iterations': 1}
    assert merge_summaries([solo])['terminal_restores'] == {}
    print("  PASS: disturbed-but-unowned nets survive the merge")


def test_end_to_end_file_equals_merged_stdout():
    """The real thing: run route.py on an in-repo fixture and compare."""
    board = os.path.join(ROOT, 'kicad_files', 'splitflap_driver.kicad_pcb')
    if not os.path.isfile(board):
        print("  SKIP: fixture missing")
        return
    with tempfile.TemporaryDirectory() as td:
        js = os.path.join(td, 's.json')
        out = os.path.join(td, 's.kicad_pcb')
        r = subprocess.run([sys.executable, '-X', 'utf8',
                            os.path.join(ROOT, 'py_router', 'route.py'), board, out,
                            '--nets', 'GND', '--json-out', js],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', cwd=ROOT)
        assert r.returncode == 0, r.stdout[-2000:]
        assert os.path.isfile(js), "--json-out wrote no file"
        from_file = json.load(open(js, encoding='utf-8'))
        from_stdout = merge_route_summaries(r.stdout)
        assert from_file['status'] == 'routed', from_file
        expected = dict(from_stdout, scope='merged', status='routed')
        gate_lines = re.findall(r'JSON_IMPROVEMENT_GATE: (\{.*\})', r.stdout)
        if gate_lines:
            expected['improvement_gate'] = json.loads(gate_lines[-1])
        assert from_file == expected, (
            "the file must contain merged tallies plus the FINAL disposition:\n"
            f"  file keys: {sorted(from_file)}\n  expected keys: {sorted(expected)}")
    print("  PASS: --json-out == merged(stdout) plus final disposition on a real run")


def test_a_nothing_to_do_run_still_writes_the_file():
    """The early returns' file twin of the JSON_SUMMARY_MIN contract.

    "All nets are already fully connected" printed the console tally and
    wrote NO --json-out file, so a file reader could not tell the routine
    nothing-to-do state from a crash -- and external wrappers refused the
    run as unaccounted, which locked every already-routed board out of a
    re-record. The file carries the same empty tally, the status naming
    why it is empty, the env-knob echo, and deliberately NO
    min_clearance_used: a run that routed nothing applied no clearance,
    and inventing one would defeat a reader's floor check.
    """
    import route
    with tempfile.TemporaryDirectory() as td:
        js = os.path.join(td, 'summary.json')
        route._write_summary_min_file(js, 'already_connected')
        doc = json.load(open(js, encoding='utf-8'))
        assert doc['status'] == 'already_connected'
        assert doc['successful'] == 0 and doc['failed'] == 0
        assert 'min_clearance_used' not in doc, (
            "a run that routed nothing must not claim an applied clearance")
        assert isinstance(doc.get('env_knobs'), dict), (
            "the no-op file still states its environment")
    # No --json-out requested: a no-op, never a crash.
    route._write_summary_min_file(None, 'already_connected')
    # And both early returns actually call it.
    src = inspect.getsource(route.batch_route)
    assert src.count('_write_summary_min_file(json_out') >= 2, (
        "the no_valid_nets and already_connected early returns must both "
        "write the file they print")
    print("  PASS: a nothing-to-do run is accounted in the file too")


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for fn in fns:
        print(f"--- {fn.__name__}")
        fn()
    print("ALL PASS")
