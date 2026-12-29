from __future__ import annotations

from chemvas.features.rendering import DotRow, dotted_bond_dot_centers


def test_dotted_bond_centers_handle_zero_length_and_trim_scaling() -> None:
    zero = dotted_bond_dot_centers(
        1.0,
        2.0,
        1.0,
        2.0,
        start_trim=0.0,
        end_trim=0.0,
        target_spacing=4.0,
    )
    assert zero == [(1.0, 2.0)]

    scaled = dotted_bond_dot_centers(
        0.0,
        0.0,
        10.0,
        0.0,
        start_trim=9.0,
        end_trim=9.0,
        target_spacing=4.0,
    )
    assert scaled
    assert all(0.0 < x < 10.0 for x, _y in scaled)


def test_dotted_bond_centers_place_multiple_dots_on_usable_segment() -> None:
    centers = dotted_bond_dot_centers(
        0.0,
        0.0,
        20.0,
        0.0,
        start_trim=2.0,
        end_trim=2.0,
        target_spacing=4.0,
    )

    assert len(centers) == 4
    xs = [x for x, _y in centers]
    assert xs == sorted(xs)
    assert min(xs) >= 2.0
    assert max(xs) <= 18.0
    assert all(y == 0.0 for _x, y in centers)


def test_dot_row_contacts_keep_gaps_and_exact_tangencies_clear() -> None:
    row = DotRow((0, 0), (4, 0), 5)
    assert row.touches((1, -1, 3, 1), 1)
    assert row.touches((17, -1, 19, 1), 1)
    assert not row.touches((3, -1, 5, 1), 1)
    assert not row.touches((0, 1, 20, 2), 1)
    assert DotRow((2, 0), (0, 0), 1).touches((1, -1, 3, 1), 1)
