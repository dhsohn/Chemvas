from __future__ import annotations

from typing import TYPE_CHECKING

from chemvas.shell.palette import PALETTE

if TYPE_CHECKING:
    from PyQt6.QtGui import QPainter

# Ring template previews by their TEMPLATE_ENTRY_SPECS label.
TEMPLATE_ICON_NAMES: dict[str, str] = {
    "Benzene": "template_benzene",
    "Cyclopropane": "template_ring3",
    "Cyclobutane": "template_ring4",
    "Cyclopentane": "template_ring5",
    "Cyclohexane": "template_ring6",
    "Cyclohexane (Chair)": "template_chair",
    "Cyclohexane (Chair, flipped)": "template_chair_flip",
    "Cycloheptane": "template_ring7",
    "Cyclooctane": "template_ring8",
}
TEMPLATE_FALLBACK_ICON = "template_ring6"

DESIGN_ICON_NAMES: dict[str, str] = {
    "icon_select": "pointer",
    "icon_bond": "bond",
    "icon_bond_bold": "bond_bold",
    "icon_mark": "atom_orbit",
    "icon_mark_plus": "plus",
    "icon_mark_minus": "minus",
    "icon_mark_circled_plus": "circled_plus",
    "icon_mark_circled_minus": "circled_minus",
    "icon_mark_radical": "radical",
    "icon_text": "atom",
    "icon_note": "note",
    "icon_text_bold": "text_bold",
    "icon_text_italic": "text_italic",
    "icon_text_superscript": "text_superscript",
    "icon_text_subscript": "text_subscript",
    "icon_text_formula": "text_formula",
    "icon_text_size_increase": "text_size_increase",
    "icon_text_size_decrease": "text_size_decrease",
    "icon_align_left": "align_left",
    "icon_align_center": "align_center",
    "icon_align_right": "align_right",
    "icon_ring": "benzene",
    "icon_ring_fill": "ring_fill",
    "icon_eraser": "eraser",
    "icon_bond_double": "bond_double",
    "icon_bond_triple": "bond_triple",
    "icon_bond_wedge": "wedge",
    "icon_bond_hash": "hash",
    "icon_bond_dotted": "bond_dotted",
    "icon_bond_wavy": "bond_wavy",
    "icon_arrow_width": "arrow_width",
    "icon_arrow_head_scale": "arrow_head_scale",
    "icon_flip_h": "flip_h",
    "icon_flip_v": "flip_v",
    "icon_rotate": "rotate",
    "icon_arrow": "arrow",
    "icon_ts_bracket": "bracket",
    "icon_orbital": "orbital",
    "icon_shape": "shape",
    "icon_line": "line",
    "icon_color": "color",
    "icon_perspective": "perspective",
}

_ICON_COLOR = PALETTE["icon"]

