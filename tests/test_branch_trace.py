"""Check branch identity and both successors independently of the coverage suites."""
import dis
import tempfile
import unittest
from pathlib import Path

from branch_trace import BranchTrace, read_trace, static_arcs, trace_command
from tautolib import load_vendored

cli_args = load_vendored("ontautology_cli_args", "vendor/cli_args.py")


class BranchTraceTests(unittest.TestCase):
    def test_large_conditional_in_loop_keeps_all_four_arcs(self):
        # Force an EXTENDED_ARG on the forward conditional jump.
        source = ("def visit(values):\n    total = 0\n    for value in values:\n"
                  "        if value:\n" + "            total += 1\n" * 300
                  + "    return total\n")
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory, "sample.py"))
            code = compile(source, path, "exec")
            scope = {}
            exec(code, scope)
            visit = scope["visit"]
            instructions = list(dis.get_instructions(visit))
            self.assertTrue(any(i.opname == "EXTENDED_ARG" for i in instructions))
            expected = static_arcs(code)
            self.assertEqual(len(expected), 4)
            trace = BranchTrace([path])
            trace.start()
            try:
                self.assertEqual(visit([]), 0)
                self.assertEqual(len(trace.arcs[path]), 1)
                self.assertEqual(visit([False]), 0)
                self.assertEqual(len(trace.arcs[path]), 3)
                self.assertEqual(visit([True]), 300)
            finally:
                trace.stop()
            self.assertEqual(trace.arcs[path], expected)

            Path(path).write_text(source + "visit([False, True])\n", encoding="utf-8")
            dest = Path(directory, "trace.json")
            result = cli_args.run_command(cli_args.Command(trace_command(path, dest, [path])))
            self.assertEqual(result.returncode, 0, result.stderr)
            lines, arcs = read_trace(dest)[path]
            self.assertIn(4, lines)
            self.assertEqual(arcs, expected)
