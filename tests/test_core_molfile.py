import math
import tempfile
import unittest
from pathlib import Path

from chemvas.core.molfile import (
    MolfileError,
    MolfileLimitError,
    MolfileParseError,
    fit_molfile_model,
    parse_molfile,
    read_molfile,
    write_molfile,
)
from chemvas.domain.atom_aliases import ATOM_ALIAS_DEFINITIONS
from chemvas.domain.document import MoleculeModel
from chemvas.domain.document.schema import VALID_BOND_STYLES
from chemvas.features.rendering import style_for_existing_bond_overlay


def _ethanol() -> MoleculeModel:
    model = MoleculeModel()
    a = model.add_atom("C", 0.0, 0.0)
    b = model.add_atom("C", 30.0, 0.0)
    c = model.add_atom("O", 60.0, 0.0)
    model.add_bond(a, b, 1)
    model.add_bond(b, c, 1)
    return model


def _far_offset_ethanol() -> MoleculeModel:
    model = MoleculeModel()
    a = model.add_atom("C", 1_000_000.0, -2_000_000.0)
    b = model.add_atom("C", 1_000_030.0, -2_000_000.0)
    c = model.add_atom("O", 1_000_060.0, -2_000_000.0)
    model.add_bond(a, b, 1)
    model.add_bond(b, c, 1)
    return model


def _benzene() -> MoleculeModel:
    model = MoleculeModel()
    ids = [
        model.add_atom(
            "C",
            40 * math.cos(math.radians(60 * i)),
            40 * math.sin(math.radians(60 * i)),
        )
        for i in range(6)
    ]
    for i in range(6):
        model.add_bond(ids[i], ids[(i + 1) % 6], 2 if i % 2 == 0 else 1)
    return model