# One drawing language for every glyph: a 24-unit box, a 1.8-unit round-capped
# stroke, no filled silhouettes except a dot or a tint that carries meaning, and
# the figure reaching the 3..21 band so it reads at the 20 px toolbar size.
_SVG_BY_NAME: dict[str, str] = {
    "bond": '<line x1="4" y1="19" x2="20" y2="5"/>',
    "bond_double": '<line x1="4" y1="15" x2="18" y2="5"/><line x1="6" y1="19" x2="20" y2="9"/>',
    "bond_triple": (
        '<line x1="3" y1="14" x2="17" y2="4"/>'
        '<line x1="5" y1="17" x2="19" y2="7"/>'
        '<line x1="7" y1="20" x2="21" y2="10"/>'
    ),
    "wedge": '<path d="M5 18 L18 5 L20 8 Z"/>',
    "hash": (
        '<g stroke-width="1.6">'
        '<line x1="4.6" y1="17.8" x2="5.4" y2="18.9"/>'
        '<line x1="7.6" y1="14.8" x2="9.2" y2="17"/>'
        '<line x1="10.6" y1="11.8" x2="13" y2="15.1"/>'
        '<line x1="13.6" y1="8.8" x2="16.8" y2="13.2"/>'
        '<line x1="16.6" y1="5.8" x2="20.6" y2="11.3"/>'
        "</g>"
    ),
    # The ring tool draws what the canvas draws: a hexagon with the three inner
    # double-bond lines, so the icon and the benzene it places look alike.
    "benzene": (
        '<polygon points="12,2.5 20.2,7.25 20.2,16.75 12,21.5 3.8,16.75 3.8,7.25"/>'
        '<line x1="12" y1="5.6" x2="17.5" y2="8.8"/>'
        '<line x1="17.5" y1="15.2" x2="12" y2="18.4"/>'
        '<line x1="6.5" y1="15.2" x2="6.5" y2="8.8"/>'
    ),
    "arrow": '<line x1="3" y1="12" x2="20" y2="12"/><polyline points="15,7 20.5,12 15,17"/>',
    "bracket": '<path d="M9 4 H6 V20 H9"/><path d="M15 4 H18 V20 H15"/>',
    # A p orbital stood upright: two lobes that meet at the nucleus, the
    # shape the orbital tool draws, rather than a figure eight.
    "orbital": (
        '<path d="M12 12 C5.5 11 5.5 3 12 3 C18.5 3 18.5 11 12 12"/>'
        '<path d="M12 12 C5.5 13 5.5 21 12 21 C18.5 21 18.5 13 12 12"/>'
    ),
    # The element-label tool is a capital A: the symbol the tool types.
    "atom": '<path d="M4.5 20 L12 4 L19.5 20"/><path d="M7.4 14 H16.6"/>',
    # The free-text tool is an upright T.
    "note": '<path d="M5 5 H19"/><path d="M12 5 V20"/>',
    "text_bold": '<path d="M8 5.2 V18.8 M8 5.2 H12.6 C16.8 5.2 16.8 11.6 12.6 11.6 H8 M8 11.6 H13.4 C18 11.6 18 18.8 13.4 18.8 H8" stroke-width="2.9"/>',
    "text_italic": '<path d="M10 5 H17 M7 19 H14 M14.5 5 L9.5 19"/>',
    "text_superscript": '<path d="M5 16.5 11 10 M5 10 11 16.5"/><path d="M14 8.4 C14 6.6 18.6 6.6 18.6 8.9 C18.6 10.8 14 11.1 14 12.6 H18.8"/>',
    "text_subscript": '<path d="M5 7.5 11 14 M5 14 11 7.5"/><path d="M14 13.4 C14 11.6 18.6 11.6 18.6 13.9 C18.6 15.8 14 16.1 14 17.6 H18.8"/>',
    # H with a subscript 2, the start of a formula.
    "text_formula": '<path d="M4 5 V16 M12 5 V16 M4 10.5 H12"/><path d="M15 15.4 C15 13.6 19.6 13.6 19.6 15.9 C19.6 17.8 15 18.1 15 19.6 H19.8"/>',
    "text_size_increase": '<path d="M3.5 18 7.5 7 11.5 18 M4.8 14.5 H10.2 M16.5 18 V8.5 M13.5 11.5 16.5 8.5 19.5 11.5"/>',
    "text_size_decrease": '<path d="M4.5 18 8 8.5 11.5 18 M5.6 15 H10.4 M16.5 8.5 V18 M13.5 15 16.5 18 19.5 15"/>',
    # Object alignment: an edge line and two boxes brought to it.
    "align_objects_left": '<path d="M4 3v18"/><rect x="7" y="6" width="13" height="5" rx="1"/><rect x="7" y="13" width="8" height="5" rx="1"/>',
    "align_objects_center": '<path d="M12 3v18"/><rect x="5.5" y="6" width="13" height="5" rx="1"/><rect x="8" y="13" width="8" height="5" rx="1"/>',
    "align_objects_right": '<path d="M20 3v18"/><rect x="4" y="6" width="13" height="5" rx="1"/><rect x="9" y="13" width="8" height="5" rx="1"/>',
    "align_objects_top": '<path d="M3 4h18"/><rect x="6" y="7" width="5" height="13" rx="1"/><rect x="13" y="7" width="5" height="8" rx="1"/>',
    "align_objects_middle": '<path d="M3 12h18"/><rect x="6" y="5.5" width="5" height="13" rx="1"/><rect x="13" y="8" width="5" height="8" rx="1"/>',
    "align_objects_bottom": '<path d="M3 20h18"/><rect x="6" y="4" width="5" height="13" rx="1"/><rect x="13" y="9" width="5" height="8" rx="1"/>',
    # Distribution: two bounds and the boxes spaced evenly between them.
    "distribute_horizontal": '<path d="M3 4v16 M21 4v16"/><rect x="7" y="8" width="3.6" height="8" rx="0.8"/><rect x="13.4" y="8" width="3.6" height="8" rx="0.8"/>',
    "distribute_vertical": '<path d="M4 3h16 M4 21h16"/><rect x="8" y="7" width="8" height="3.6" rx="0.8"/><rect x="8" y="13.4" width="8" height="3.6" rx="0.8"/>',
    "align_left": '<path d="M4 6 H20 M4 11 H14 M4 16 H18 M4 21 H12"/>',
    "align_center": '<path d="M4 6 H20 M7 11 H17 M5 16 H19 M8 21 H16"/>',
    "align_right": '<path d="M4 6 H20 M10 11 H20 M6 16 H20 M12 21 H20"/>',
    # Charge and radical marks: a plus over a minus, read as one glyph.
    "atom_orbit": '<path d="M12 3.5 V13"/><path d="M7.25 8.25 H16.75"/><path d="M7.25 19 H16.75"/>',
    "flip_h": (
        '<path d="m3 7 5 5-5 5V7"/><path d="m21 7-5 5 5 5V7"/>'
        '<path d="M12 20v2"/><path d="M12 14v2"/><path d="M12 8v2"/><path d="M12 2v2"/>'
    ),
    "flip_v": (
        '<path d="m17 3-5 5-5-5h10"/><path d="m17 21-5-5-5 5h10"/>'
        '<path d="M4 12H2"/><path d="M10 12H8"/><path d="M16 12h-2"/><path d="M22 12h-2"/>'
    ),
    "rotate": (
        '<path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"/>'
        '<path d="M21 3v5h-5"/>'
    ),
    "perspective": (
        '<path d="m15.194 13.707 3.814 1.86-1.86 3.814"/>'
        '<path d="M16.47214 7.52786 A 5 10 0 1 0 13 21.79796"/>'
        '<path d="M21.79796 11 A 10 5 0 1 0 19 15.57071"/>'
    ),
    "color": (
        '<path d="M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z"/>'
        '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/>'
        '<circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/>'
        '<circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/>'
        '<circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/>'
    ),
    "eraser": (
        '<path d="m7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6'
        'c1 1 1 2.5 0 3.4L13 21"/>'
        '<path d="M22 21H7"/><path d="m5 11 9 9"/>'
    ),
    "pointer": '<path d="M5.5 3.5 19 11.6 12.7 13.3 9.3 19.2 Z"/>',
    "plus": '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
    "minus": '<line x1="5" y1="12" x2="19" y2="12"/>',
    "radical": '<circle cx="12" cy="12" r="3.2" fill="currentColor" stroke="none"/>',
    "circled_plus": '<circle cx="12" cy="12" r="9"/><path d="M12 7.2v9.6"/><path d="M7.2 12h9.6"/>',
    "circled_minus": '<circle cx="12" cy="12" r="9"/><path d="M7.2 12h9.6"/>',
    # The ring-fill tool is the ring tool's hexagon with its interior tinted.
    # The tint is a step deeper than the checked-button pill (#d6ece7) so the
    # fill still shows while the tool is the active one.
    "ring_fill": (
        '<polygon points="12,2.5 20.2,7.25 20.2,16.75 12,21.5 3.8,16.75 3.8,7.25" '
        'fill="#9fd4c9"/>'
    ),
    "bond_bold": '<line x1="5" y1="17" x2="19" y2="7" stroke-width="3.6"/>',
    "bond_dotted": '<line x1="5" y1="17" x2="19" y2="7" stroke-dasharray="0.1 3.4"/>',
    # The wavy (unknown stereo) bond lies on the plain bond's diagonal, so it
    # reads as a bond rather than as the Line tool's horizontal wavy stroke.
    "bond_wavy": (
        '<path transform="rotate(-41 12 12)" d="M1.5 12 C3.25 8.5 5 8.5 6.75 12 '
        'S10.25 15.5 12 12 S15.5 8.5 17.25 12 S20.75 15.5 22.5 12"/>'
    ),
    # --- Arrow previews ---
    "arrow_reaction": '<line x1="0" y1="12" x2="24" y2="12"/><line x1="19.92" y1="13.9" x2="24" y2="12"/><line x1="19.92" y1="10.1" x2="24" y2="12"/>',
    # Equilibrium keeps one barb per line, on the outside of the pair, so the
    # icon matches the harpoon arrow the canvas draws.
    "arrow_equilibrium": '<line x1="0" y1="10" x2="24" y2="10"/><line x1="19.92" y1="8.1" x2="24" y2="10"/><line x1="24" y1="14" x2="0" y2="14"/><line x1="4.08" y1="15.9" x2="0" y2="14"/>',
    "arrow_equilibrium_forward": '<line x1="0" y1="10" x2="24" y2="10"/><line x1="19.92" y1="8.1" x2="24" y2="10"/><line x1="18" y1="14" x2="6" y2="14"/><line x1="10.08" y1="15.9" x2="6" y2="14"/>',
    "arrow_equilibrium_reverse": '<line x1="6" y1="10" x2="18" y2="10"/><line x1="13.92" y1="8.1" x2="18" y2="10"/><line x1="24" y1="14" x2="0" y2="14"/><line x1="4.08" y1="15.9" x2="0" y2="14"/>',
    "arrow_resonance": '<line x1="0" y1="12" x2="24" y2="12"/><line x1="19.92" y1="13.9" x2="24" y2="12"/><line x1="19.92" y1="10.1" x2="24" y2="12"/><line x1="4.08" y1="10.1" x2="0" y2="12"/><line x1="4.08" y1="13.9" x2="0" y2="12"/>',
    "arrow_curved_single": '<path d="M1 19 Q12 0 23 12"/><line x1="18.7" y1="10.66" x2="23" y2="12"/><line x1="21.26" y1="7.85" x2="23" y2="12"/>',
    "arrow_curved_double": '<path d="M1 19 Q12 0 23 12"/><line x1="18.7" y1="10.66" x2="23" y2="12"/><line x1="21.26" y1="7.85" x2="23" y2="12"/><line x1="1.62" y1="14.54" x2="1" y2="19"/><line x1="4.81" y1="16.61" x2="1" y2="19"/>',
    "arrow_arc_90_left": '<path d="M4 20 A16 16 0 0 1 20 4"/><line x1="15.6" y1="4.6" x2="20" y2="4"/><line x1="19.4" y1="8.4" x2="20" y2="4"/>',
    "arrow_arc_180_left": '<path d="M3 17 A9 9 0 0 1 21 17"/><line x1="17.4" y1="13.2" x2="21" y2="17"/><line x1="22.6" y1="12.4" x2="21" y2="17"/>',
    "arrow_arc_270_left": '<path d="M13 21 A8.5 8.5 0 1 1 21 13"/><line x1="17.2" y1="10.4" x2="21" y2="13"/><line x1="16.8" y1="15.2" x2="21" y2="13"/>',
    "arrow_inhibit": '<line x1="0" y1="12" x2="23" y2="12"/><line x1="23" y1="5" x2="23" y2="19"/>',
    "arrow_dotted": '<line x1="0" y1="12" x2="24" y2="12" stroke-dasharray="3 3"/><line x1="19.92" y1="13.9" x2="24" y2="12"/><line x1="19.92" y1="10.1" x2="24" y2="12"/>',
    # --- Arrow controls ---
    "arrow_width": '<line x1="3" y1="7" x2="21" y2="7" stroke="#8c8c87" stroke-width="1.2"/><line x1="3" y1="16" x2="21" y2="16" stroke-width="2.4"/>',
    "arrow_head_scale": '<line x1="2" y1="12" x2="13" y2="12"/><path d="M12 6 L21 12 L12 18 Z" fill="currentColor"/>',
    # --- Orbital previews: the outlines the orbital tool draws ---
    "orbital_s": '<path d="M18.5 12 C18.5 15.59 15.59 18.5 12 18.5 C8.41 18.5 5.5 15.59 5.5 12 C5.5 8.41 8.41 5.5 12 5.5 C15.59 5.5 18.5 8.41 18.5 12 Z"/>',
    "orbital_p": '<path d="M12 12 C10.12 13.71 8.11 15.43 5.73 15.43 C3.78 15.43 2.2 13.89 2.2 12 C2.2 10.11 3.78 8.57 5.73 8.57 C8.11 8.57 10.12 10.29 12 12 Z"/><path d="M12 12 C13.88 10.29 15.89 8.57 18.27 8.57 C20.22 8.57 21.8 10.11 21.8 12 C21.8 13.89 20.22 15.43 18.27 15.43 C15.89 15.43 13.88 13.71 12 12 Z"/>',
    "orbital_sp": '<path d="M15.3 12 C12.81 13.89 10.16 15.78 7.01 15.78 C4.43 15.78 2.34 14.09 2.34 12 C2.34 9.91 4.43 8.22 7.01 8.22 C10.16 8.22 12.81 10.11 15.3 12 Z"/><path d="M15.3 12 C16.54 10.92 17.87 9.84 19.45 9.84 C20.74 9.84 21.78 10.81 21.78 12 C21.78 13.19 20.74 14.16 19.45 14.16 C17.87 14.16 16.54 13.08 15.3 12 Z"/>',
    "orbital_sp2": '<path d="M10 12 C11.92 10.65 13.96 9.3 16.39 9.3 C18.38 9.3 19.99 10.51 19.99 12 C19.99 13.49 18.38 14.7 16.39 14.7 C13.96 14.7 11.92 13.35 10 12 Z"/><path d="M10 12 C10.21 14.34 10.36 16.78 9.14 18.89 C8.15 20.61 6.3 21.4 5.01 20.65 C3.71 19.91 3.47 17.91 4.46 16.19 C5.68 14.08 7.87 12.99 10 12 Z"/><path d="M10 12 C7.87 11.01 5.68 9.92 4.46 7.81 C3.47 6.09 3.71 4.09 5 3.35 C6.3 2.6 8.15 3.39 9.14 5.11 C10.36 7.22 10.21 9.66 10 12 Z"/>',
    "orbital_sp3": '<path d="M12 11.6 C10.96 9.8 9.92 7.89 9.92 5.61 C9.92 3.75 10.85 2.24 12 2.24 C13.15 2.24 14.08 3.75 14.08 5.61 C14.08 7.89 13.04 9.8 12 11.6 Z"/><path d="M12 11.6 C10.81 13.3 9.51 15.05 7.45 16.02 C5.76 16.8 4 16.6 3.52 15.56 C3.03 14.51 4.01 13.03 5.69 12.25 C7.75 11.28 9.93 11.42 12 11.6 Z"/><path d="M12 11.6 C13.19 13.3 14.4 15.12 14.59 17.39 C14.76 19.24 13.96 20.82 12.82 20.92 C11.67 21.02 10.61 19.6 10.45 17.75 C10.25 15.48 11.12 13.48 12 11.6 Z"/><path d="M12 11.6 C14.04 11.24 16.2 10.92 18.34 11.69 C20.09 12.33 21.19 13.72 20.8 14.8 C20.4 15.88 18.67 16.24 16.92 15.6 C14.78 14.82 13.33 13.19 12 11.6 Z"/>',
    "orbital_d": '<path d="M12 12 C14.26 12.48 16.61 13.05 18.34 14.78 C19.76 16.2 20.11 18.14 19.13 19.13 C18.14 20.11 16.2 19.76 14.78 18.34 C13.05 16.61 12.48 14.26 12 12 Z"/><path d="M12 12 C11.52 14.26 10.95 16.61 9.22 18.34 C7.8 19.76 5.86 20.11 4.87 19.13 C3.89 18.14 4.24 16.2 5.66 14.78 C7.39 13.05 9.74 12.48 12 12 Z"/><path d="M12 12 C9.74 11.52 7.39 10.95 5.66 9.22 C4.24 7.8 3.89 5.86 4.87 4.87 C5.86 3.89 7.8 4.24 9.22 5.66 C10.95 7.39 11.52 9.74 12 12 Z"/><path d="M12 12 C12.48 9.74 13.05 7.39 14.78 5.66 C16.2 4.24 18.14 3.89 19.13 4.87 C20.11 5.86 19.76 7.8 18.34 9.22 C16.61 10.95 14.26 11.52 12 12 Z"/>',
    # Phase toggle: a p-orbital dumbbell read as one sign (both lobes hollow)
    # versus two signs (one lobe filled), echoing the +/- lobe colouring.
    "orbital_phase_off": '<path d="M12 12 C10.12 13.71 8.11 15.43 5.73 15.43 C3.78 15.43 2.2 13.89 2.2 12 C2.2 10.11 3.78 8.57 5.73 8.57 C8.11 8.57 10.12 10.29 12 12 Z"/><path d="M12 12 C13.88 10.29 15.89 8.57 18.27 8.57 C20.22 8.57 21.8 10.11 21.8 12 C21.8 13.89 20.22 15.43 18.27 15.43 C15.89 15.43 13.88 13.71 12 12 Z"/>',
    "orbital_phase_on": '<path d="M12 12 C10.12 13.71 8.11 15.43 5.73 15.43 C3.78 15.43 2.2 13.89 2.2 12 C2.2 10.11 3.78 8.57 5.73 8.57 C8.11 8.57 10.12 10.29 12 12 Z" fill="currentColor"/><path d="M12 12 C13.88 10.29 15.89 8.57 18.27 8.57 C20.22 8.57 21.8 10.11 21.8 12 C21.8 13.89 20.22 15.43 18.27 15.43 C15.89 15.43 13.88 13.71 12 12 Z"/>',
    # --- Shapes (decorative) ---
    # A drawn segment with its two ends, as the line tool leaves it on the
    # canvas; the dots tell it apart from the bond tool's bare stroke.
    "line": (
        '<line x1="5" y1="19" x2="19" y2="5"/>'
        '<circle cx="5" cy="19" r="1.9" fill="currentColor" stroke="none"/>'
        '<circle cx="19" cy="5" r="1.9" fill="currentColor" stroke="none"/>'
    ),
    "line_plain": '<line x1="3" y1="12" x2="21" y2="12"/>',
    "line_dashed": '<line x1="3" y1="12" x2="21" y2="12" stroke-dasharray="4 3"/>',
    "line_wavy": '<path d="M3 12 C4.5 8 6 8 7.5 12 S10.5 16 12 12 S15 8 16.5 12 S19.5 16 21 12"/>',
    "line_bold": '<line x1="3" y1="12" x2="21" y2="12" stroke-width="3.6"/>',
    "shape": '<rect x="3.5" y="8.5" width="11" height="11" rx="1"/><circle cx="15.5" cy="9" r="5.5"/>',
    "shape_circle": '<circle cx="12" cy="12" r="8"/>',
    "shape_ellipse": '<ellipse cx="12" cy="12" rx="9" ry="6"/>',
    "shape_rounded_rect": '<rect x="3.5" y="6" width="17" height="12" rx="3.5"/>',
    "shape_rect": '<rect x="3.5" y="6" width="17" height="12"/>',
    "stroke_solid": '<line x1="3" y1="12" x2="21" y2="12"/>',
    "stroke_dashed": '<line x1="3" y1="12" x2="21" y2="12" stroke-dasharray="4 3"/>',
    "stroke_dotted": '<line x1="3" y1="12" x2="21" y2="12" stroke-dasharray="0.1 3.4"/>',
    "stroke_none": '<line x1="3" y1="12" x2="21" y2="12" stroke-dasharray="0.1 3.4"/><line x1="19" y1="6" x2="5" y2="18"/>',
    # --- Template previews ---
    "template_benzene": '<polygon points="12.0,2.0 20.66,7.0 20.66,17.0 12.0,22.0 3.34,17.0 3.34,7.0"/><line x1="12.0" y1="4.2" x2="18.75" y2="8.1"/><line x1="18.75" y1="15.9" x2="12.0" y2="19.8"/><line x1="5.25" y1="15.9" x2="5.25" y2="8.1"/>',
    "template_ring3": '<polygon points="12.0,2.0 20.66,17.0 3.34,17.0"/>',
    "template_ring4": '<polygon points="12.0,2.0 22.0,12.0 12.0,22.0 2.0,12.0"/>',
    "template_ring5": '<polygon points="12.0,2.0 21.51,8.91 17.88,20.09 6.12,20.09 2.49,8.91"/>',
    "template_ring6": '<polygon points="12.0,2.0 20.66,7.0 20.66,17.0 12.0,22.0 3.34,17.0 3.34,7.0"/>',
    "template_ring7": '<polygon points="12.0,2.0 19.82,5.77 21.75,14.23 16.34,21.01 7.66,21.01 2.25,14.23 4.18,5.77"/>',
    "template_ring8": '<polygon points="12.0,2.0 19.07,4.93 22.0,12.0 19.07,19.07 12.0,22.0 4.93,19.07 2.0,12.0 4.93,4.93"/>',
    "template_chair": '<polygon points="0.04,19.08 3.97,9.35 14.46,9.35 23.96,4.92 20.03,14.65 9.54,14.65"/>',
    "template_chair_flip": '<polygon points="23.96,19.08 20.03,9.35 9.54,9.35 0.04,4.92 3.97,14.65 14.46,14.65"/>',
    # --- Bracket previews ---
    "bracket_square_pair": '<path d="M7.2 3 H3.4 V21 H7.2 M16.8 3 H20.6 V21 H16.8"/>',
    "bracket_parentheses_pair": '<path d="M7.2 3 C4.54 5.23 3 8.53 3 12 C3 15.47 4.54 18.77 7.2 21 M16.8 3 C19.46 5.23 21 8.53 21 12 C21 15.47 19.46 18.77 16.8 21"/>',
    "bracket_braces_pair": '<path d="M8 3 C6.34 3 5 5.01 5 7.5 L5 7.5 C5 9.99 3.66 11.1 2 12 C3.66 12.9 5 14.01 5 16.5 L5 16.5 C5 18.99 6.34 21 8 21 M16 3 C17.66 3 19 5.01 19 7.5 L19 7.5 C19 9.99 20.34 11.1 22 12 C20.34 12.9 19 14.01 19 16.5 L19 16.5 C19 18.99 17.66 21 16 21"/>',
    "bracket_square_left": '<path d="M13.9 3 H10.1 V21 H13.9"/>',
    "bracket_parenthesis_left": '<path d="M14.1 3 C11.44 5.23 9.9 8.53 9.9 12 C9.9 15.47 11.44 18.77 14.1 21"/>',
    "bracket_brace_left": '<path d="M15 3 C13.34 3 12 5.01 12 7.5 L12 7.5 C12 9.99 10.66 11.1 9 12 C10.66 12.9 12 14.01 12 16.5 L12 16.5 C12 18.99 13.34 21 15 21"/>',
    "bracket_dagger": '<line x1="12" y1="4" x2="12" y2="20"/><line x1="8" y1="8.5" x2="16" y2="8.5"/>',
    "bracket_double_dagger": '<line x1="12" y1="4" x2="12" y2="20"/><line x1="8" y1="7.5" x2="16" y2="7.5"/><line x1="8" y1="16.5" x2="16" y2="16.5"/>',
}


