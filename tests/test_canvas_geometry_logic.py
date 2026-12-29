import math
import subprocess
import sys
import unittest
from pathlib import Path

from chemvas.ui.canvas.canvas_geometry_logic import (
    farthest_corner_distance,
    glyph_contour_clip_t,
    glyph_convex_hull,
    line_rect_clip_t,
    ray_rect_exit_distance,
    segment_intersection_t,
    shortcut_mark_offset,
)
from tests.subprocess_support import CHILD_TIMEOUT


class CanvasGeometryLogicTest(unittest.TestCase):
    def test_farthest_corner_combines_horizontal_and_vertical_extremes(self):
        for point in ((0, 1), (3, -7), (-10, 8), (0, 0)):
            corners = [(x, y) for x in (-4, 4) for y in (-2, 2)]
            self.assertEqual(
                farthest_corner_distance(point, (-4, -2, 4, 2)),
                max(math.dist(point, corner) for corner in corners),
            )

    def test_crowded_marks_keep_the_preferred_point_unless_occupied(self) -> None:
        def place(obstacles, **options):
            return shortcut_mark_offset(
                (0, 0),
                (-1, -1, 1, 1),
                obstacles,
                bond_length=20,
                click_offset=lambda x, y: (8 * x, 8 * y),
                **options,
            )

        self.assertEqual(place([]), (8, -8))
        self.assertEqual(place([], preferred=(4, -6)), (4, -6))
        self.assertEqual(
            place([], preferred=(4, -6), blocked=lambda x, y: True), (4, -6)
        )
        self.assertEqual(
            place([(3, -7, 5, -5)], preferred=(4, -6), blocked=lambda x, y: True),
            (8, -8),
        )

    def test_full_compass_uses_nearby_space_away_from_other_ink(self) -> None:
        occupied = [
            (x - 1, y - 1, x + 1, y + 1)
            for x in (-8, 0, 8)
            for y in (-8, 0, 8)
            if x or y
        ]
        # A distant mark should not push the next one further away.
        occupied.append((99, 99, 101, 101))
        dx, dy = shortcut_mark_offset(
            (0, 0),
            (-1, -1, 1, 1),
            occupied,
            bond_length=20,
            click_offset=lambda x, y: (8 * x, 8 * y),
            blocked=lambda x, y: x != 0 or y <= 0,
        )
        self.assertEqual(dx, 0)
        self.assertGreater(dy, 10)
        self.assertLess(dy, 20)

    def test_line_rect_clip_t_handles_crossing_parallel_and_disjoint_cases(
        self,
    ) -> None:
        rect = (0.0, 0.0, 2.0, 2.0)

        self.assertEqual(
            line_rect_clip_t((-1.0, 1.0), (3.0, 1.0), rect),
            (0.25, 0.75),
        )
        self.assertEqual(
            line_rect_clip_t((0.5, 0.5), (1.5, 1.5), rect),
            (0.0, 1.0),
        )
        self.assertIsNone(line_rect_clip_t((-1.0, 3.0), (3.0, 3.0), rect))
        self.assertIsNone(line_rect_clip_t((-1.0, 3.0), (1.0, 5.0), rect))

    def test_segment_intersection_t_covers_hits_and_misses(self) -> None:
        self.assertAlmostEqual(
            segment_intersection_t(
                (-1.0, 1.0),
                (3.0, 1.0),
                (0.0, 0.0),
                (0.0, 2.0),
            ),
            0.25,
        )
        self.assertIsNone(
            segment_intersection_t(
                (0.0, 0.0),
                (1.0, 0.0),
                (0.0, 1.0),
                (1.0, 1.0),
            )
        )

    def test_ray_rect_exit_distance_handles_inside_outside_and_zero_direction(
        self,
    ) -> None:
        rect = (-2.0, -1.0, 2.0, 1.0)

        self.assertAlmostEqual(
            ray_rect_exit_distance((0.0, 0.0), (1.0, 0.0), rect),
            2.0,
        )
        self.assertAlmostEqual(
            ray_rect_exit_distance((0.0, 0.0), (0.0, -1.0), rect),
            1.0,
        )
        self.assertIsNone(ray_rect_exit_distance((3.0, 0.0), (0.0, 1.0), rect))
        self.assertIsNone(ray_rect_exit_distance((-3.0, 3.0), (1.0, 1.0), rect))
        self.assertIsNone(ray_rect_exit_distance((3.0, 0.0), (1.0, 0.0), rect))
        self.assertTrue(
            math.isinf(ray_rect_exit_distance((0.0, 0.0), (0.0, 0.0), rect))
        )

    def test_glyph_hull_closes_gaps_and_discards_duplicate_interior_points(self):
        points = [(0, 0), (4, 0), (4, 2), (0, 2), (1, 1), (2, 1), (4, 0)]
        self.assertEqual(glyph_convex_hull(points), [(0, 0), (4, 0), (4, 2), (0, 2)])
        self.assertEqual(glyph_convex_hull([]), [])
        self.assertEqual(glyph_convex_hull([(1, 1), (1, 1)]), [])

    def test_glyph_contours_include_the_whole_parallel_band(self):
        contour = ((2, 1), (4, 1), (4, 2), (2, 2), (2, 1))
        self.assertIsNone(glyph_contour_clip_t((0, 0), (10, 0), [contour]))
        # Neither edge crosses the ink: the full band still clears it.
        self.assertEqual(
            glyph_contour_clip_t((0, 0), (10, 0), [contour], ((0, -3), (0, 3))),
            (0.2, 0.4),
        )
        self.assertEqual(
            glyph_contour_clip_t((0, 0), (10, 0), [contour], ((-1, -3), (2, 3))),
            (0.0, 0.5),
        )

    def test_glyph_contours_keep_outermost_crossings_and_containment(self):
        left = ((2, -1), (4, -1), (4, 1), (2, 1), (2, -1))
        right = tuple((x + 4, y) for x, y in left)
        self.assertEqual(
            glyph_contour_clip_t((0, 0), (10, 0), [left, right]), (0.2, 0.8)
        )
        self.assertEqual(
            glyph_contour_clip_t((10, 0), (0, 0), [left, right]), (0.2, 0.8)
        )
        self.assertEqual(
            glyph_contour_clip_t((3, 0), (10, 0), [left], start_inside=True),
            (0.0, 1 / 7),
        )
        self.assertEqual(
            glyph_contour_clip_t(
                (3, 0), (3.5, 0), [left], start_inside=True, end_inside=True
            ),
            (0.0, 1.0),
        )
        self.assertIsNone(glyph_contour_clip_t((0, 0), (0, 0), [left]))
        self.assertIsNone(
            glyph_contour_clip_t(
                (3, 0), (3, 0), [left], start_inside=True, end_inside=True
            )
        )

    def test_glyph_math_executes_without_qt_or_site_packages(self):
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                "-c",
                (
                    "import sys; sys.path.insert(0, sys.argv[1]); "
                    "from chemvas.ui.canvas.canvas_geometry_logic import glyph_convex_hull, glyph_contour_clip_t; "
                    "hull = glyph_convex_hull([(2,-1),(4,-1),(4,1),(2,1),(3,0)]); "
                    "assert glyph_contour_clip_t((0,0),(10,0),[hull+[hull[0]]]) == (.2,.4); "
                    "assert not any(n.split('.')[0] == 'PyQt6' for n in sys.modules)"
                ),
                str(Path(__file__).resolve().parents[1] / "app"),
            ],
            timeout=CHILD_TIMEOUT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