class MolfileWriterTest(unittest.TestCase):
    def test_every_supported_dotted_contact_is_rejected(self) -> None:
        overlay = style_for_existing_bond_overlay("double_outer", 2, "dotted", 1)
        self.assertEqual(overlay, ("dotted_double_outer", 2))
        styles = sorted(
            style for style in VALID_BOND_STYLES if style.startswith("dotted")
        )
        self.assertIn(overlay[0], styles)
        for style in styles:
            with self.subTest(style=style):
                model = _ethanol()
                model.bonds[0].style = style
                model.bonds[0].order = 1 if style == "dotted" else 2
                with self.assertRaisesRegex(MolfileError, "contact"):
                    write_molfile(model)

    def test_counts_line_and_terminator(self) -> None:
        block = write_molfile(_ethanol())
        lines = block.splitlines()
        self.assertEqual(lines[3], "  3  2  0  0  0  0  0  0  0  0999 V2000")
        self.assertTrue(block.endswith("M  END\n"))

    def test_y_axis_is_flipped_for_mdl_orientation(self) -> None:
        model = MoleculeModel()
        model.add_atom("C", 0.0, 0.0)
        model.add_atom("C", 0.0, 10.0)  # drawn lower on screen (canvas y grows down)
        model.add_bond(0, 1, 1)
        atom_lines = write_molfile(model).splitlines()[4:6]
        y_first = float(atom_lines[0].split()[1])
        y_second = float(atom_lines[1].split()[1])
        self.assertGreater(y_first, y_second)

    def test_far_offset_coordinates_stay_in_v2000_atom_fields(self) -> None:
        block = write_molfile(_far_offset_ethanol())

        for line, element in zip(block.splitlines()[4:7], ("C", "C", "O"), strict=True):
            self.assertLessEqual(len(line[0:10]), 10)
            self.assertLessEqual(len(line[10:20]), 10)
            self.assertLessEqual(len(line[20:30]), 10)
            self.assertEqual(line[31:34], f"{element:<3}")

    def test_huge_same_sign_coordinate_center_does_not_emit_infinity(self) -> None:
        model = MoleculeModel()
        model.add_atom("C", 1e308, 1e308)

        block = write_molfile(model)

        self.assertNotIn("inf", block.lower())
        self.assertEqual(block.splitlines()[4][0:30], "    0.0000    0.0000    0.0000")

    def test_wedge_and_hash_styles_become_stereo_flags(self) -> None:
        model = MoleculeModel()
        model.add_atom("C", 0.0, 0.0)
        model.add_atom("C", 30.0, 0.0)
        model.add_atom("C", 60.0, 0.0)
        model.add_bond(0, 1, 1)
        model.add_bond(1, 2, 1)
        model.bonds[0].style = "wedge"
        model.bonds[1].style = "hash"
        bond_lines = write_molfile(model).splitlines()[7:9]
        self.assertEqual(int(bond_lines[0][9:12]), 1)  # wedge -> up
        self.assertEqual(int(bond_lines[1][9:12]), 6)  # hash -> down

    def test_double_either_style_writes_only_order_two_stereo_three(self) -> None:
        for order in (1, 2, 3):
            with self.subTest(order=order):
                model = _ethanol()
                model.bonds[0].order = order
                model.bonds[0].style = "double_either"
                if order == 2:
                    bond_line = write_molfile(model).splitlines()[7]
                    self.assertEqual(bond_line[6:12], "  2  3")
                else:
                    with self.assertRaisesRegex(MolfileError, "double_either.*order 2"):
                        write_molfile(model)

    def test_ambiguous_ar_cannot_silently_become_argon(self) -> None:
        model = MoleculeModel()
        model.add_atom("C", 0, 0)
        model.add_atom("Ar", 20, 0)
        model.add_bond(0, 1, 1)
        with self.assertRaisesRegex(MolfileError, "Ar.*ambiguous"):
            write_molfile(model)

    def test_wavy_bond_does_not_silently_become_plain(self) -> None:
        model = _ethanol()
        model.bonds[0].style = "wavy"
        with self.assertRaisesRegex(MolfileError, "wavy"):
            write_molfile(model)

    def test_unsupported_label_raises(self) -> None:
        # Every abbreviation label is rejected because its atoms are not explicit.
        # fallback runs. "Ts" (tosyl) and "Ac" (acetyl) are also the symbols for
        # tennessine and actinium, and the canvas means the abbreviation, so
        # they must be rejected here too rather than written as those elements.
        for label in ATOM_ALIAS_DEFINITIONS:
            with self.subTest(label=label):
                model = MoleculeModel()
                model.add_atom(label, 0.0, 0.0)
                model.add_atom("O", 30.0, 0.0)
                model.add_bond(0, 1, 1)
                with self.assertRaises(MolfileError) as ctx:
                    write_molfile(model)
                self.assertIn(label, str(ctx.exception))

    def test_native_mol_preserves_ring_and_chain_connectivity(self) -> None:
        for model in (_benzene(), _ethanol()):
            with self.subTest(atoms=len(model.atoms)):
                restored = parse_molfile(write_molfile(model))
                self.assertEqual(
                    [a.element for a in restored.atoms.values()],
                    [a.element for a in model.atoms.values()],
                )
                self.assertEqual(
                    [(b.a, b.b, b.order) for b in restored.bonds],
                    [(b.a, b.b, b.order) for b in model.bonds],
                )

    def test_native_mol_preserves_formal_charge(self) -> None:
        model = MoleculeModel()
        model.add_atom("N", 0.0, 0.0)
        block = write_molfile(model, atom_annotations={0: {"formal_charge": 1}})
        self.assertIn("M  CHG", block)
        self.assertEqual(
            parse_molfile(block).atom_annotations, {0: {"formal_charge": 1}}
        )


