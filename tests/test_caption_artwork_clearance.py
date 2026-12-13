"""Caption translation against painted native CDXML artwork."""

import unittest
import xml.etree.ElementTree as ET

from chemvas.features.export.cdxml_caption_clearance import require_clear_translation


class ArtworkClearanceTest(unittest.TestCase):
    def move(self, artwork: str, x: float, y: float, *, start: float = -30) -> None:
        root = ET.fromstring(
            f'<CDXML LineWidth="1" BoldWidth="8"><page>{artwork}</page></CDXML>'
        )
        require_clear_translation(
            root, {0: [(x, start, x + 1, start + 1)]}, {0: [0, y - start]}
        )

    def test_head_fill_and_open_wings(self):
        arrow = '<arrow Tail3D="0 0 0" Head3D="100 0 0" HeadSize="2000" ArrowheadWidth="1000" ArrowheadHead="Full"/>'
        with self.assertRaisesRegex(ValueError, "collision with arrow"):
            self.move(arrow, 83, -5)
        self.move(arrow, 98, -5)
        open_head = arrow.replace("/>", ' ArrowheadType="Angle"/>')
        self.move(open_head, 83, -5)
        with self.assertRaisesRegex(ValueError, "collision with arrow"):
            self.move(open_head, 90, -5)

    def test_half_head_only_blocks_its_painted_side(self):
        arrow = '<arrow Tail3D="0 0 0" Head3D="100 0 0" ArrowheadHead="HalfRight" ArrowheadWidth="600"/>'
        self.move(arrow, 95, -3)
        with self.assertRaisesRegex(ValueError, "collision with arrow"):
            self.move(arrow, 95, 2)

    def test_equilibrium_shafts_gap_and_opposite_heads(self):
        arrow = '<arrow Tail3D="0 0 0" Head3D="100 0 0" ArrowheadHead="HalfLeft" ArrowheadTail="HalfLeft" ArrowShaftSpacing="1000" ArrowheadWidth="600"/>'
        self.move(arrow, 50, -0.5)
        for x, y in [(50, -5), (50, 5), (95, -8), (4, 7)]:
            with (
                self.subTest(x=x, y=y),
                self.assertRaisesRegex(ValueError, "collision with arrow"),
            ):
                self.move(arrow, x, y)

    def test_bold_shafts(self):
        for shape in (
            '<arrow Tail3D="0 0 0" Head3D="100 0 0" LineType="Bold"/>',
            '<graphic GraphicType="Line" BoundingBox="100 0 0 0" LineType="Bold"/>',
        ):
            self.move(shape, 50, 4)
            with self.assertRaisesRegex(ValueError, "collision with (arrow|line)"):
                self.move(shape, 50, 3)

    def test_empty_interior_to_border(self):
        rect = '<graphic GraphicType="Rectangle" BoundingBox="100 100 0 0"/>'
        self.move(rect, 50, 60, start=50)
        for y in (-0.5, 99.5):
            with self.assertRaisesRegex(ValueError, "collision with graphic"):
                self.move(rect, 50, y, start=50)
        with self.assertRaisesRegex(ValueError, "collision with graphic"):
            self.move(rect.replace("/>", ' RectangleType="Filled"/>'), 50, 60)

    def test_bold_oval_and_curve_extents(self):
        oval = (
            '<graphic GraphicType="Oval" OvalType="Bold" Center3D="0 0 0" '
            'MajorAxisEnd3D="10 0 0" MinorAxisEnd3D="0 10 0"/>'
        )
        curve = '<curve CurveType="4" CurvePoints="0 0 10 0 20 0 30 0"/>'
        with self.assertRaisesRegex(ValueError, "collision with oval"):
            self.move(oval, 0, 11)
        with self.assertRaisesRegex(ValueError, "collision with curve"):
            self.move(curve, 15, 2)
        self.move(oval.replace('OvalType="Bold"', ""), 0, 11)
        self.move(curve.replace('CurveType="4"', ""), 15, 2)

    def test_legacy_axis_box_covers_square(self):
        for kind in ("Oval", "Orbital"):
            shape = f'<graphic GraphicType="{kind}" BoundingBox="20 10 10 10"/>'
            for point in ((0, 0), (19, 19)):
                with (
                    self.subTest(kind=kind, point=point),
                    self.assertRaisesRegex(
                        ValueError, f"collision with {kind.lower()}"
                    ),
                ):
                    self.move(shape, *point)
            self.move(shape, 22, 22)

    def test_unfilled_rectangle_corner_outside_vertex(self):
        rect = (
            '<graphic GraphicType="Rectangle" RectangleType="Bold" '
            'BoundingBox="100 100 0 0"/>'
        )
        root = ET.fromstring(
            f'<CDXML LineWidth="1" BoldWidth="8"><page>{rect}</page></CDXML>'
        )
        with self.assertRaisesRegex(ValueError, "collision with graphic"):
            require_clear_translation(root, {0: [(-3, -30, -1, -28)]}, {0: [0, 27]})
        require_clear_translation(root, {0: [(-6, -30, -4.5, -28.5)]}, {0: [0, 24]})
        self.move(rect, 50, 60)