def design_icon_svg(name: str, color: str = "currentColor") -> str:
    fill = "currentColor" if name == "wedge" else "none"
    width = "1.6" if name == "hash" else "1.8"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="{fill}" stroke="currentColor" stroke-width="{width}" '
        f'stroke-linecap="round" stroke-linejoin="round" color="{color}">'
        f"{_SVG_BY_NAME[name]}</svg>"
    )


def has_design_icon(name: str) -> bool:
    return name in _SVG_BY_NAME


def draw_design_icon(
    painter: QPainter, name: str, *, color: str | None = None, size: float = 30.0
) -> None:
    from PyQt6.QtCore import QByteArray, QRectF
    from PyQt6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(
        QByteArray(design_icon_svg(name, color or _ICON_COLOR).encode("utf-8"))
    )
    # Render the 24-unit viewBox into the central 90% of the target size: the
    # glyphs already keep their own margin inside the box, so a 5% pad is
    # enough to stop round caps clipping while the figure fills the button.
    pad = size * 0.05
    renderer.render(painter, QRectF(pad, pad, size * 0.9, size * 0.9))


__all__ = [
    "DESIGN_ICON_NAMES",
    "TEMPLATE_FALLBACK_ICON",
    "TEMPLATE_ICON_NAMES",
    "design_icon_svg",
    "draw_design_icon",
    "has_design_icon",
]