class MolfileLimitsTest(unittest.TestCase):
    def test_atom_count_over_v2000_limit_raises(self) -> None:
        model = MoleculeModel()
        for index in range(1000):
            model.add_atom("C", float(index), 0.0)

        with self.assertRaisesRegex(MolfileLimitError, "at most 999 atoms"):
            write_molfile(model)

    def test_limit_raises_before_alias_rejection(self) -> None:
        # A too-large drawing containing an abbreviation must surface the hard
        # limit, not the alias error regardless of any unsupported abbreviation.
        model = MoleculeModel()
        model.add_atom("Ph", 0.0, 0.0)
        for index in range(1000):
            model.add_atom("C", float(index + 1), 0.0)

        with self.assertRaisesRegex(MolfileLimitError, "at most 999 atoms"):
            write_molfile(model)

    def test_charge_outside_mdl_range_raises(self) -> None:
        model = _ethanol()

        with self.assertRaisesRegex(MolfileLimitError, "outside the MDL range"):
            write_molfile(model, atom_annotations={0: {"formal_charge": 16}})

    def test_charge_at_mdl_range_boundary_is_written(self) -> None:
        model = _ethanol()

        block = write_molfile(model, atom_annotations={0: {"formal_charge": -15}})

        self.assertIn("M  CHG  1   1 -15", block)

    def test_radical_count_above_two_raises_instead_of_being_collapsed(self) -> None:
        model = _ethanol()

        with self.assertRaisesRegex(MolfileLimitError, "without data loss"):
            write_molfile(model, atom_annotations={0: {"radical_electrons": 3}})

    def test_negative_radical_count_raises_instead_of_being_reinterpreted(self) -> None:
        model = _ethanol()

        with self.assertRaisesRegex(MolfileLimitError, "without data loss"):
            write_molfile(model, atom_annotations={0: {"radical_electrons": -1}})

    def test_coordinate_span_outside_v2000_field_raises(self) -> None:
        model = MoleculeModel()
        model.add_atom("C", -100_000_000.0, 0.0)
        model.add_atom("C", 100_000_000.0, 0.0)

        with self.assertRaisesRegex(MolfileLimitError, "10-character atom-field"):
            write_molfile(model)

    def test_coordinate_center_overflow_raises_limit_error(self) -> None:
        model = MoleculeModel()
        model.add_atom("C", -1e308, 0.0)
        model.add_atom("C", 1e308, 0.0)

        with self.assertRaisesRegex(MolfileLimitError, "finite V2000"):
            write_molfile(model)

    def test_coordinate_scale_overflow_raises_limit_error(self) -> None:
        model = MoleculeModel()
        atom_1 = model.add_atom("C", 0.0, 0.0)
        atom_2 = model.add_atom("C", 1.4e308, 1.4e308)
        model.add_bond(atom_1, atom_2, 1)

        with self.assertRaisesRegex(MolfileLimitError, "finite V2000"):
            write_molfile(model)


def _annotated_stereo_model() -> tuple[MoleculeModel, dict[int, dict[str, int]]]:
    """A molecule exercising every construct the writer emits: bond orders
    1/2/3, wedge/hash stereo, formal charges, and radicals."""
    model = MoleculeModel()
    a = model.add_atom("C", 0.0, 0.0)
    b = model.add_atom("N", 30.0, 0.0)
    c = model.add_atom("O", 60.0, 15.0)
    d = model.add_atom("C", 30.0, -30.0)
    e = model.add_atom("C", 0.0, -30.0)
    model.add_bond(a, b, 1)
    model.add_bond(b, c, 1)
    model.add_bond(b, d, 2)
    model.add_bond(a, e, 3)
    model.bonds[0].style = "wedge"
    model.bonds[1].style = "hash"
    model.bonds[2].style = "double"
    model.bonds[3].style = "triple"
    annotations = {
        b: {"formal_charge": 1},
        c: {"formal_charge": -1},
        d: {"radical_electrons": 1},
        e: {"radical_electrons": 2},
    }
    return model, annotations


def _average_bond_length(model: MoleculeModel) -> float:
    lengths = [
        math.hypot(
            model.atoms[bond.a].x - model.atoms[bond.b].x,
            model.atoms[bond.a].y - model.atoms[bond.b].y,
        )
        for bond in model.bonds
        if bond is not None
    ]
    return sum(lengths) / len(lengths)


