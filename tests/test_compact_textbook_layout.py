import tempfile
import unittest
from pathlib import Path

from ai_spice.asc_compiler import SchematicBuilder
from ai_spice.ltspice_project import compile_netlist_to_asc, wire_signal_nets_on_schematic
from tests.test_step9_amplifier_topologies import NETLIST_COMMON_EMITTER
from tests.test_step10_generalized_layouts import NETLIST_SALLEN_KEY


class TestCompactTextbookLayout(unittest.TestCase):
    def test_router_does_not_add_a_second_path_to_preconnected_flags(self):
        schematic = SchematicBuilder()
        existing_path = [(128, 128), (160, 128), (160, 256), (352, 256), (352, 128), (384, 128)]
        for start, end in zip(existing_path, existing_path[1:]):
            schematic.connect_points(start, end)
        for x in (128, 256, 384):
            schematic.add_flag((x, 128), "signal")

        self.assertEqual(wire_signal_nets_on_schematic(schematic), 1)
        self.assertEqual(len(schematic.wires), 6)

    def test_common_emitter_keeps_the_stage_and_load_close(self):
        with tempfile.TemporaryDirectory() as directory:
            schematic = compile_netlist_to_asc(NETLIST_COMMON_EMITTER, str(Path(directory) / "ce.asc"))
        left, _, right, _ = schematic.get_circuit_bounds()
        self.assertLessEqual(right - left, 1280)
        self.assertEqual(schematic.run_geometric_drc(), [])

    def test_sallen_key_places_feedback_over_the_path_and_load_after_opamp(self):
        with tempfile.TemporaryDirectory() as directory:
            schematic = compile_netlist_to_asc(NETLIST_SALLEN_KEY, str(Path(directory) / "sk.asc"))
        components = schematic.components
        self.assertEqual(components["C1"].orientation, "R90")
        self.assertLess(components["C1"].y, components["R1"].y)
        self.assertGreater(components["RL"].x, components["X1"].x)
        self.assertEqual(sum(f.net_name == "MID" for f in schematic.flags), 1)
        self.assertEqual(schematic.run_geometric_drc(), [])

    def test_generated_sallen_key_has_no_unused_wire_ends(self):
        with tempfile.TemporaryDirectory() as directory:
            schematic = compile_netlist_to_asc(NETLIST_SALLEN_KEY, str(Path(directory) / "sk.asc"))
        terminals = {p for c in schematic.components.values() for p in c.unique_pin_points()}
        terminals.update((f.x, f.y) for f in schematic.flags)
        ends = {(w.x1, w.y1) for w in schematic.wires} | {(w.x2, w.y2) for w in schematic.wires}
        for x, y in ends - terminals:
            directions = set()
            for wire in schematic.wires:
                if wire.y1 == wire.y2 == y and min(wire.x1, wire.x2) <= x <= max(wire.x1, wire.x2):
                    directions.update("right" if endpoint > x else "left"
                                      for endpoint in (wire.x1, wire.x2) if endpoint != x)
                if wire.x1 == wire.x2 == x and min(wire.y1, wire.y2) <= y <= max(wire.y1, wire.y2):
                    directions.update("down" if endpoint > y else "up"
                                      for endpoint in (wire.y1, wire.y2) if endpoint != y)
            self.assertGreaterEqual(len(directions), 2, f"Unused wire ending at {(x, y)}")

    def test_phase_shift_oscillator_displays_three_cr_sections_in_order(self):
        netlist = """* Three unbuffered CR sections, deliberately shuffled
VCC VCC 0 5
VEE VEE 0 -5
RbiasB 0 B 1k
CX3 C B 1.2n
CX1 A Q 1.2n
RF SUM Q 33k
Rin SUM C 1k
XU1 0 SUM VCC VEE Q UniversalOpamp2
CX2 B A 1.2n
RbiasA A 0 1k
.end
"""
        with tempfile.TemporaryDirectory() as directory:
            schematic = compile_netlist_to_asc(netlist, str(Path(directory) / "phase-shift.asc"))
            polarized = compile_netlist_to_asc(
                netlist.replace("CX3 C B 1.2n", "CX3 B C 1.2n IC=1"),
                str(Path(directory) / "phase-shift-ic.asc"),
            )
        parts = schematic.components
        capacitors = [parts[name] for name in ("CX1", "CX2", "CX3")]
        self.assertEqual({cap.orientation for cap in capacitors}, {"R90"})
        self.assertEqual(len({cap.y for cap in capacitors}), 1)
        self.assertLess(parts["CX1"].x, parts["CX2"].x)
        self.assertLess(parts["CX2"].x, parts["CX3"].x)
        self.assertLess(parts["Rin"].x, parts["U1"].x)
        self.assertLess(parts["RF"].y, parts["U1"].y)
        self.assertEqual(schematic.run_geometric_drc(), [])
        cap = polarized.components["CX3"]
        self.assertEqual(cap.spice_line, "IC=1")
        self.assertLess(cap.pin("1")[0], cap.pin("2")[0])

    def test_sallen_key_feedback_capacitor_preserves_initial_condition_polarity(self):
        netlist = NETLIST_SALLEN_KEY.replace("C1 OUT MID 10n", "C1 MID OUT 10n IC=1")
        with tempfile.TemporaryDirectory() as directory:
            schematic = compile_netlist_to_asc(netlist, str(Path(directory) / "sk-ic.asc"))
        cap = schematic.components["C1"]
        self.assertEqual(cap.spice_line, "IC=1")
        self.assertLess(cap.pin("1")[0], cap.pin("2")[0])

    def test_router_connects_wires_that_cross_without_a_junction(self):
        schematic = SchematicBuilder()
        schematic.add_wire(128, 192, 256, 192)
        schematic.add_wire(192, 128, 192, 256)
        schematic.add_flag((128, 192), "signal")
        schematic.add_flag((192, 128), "signal")
        schematic.sanitize_visual_layout()
        initial_wire_count = len(schematic.wires)

        self.assertEqual(wire_signal_nets_on_schematic(schematic), 1)
        self.assertGreater(len(schematic.wires), initial_wire_count)
        self.assertEqual(len(schematic.flags), 1)
