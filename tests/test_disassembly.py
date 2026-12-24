import unittest

from harness.build import instruction_counts


class Disassembly(unittest.TestCase):
    def test_duplicate_demangled_labels_are_separate_code_ranges(self):
        # Two private functions in distinct translation units may print
        # the same demangled label. Each machine-code range contributes once.
        listing = """\
Disassembly of section .text:
0000000000001110 <(anonymous namespace)::parse()>:
    1110: push   %rbp
    1111: pop    %rbp
    1112: ret
0000000000001120 <(anonymous namespace)::parse()>:
    1120: ret
0000000000001130 <main>:
    1130: call   1110 <(anonymous namespace)::parse()>
    1135: call   1120 <(anonymous namespace)::parse()>
    113a: ret
"""
        total, names = instruction_counts(listing.splitlines())
        self.assertEqual(total, 7)
        self.assertEqual(names["main"], 3)
        self.assertCountEqual((n for label, n in names.items() if "parse()" in label), [3, 1])