def _bounds_center(model: MoleculeModel) -> tuple[float, float]:
    min_x, min_y, max_x, max_y = model.bounds()
    return (min_x + (max_x - min_x) / 2.0, min_y + (max_y - min_y) / 2.0)


def _replaced_line(block: str, index: int, line: str) -> str:
    lines = block.splitlines()
    lines[index] = line
    return "\n".join(lines) + "\n"


class MolfileParserRoundTripTest(unittest.TestCase):
    def test_double_either_flag_survives_native_mol_round_trip(self) -> None:
        # The external flag, not a native writer, provides the import oracle.
        for endpoints in ((1, 2), (2, 1)):
            with self.subTest(endpoints=endpoints):
                original = _replaced_line(
                    write_molfile(_ethanol()),
                    7,
                    f"{endpoints[0]:>3}{endpoints[1]:>3}  2  3  0  0  0",
                )
                model = parse_molfile(original)
                self.assertEqual(model.bonds[0].style, "double_either")
                self.assertEqual(model.bonds[0].order, 2)
                rewritten = write_molfile(model)
                self.assertEqual(
                    rewritten.splitlines()[7][0:12], original.splitlines()[7][0:12]
                )
                reopened = parse_molfile(rewritten)
                self.assertEqual(reopened.bonds[0], model.bonds[0])

    def test_byte_reader_tolerates_only_ignored_header_encoding(self) -> None:
        original = write_molfile(_ethanol()).encode("utf-8")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "header.mol"
            for encoding in ("utf-8", "latin-1"):
                with self.subTest(encoding=encoding):
                    lines = original.split(b"\n")
                    lines[0] = "Ester Å".encode(encoding)
                    raw = b"\n".join(lines)
                    path.write_bytes(raw)
                    self.assertEqual(
                        write_molfile(read_molfile(path)),
                        write_molfile(parse_molfile(original.decode())),
                    )
                    self.assertEqual(path.read_bytes(), raw)
            for line_index in (3, 4, 7, 9):
                with self.subTest(structural_line=line_index + 1):
                    lines = original.split(b"\n")
                    lines[line_index] += b"\xff"
                    raw = b"\n".join(lines)
                    path.write_bytes(raw)
                    with self.assertRaisesRegex(
                        MolfileParseError,
                        f"structural data on line {line_index + 1} is not valid UTF-8",
                    ):
                        read_molfile(path)
                    self.assertEqual(path.read_bytes(), raw)

    def test_header_controls_do_not_create_extra_records(self) -> None:
        original = write_molfile(_ethanol())
        expected = write_molfile(parse_molfile(original))
        for separator in ("\n", "\r\n", "\r"):
            for index in range(3):
                for control in (
                    "\f",
                    "\v",
                    "\x1c",
                    "\x1d",
                    "\x1e",
                    "\x85",
                    "\u2028",
                    "\u2029",
                ):
                    with self.subTest(
                        separator=repr(separator), header=index, control=repr(control)
                    ):
                        lines = original.split("\n")
                        lines[index] = f"header{control}text"
                        parsed = parse_molfile(separator.join(lines))
                        self.assertEqual(write_molfile(parsed), expected)

    def test_graph_charges_stereo_and_coordinates_survive_round_trip(self) -> None:
        model, annotations = _annotated_stereo_model()

        parsed = parse_molfile(write_molfile(model, atom_annotations=annotations))

        # Undo the writer's normalisation with the original scale/placement so
        # the coordinates can be compared directly.
        fit_molfile_model(
            parsed,
            bond_length=_average_bond_length(model),
            center=_bounds_center(model),
        )
        self.assertEqual(set(parsed.atoms), set(model.atoms))
        for atom_id, atom in model.atoms.items():
            self.assertEqual(parsed.atoms[atom_id].element, atom.element)
            self.assertAlmostEqual(parsed.atoms[atom_id].x, atom.x, delta=0.01)
            self.assertAlmostEqual(parsed.atoms[atom_id].y, atom.y, delta=0.01)
        self.assertEqual(
            [(bond.a, bond.b, bond.order, bond.style) for bond in parsed.bonds],
            [(bond.a, bond.b, bond.order, bond.style) for bond in model.bonds],
        )
        self.assertEqual(parsed.atom_annotations, annotations)

    def test_fit_centers_the_structure_and_applies_the_bond_length(self) -> None:
        parsed = parse_molfile(write_molfile(_far_offset_ethanol()))

        fit_molfile_model(parsed, bond_length=48.0)

        self.assertAlmostEqual(_average_bond_length(parsed), 48.0, delta=0.01)
        center_x, center_y = _bounds_center(parsed)
        self.assertAlmostEqual(center_x, 0.0, delta=0.01)
        self.assertAlmostEqual(center_y, 0.0, delta=0.01)

    def test_fallback_bond_length_is_only_used_without_measurable_bonds(self) -> None:
        model = MoleculeModel()
        model.add_atom("Na", -48.0, 0.0)
        model.add_atom("Cl", 48.0, 0.0)
        for length in (20.0, 48.0):
            parsed = parse_molfile(write_molfile(model, fallback_bond_length=length))
            fit_molfile_model(parsed, bond_length=length)
            self.assertAlmostEqual(parsed.atoms[1].x - parsed.atoms[0].x, 96.0)
        with self.assertRaises(MolfileLimitError):
            write_molfile(model, fallback_bond_length=0.0)
        self.assertEqual(
            write_molfile(_ethanol(), fallback_bond_length=48.0),
            write_molfile(_ethanol()),
        )

    def test_single_atom_without_bonds_lands_on_the_center(self) -> None:
        model = MoleculeModel()
        model.add_atom("Fe", 123.0, -456.0)

        parsed = parse_molfile(write_molfile(model))
        fit_molfile_model(parsed, bond_length=48.0, center=(10.0, 20.0))

        self.assertEqual(parsed.atoms[0].element, "Fe")
        self.assertAlmostEqual(parsed.atoms[0].x, 10.0, delta=0.01)
        self.assertAlmostEqual(parsed.atoms[0].y, 20.0, delta=0.01)


