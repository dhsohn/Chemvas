"""Geometry and ownership checks for editable route arrows."""

import unittest
from itertools import pairwise

from examples.route_connectors import connectors


def point(segment, key):
    x, y, z = map(float, segment[key].split())
    assert z == 0
    return x, y


def heads(groups):
    return [s for group in groups for s in group if s.get("ArrowheadHead") == "Full"]


class RouteConnectorsTest(unittest.TestCase):
    def test_tangency_and_style_in_both_directions(self):
        for sign in (-1, 1):
            start, end = (0, 0), (100, sign * 60)
            (group,) = connectors([(start, end)], 20)
            self.assertEqual(len(group), 5)
            self.assertEqual(heads([group]), [group[-1]])
            self.assertEqual(point(group[0], "Tail3D"), start)
            self.assertEqual(point(group[-1], "Head3D"), end)
            for first, second in pairwise(group):
                self.assertEqual(point(first, "Head3D"), point(second, "Tail3D"))
            for s in group:
                self.assertFalse({"id", "Z", "color"}.intersection(s))
                self.assertTrue(all(isinstance(value, str) for value in s.values()))
                self.assertEqual(s["LineType"], "Bold")
                self.assertAlmostEqual(float(s["LineWidth"]), 0.5)
                self.assertAlmostEqual(float(s["BoldWidth"]), 1.2)
            self.assertEqual(group[-1]["ArrowheadType"], "Solid")
            self.assertEqual(group[-1]["HeadSize"], "2000")
            self.assertEqual(group[-1]["ArrowheadWidth"], "500")
            self.assertEqual(group[-1]["ArrowheadCenterSize"], "1750")
            for index, sweep in [(1, -sign * 90), (3, sign * 90)]:
                arc = group[index]
                self.assertEqual(int(arc["AngularSize"]), sweep)
                cx, cy = point(arc, "Center3D")
                self.assertEqual(point(arc, "MajorAxisEnd3D"), (cx + 13, cy))
                self.assertEqual(point(arc, "MinorAxisEnd3D"), (cx, cy - 13))
                tx, ty = point(arc, "Tail3D")
                hx, hy = point(arc, "Head3D")
                self.assertEqual(
                    (tx - cx, ty - cy), (0, -sign * 13) if index == 1 else (-13, 0)
                )
                self.assertEqual(
                    (hx - cx, hy - cy), (13, 0) if index == 1 else (0, sign * 13)
                )

    def test_asymmetric_fork_and_join_share_tangents(self):
        fork = [((0, 0), (80, -8)), ((0, 0), (110, 60))]
        first, second = connectors(fork, 20)
        self.assertEqual((len(first), len(second)), (5, 4))
        self.assertEqual(point(first[0], "Head3D"), point(second[0], "Tail3D"))
        self.assertEqual(len(heads([first, second])), 2)
        join = [((0, -50), (100, 0)), ((20, 10), (100, 0))]
        first, second = connectors(join, 20)
        self.assertEqual((len(first), len(second)), (5, 4))
        self.assertEqual(point(first[-1], "Tail3D"), point(second[-1], "Head3D"))
        self.assertEqual(heads([first, second]), [first[-1]])

    def test_spine_is_uninterrupted_even_when_listed_last(self):
        spine = ((10, 0), (50, 0))
        for branch, count in [(((10, 0), (120, 60)), 2), (((-40, 60), (50, 0)), 1)]:
            groups = connectors([branch, spine, spine], 20)
            self.assertEqual(list(map(len, groups)), [4, 1, 0])
            self.assertEqual(len(heads(groups)), count)
            shaft = groups[1][0]
            self.assertEqual((point(shaft, "Tail3D"), point(shaft, "Head3D")), spine)
            arc, key = (
                (groups[0][0], "Tail3D") if count == 2 else (groups[0][-1], "Head3D")
            )
            x, y = point(arc, key)
            self.assertEqual(y, 0)
            self.assertTrue(10 < x < 40)

    def test_tight_space_reserves_head_and_positive_stem(self):
        (group,) = connectors([((0, 0), (12, 3))], 20)
        self.assertGreater(point(group[0], "Head3D")[0], 0)
        self.assertLess(point(group[-1], "Tail3D")[0], 2)
        self.assertLess(point(group[2], "Tail3D")[1], point(group[2], "Head3D")[1])

    def test_invalid_or_ambiguous_ports(self):
        self.assertEqual(connectors([], 20), [])
        for ports in [
            [((0, 0), (50, 10)), ((0, 0), (70, 20))],
            [((0, 10), (50, 0)), ((5, 20), (50, 0))],
            [((0, 0), (50, 10)), ((0, 0), (50, -10)), ((5, 20), (50, 10))],
            [((20, 0), (10, 0))],
            [((0, 0), (float("inf"), 10))],
        ]:
            with self.assertRaises(ValueError):
                connectors(ports, 20)
        for bond in (0, -1, float("nan")):
            with self.assertRaises(ValueError):
                connectors([], bond)