class MolfileParserErrorTest(unittest.TestCase):
    def test_v3000_counts_line_raises(self) -> None:
        block = write_molfile(_ethanol()).replace("V2000", "V3000")

        with self.assertRaisesRegex(MolfileParseError, "V3000"):
            parse_molfile(block)

    def test_junk_counts_line_raises(self) -> None:
        block = _replaced_line(write_molfile(_ethanol()), 3, "not a counts line")

        with self.assertRaisesRegex(MolfileParseError, "V2000"):
            parse_molfile(block)

    def test_malformed_atom_count_raises(self) -> None:
        block = write_molfile(_ethanol())
        counts_line = block.splitlines()[3]
        block = _replaced_line(block, 3, "  x" + counts_line[3:])

        with self.assertRaisesRegex(MolfileParseError, "malformed atom count"):
            parse_molfile(block)

    def test_every_unsupported_counts_field_rejects_non_zero_data(self) -> None:
        field_ranges = (
            (6, 9),
            (9, 12),
            (12, 15),
            (15, 18),
            (18, 21),
            (21, 24),
            (24, 27),
            (27, 30),
        )
        original = write_molfile(_ethanol())
        counts_line = original.splitlines()[3]

        for start, end in field_ranges:
            with self.subTest(field=(start, end)):
                block = _replaced_line(
                    original,
                    3,
                    counts_line[:start] + "  1" + counts_line[end:],
                )
                with self.assertRaisesRegex(MolfileParseError, "unsupported"):
                    parse_molfile(block)

    def test_exact_counts_property_line_count_is_accepted(self) -> None:
        original = write_molfile(_ethanol())
        counts_line = original.splitlines()[3]
        block = _replaced_line(original, 3, counts_line[:30] + "  1" + counts_line[33:])

        parsed = parse_molfile(block)

        self.assertEqual(len(parsed.atoms), 3)

    def test_exact_counts_multiple_property_line_count_is_accepted(self) -> None:
        annotations = {
            0: {"formal_charge": 1},
            1: {"radical_electrons": 1},
        }
        original = write_molfile(_ethanol(), atom_annotations=annotations)
        counts_line = original.splitlines()[3]
        block = _replaced_line(original, 3, counts_line[:30] + "  3" + counts_line[33:])

        parsed = parse_molfile(block)

        self.assertEqual(parsed.atom_annotations, annotations)

    def test_incorrect_counts_property_line_count_raises(self) -> None:
        original = write_molfile(_ethanol())
        counts_line = original.splitlines()[3]
        block = _replaced_line(original, 3, counts_line[:30] + "  2" + counts_line[33:])

        with self.assertRaisesRegex(MolfileParseError, "declares 2 property lines"):
            parse_molfile(block)

    def test_truncated_file_raises(self) -> None:
        block = write_molfile(_ethanol())

        with self.assertRaisesRegex(MolfileParseError, "ends before"):
            parse_molfile("\n".join(block.splitlines()[:5]) + "\n")

    def test_missing_end_terminator_raises(self) -> None:
        lines = write_molfile(_ethanol()).splitlines()

        with self.assertRaisesRegex(MolfileParseError, "'M  END'"):
            parse_molfile("\n".join(lines[:-1]) + "\n")

    def test_content_after_end_terminator_raises(self) -> None:
        block = write_molfile(_ethanol()) + "$$$$\n"

        with self.assertRaisesRegex(MolfileParseError, "after 'M  END'"):
            parse_molfile(block)

    def test_unknown_element_symbol_raises(self) -> None:
        block = write_molfile(_ethanol())
        atom_line = block.splitlines()[4]
        block = _replaced_line(block, 4, atom_line[:31] + "Xx " + atom_line[34:])

        with self.assertRaisesRegex(MolfileParseError, "'Xx'"):
            parse_molfile(block)

    def test_element_symbol_an_abbreviation_shadows_raises(self) -> None:
        # Reading these back as elements would silently turn an actinium atom
        # into an acetyl group, because the canvas draws the label as the
        # abbreviation.
        original = write_molfile(_ethanol())
        atom_line = original.splitlines()[4]

        for symbol in ("Ac", "Ts"):
            with self.subTest(symbol=symbol):
                block = _replaced_line(
                    original, 4, atom_line[:31] + f"{symbol:<3}" + atom_line[34:]
                )
                with self.assertRaisesRegex(MolfileParseError, "abbreviation label"):
                    parse_molfile(block)

    def test_non_zero_z_coordinate_raises(self) -> None:
        block = write_molfile(_ethanol())
        atom_line = block.splitlines()[4]
        block = _replaced_line(block, 4, atom_line[:20] + "    1.0000" + atom_line[30:])

        with self.assertRaisesRegex(MolfileParseError, "z"):
            parse_molfile(block)

    def test_atom_block_charge_code_raises_instead_of_being_discarded(self) -> None:
        block = write_molfile(_ethanol())
        atom_line = block.splitlines()[4]
        block = _replaced_line(block, 4, atom_line[:36] + "  3" + atom_line[39:])

        with self.assertRaisesRegex(MolfileParseError, "atom-block charge code 3"):
            parse_molfile(block)

    def test_every_unsupported_atom_field_rejects_non_zero_data(self) -> None:
        field_ranges = (
            (34, 36),
            (36, 39),
            (39, 42),
            (42, 45),
            (45, 48),
            (48, 51),
            (51, 54),
            (54, 57),
            (57, 60),
            (60, 63),
            (63, 66),
            (66, 69),
        )
        original = write_molfile(_ethanol())
        atom_line = original.splitlines()[4]

        for start, end in field_ranges:
            with self.subTest(field=(start, end)):
                value = f"{1:>{end - start}}"
                block = _replaced_line(
                    original, 4, atom_line[:start] + value + atom_line[end:]
                )
                with self.assertRaisesRegex(MolfileParseError, "unsupported"):
                    parse_molfile(block)

    def test_unsupported_bond_order_raises(self) -> None:
        block = _replaced_line(write_molfile(_ethanol()), 7, "  1  2  4  0  0  0  0")

        with self.assertRaisesRegex(MolfileParseError, "order 4"):
            parse_molfile(block)

    def test_unsupported_stereo_flag_raises(self) -> None:
        block = _replaced_line(write_molfile(_ethanol()), 7, "  1  2  1  4  0  0  0")

        with self.assertRaisesRegex(MolfileParseError, "stereo flag 4"):
            parse_molfile(block)

    def test_double_either_flag_on_non_double_bond_is_rejected(self) -> None:
        for order in (1, 3):
            with self.subTest(order=order):
                block = _replaced_line(
                    write_molfile(_ethanol()), 7, f"  1  2{order:>3}  3  0  0  0"
                )
                with self.assertRaisesRegex(MolfileParseError, "flag 3.*order 2"):
                    parse_molfile(block)

    def test_every_unsupported_bond_field_rejects_non_zero_data(self) -> None:
        original = write_molfile(_ethanol())
        bond_line = original.splitlines()[7]

        for start, end in ((12, 15), (15, 18), (18, 21)):
            with self.subTest(field=(start, end)):
                block = _replaced_line(
                    original,
                    7,
                    bond_line[:start] + "  1" + bond_line[end:],
                )
                with self.assertRaisesRegex(MolfileParseError, "unsupported"):
                    parse_molfile(block)

    def test_bond_data_after_supported_fields_raises(self) -> None:
        original = write_molfile(_ethanol())
        bond_line = original.splitlines()[7]
        block = _replaced_line(original, 7, bond_line + "  1")

        with self.assertRaisesRegex(MolfileParseError, "after the V2000 bond fields"):
            parse_molfile(block)

    def test_bond_atom_index_outside_atom_block_raises(self) -> None:
        block = _replaced_line(write_molfile(_ethanol()), 7, "  1  9  1  0  0  0  0")

        with self.assertRaisesRegex(MolfileParseError, "atom 9"):
            parse_molfile(block)

    def test_duplicate_bond_raises(self) -> None:
        block = write_molfile(_ethanol())
        lines = block.splitlines()
        lines.insert(8, lines[7])
        counts_line = lines[3]
        lines[3] = counts_line[:3] + "  3" + counts_line[6:]

        with self.assertRaisesRegex(MolfileParseError, "invalid"):
            parse_molfile("\n".join(lines) + "\n")

    def test_first_invalid_pair_precedes_later_malformed_bond(self) -> None:
        for endpoints, reason in (("  2  1", "already bonded"), ("  2  2", "distinct")):
            with self.subTest(endpoints=endpoints):
                lines = write_molfile(_ethanol()).splitlines()
                lines[3] = lines[3][:3] + "  3" + lines[3][6:]
                lines[8] = endpoints + lines[8][6:]
                lines.insert(9, "malformed")
                with self.assertRaisesRegex(
                    MolfileParseError, f"bond line 9 is invalid .*{reason}"
                ):
                    parse_molfile("\n".join(lines))

    def test_charge_outside_mdl_range_raises(self) -> None:
        lines = write_molfile(_ethanol()).splitlines()
        lines.insert(-1, "M  CHG  1   1  16")

        with self.assertRaisesRegex(MolfileParseError, "outside the MDL range"):
            parse_molfile("\n".join(lines) + "\n")

    def test_singlet_radical_code_raises_instead_of_changing_multiplicity(self) -> None:
        lines = write_molfile(_ethanol()).splitlines()
        lines.insert(-1, "M  RAD  1   1   1")

        with self.assertRaisesRegex(MolfileParseError, "singlet spin multiplicity"):
            parse_molfile("\n".join(lines) + "\n")

    def test_unsupported_property_line_raises(self) -> None:
        lines = write_molfile(_ethanol()).splitlines()
        lines.insert(-1, "M  ISO  1   1   2")

        with self.assertRaisesRegex(MolfileParseError, "unsupported line"):
            parse_molfile("\n".join(lines) + "\n")
