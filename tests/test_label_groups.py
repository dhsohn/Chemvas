"""Labels read correctly on both sides of the structure they belong to."""

import pytest

from chemvas.domain.document import Atom, Bond, MoleculeModel
from chemvas.features.annotations import atom_label_presentation
from chemvas.features.annotations.label_groups import attachment_at_end

# (as typed at the right of its structure, as shown at the left, bonded glyph)
FACING = [
    ("CN", "NC", "C"),
    ("CHO", "OHC", "C"),
    ("CO2H", "HO2C", "C"),
    ("CO2Et", "EtO2C", "C"),
    ("CO2tBu", "tBuO2C", "C"),
    ("COCl", "ClOC", "C"),
    ("CONH2", "H2NOC", "C"),
    ("CH2OH", "HOH2C", "C"),
    ("NCO", "OCN", "N"),
    ("NHBoc", "BocHN", "N"),
    ("NHTs", "TsHN", "N"),
    ("NEt2", "Et2N", "N"),
    ("N(CH3)2", "(H3C)2N", "N"),
    ("N(iPr)2", "(iPr)2N", "N"),
    ("NiPr2", "iPr2N", "N"),
    ("OTBS", "TBSO", "O"),
    ("OTBDPS", "TBDPSO", "O"),
    ("OMOM", "MOMO", "O"),
    ("OBn", "BnO", "O"),
    ("OPh", "PhO", "O"),
    ("OtBu", "tBuO", "O"),
    ("Ot-Bu", "t-BuO", "O"),
    ("OCH2Ph", "PhH2CO", "O"),
    ("OSiMe3", "Me3SiO", "O"),
    ("B(OH)2", "(HO)2B", "B"),
    ("Bpin", "pinB", "B"),
    ("P(O)(OEt)2", "(EtO)2(O)P", "P"),
    ("PtBu2", "tBu2P", "P"),
    ("StBu", "tBuS", "S"),
    ("SO2NH2", "H2NO2S", "S"),
    ("SnBu3", "Bu3Sn", "Sn"),
    ("CO2Na", "NaO2C", "C"),
    ("OLi", "LiO", "O"),
    ("NHBn", "BnHN", "N"),
    ("CH2OH", "HOH2C", "C"),
    ("CHPh2", "Ph2HC", "C"),
    ("CT3", "T3C", "C"),
    ("NiPrCl", "ClPrNi", "Ni"),
    ("PtBuCl", "ClBuPt", "Pt"),
    ("NCMe", "MeCN", "N"),
    ("CH2CN", "NCH2C", "C"),
    ("OCH2CN", "NCH2CO", "O"),
    ("CH2CHO", "OHCH2C", "C"),
    ("CH2N3", "N3H2C", "C"),
    ("C6H5", "H5C6", "C"),
    ("C₆H₅", "H₅C₆", "C"),
    ("C6F5", "F5C6", "C"),
    ("C2H5", "H5C2", "C"),
    ("C10H21", "H21C10", "C"),
    ("O2CMe", "MeCO2", "O"),
]


def _label(text: str, neighbor_dx: float):
    model = MoleculeModel(
        atoms={0: Atom("C", neighbor_dx, 10.0), 1: Atom(text, 0.0, 0.0)},
        bonds=[Bond(0, 1, 1)],
    )
    return atom_label_presentation(model, 1, text)[:3]


@pytest.mark.parametrize(("typed", "turned", "glyph"), FACING)
def test_group_faces_its_bond_from_either_side(typed, turned, glyph):
    assert _label(typed, -17.0) == (typed, glyph, False)
    assert _label(typed, 17.0) == (turned, glyph, True)


@pytest.mark.parametrize(
    ("typed", "turned", "glyph"),
    # "NC" alone may be an isocyanide and "OCN" a cyanate, and nobody types a
    # cyanomethyl group fully backwards.
    [row for row in FACING if row[1] not in {"NC", "OCN", "NCH2C", "NCH2CO"}],
)
def test_group_typed_for_the_left_turns_on_the_right(typed, turned, glyph):
    assert _label(turned, 17.0) == (turned, glyph, True)
    assert _label(turned, -17.0) == (typed, glyph, False)


@pytest.mark.parametrize(
    ("typed", "right", "left", "glyph"),
    [
        ("HOCH2", "CH2OH", "HOH2C", "C"),
        ("HOCH₂", "CH₂OH", "HOH₂C", "C"),
        ("CF3CH2", "CH2CF3", "F3CH2C", "C"),
        ("PhCH2CH2", "CH2CH2Ph", "PhH2CH2C", "C"),
        ("H2NCH2CH2", "CH2CH2NH2", "H2NH2CH2C", "C"),
        ("NCCH2", "CH2CN", "NCH2C", "C"),
        ("OHCCH2", "CH2CHO", "OHCH2C", "C"),
        ("O2NCH2", "CH2NO2", "O2NH2C", "C"),
        ("EtO2CCH2", "CH2CO2Et", "EtO2CH2C", "C"),
        ("BnNHCH2", "CH2NHBn", "BnHNH2C", "C"),
        ("BnNH", "NHBn", "BnHN", "N"),
        ("Ph2CH", "CHPh2", "Ph2HC", "C"),
        ("MeCO", "COMe", "MeOC", "C"),
        ("PhC(O)", "C(O)Ph", "Ph(O)C", "C"),
        ("PhSO2", "SO2Ph", "PhO2S", "S"),
        ("CF3SO2", "SO2CF3", "F3CO2S", "S"),
        ("BocNHCH2", "CH2NHBoc", "BocHNH2C", "C"),
        ("CH3CH(OH)CH2", "CH2CH(OH)CH3", "H3C(HO)HCH2C", "C"),
        ("HCONH", "NHCHO", "OHCHN", "N"),
        ("(OC)5Mn", "Mn(CO)5", "(OC)5Mn", "Mn"),
        ("(EtO)2P(O)", "P(O)(OEt)2", "(EtO)2(O)P", "P"),
    ],
)
def test_group_typed_towards_its_bond_keeps_the_bonded_atom(typed, right, left, glyph):
    assert _label(typed, -17.0) == (right, glyph, False)
    assert _label(typed, 17.0) == (left, glyph, True)


@pytest.mark.parametrize(
    ("typed", "right", "glyph"),
    [
        ("CH3O", "OCH3", "O"),
        ("CF3O", "OCF3", "O"),
        ("F3CO", "OCF3", "O"),
        ("Ph3CO", "OCPh3", "O"),
        ("PhCH2O", "OCH2Ph", "O"),
        ("PhH2CO", "OCH2Ph", "O"),
        ("NCCH2O", "OCH2CN", "O"),
        ("MeCOO", "OCOMe", "O"),
        ("TolSO2O", "OSO2Tol", "O"),
        ("TolO2SO", "OSO2Tol", "O"),
        ("PhCH(CH3)O", "OCH(CH3)Ph", "O"),
        ("Me2CHO", "OCHMe2", "O"),
        ("(CH3)2CHO", "OCH(CH3)2", "O"),
        ("HCOO", "OCHO", "O"),
        ("(EtO)2P(O)O", "OP(O)(OEt)2", "O"),
    ],
)
def test_group_typed_with_its_bonded_atom_last_turns_unit_by_unit(typed, right, glyph):
    assert _label(typed, -17.0) == (right, glyph, False)
    assert _label(typed, 17.0) == (typed, glyph, True)


def test_repeated_group_meets_its_bond_at_the_bracket():
    for typed in ("(CH2)3OH", "HO(CH2)3"):
        assert _label(typed, -17.0) == ("(CH2)3OH", "(", False)
        assert _label(typed, 17.0)[0].startswith("HO(")


def test_long_chain_is_read_in_one_pass():
    # Each CH2 used to double the work, and a chain this long never finished.
    chain = "CH2" * 400
    assert _label("Ph" + chain, -17.0) == (chain + "Ph", "C", False)


@pytest.mark.parametrize(
    "text",
    [
        *("THF", "DMSO", "DMAP", "DBU", "DCC", "NFSI", "COD", "BOX", "TS"),
        *("IPr", "SIMes", "HOBt", "PhSH", "MeOH", "iPr2NEt"),
        *("NCS", "SCN", "HCO", "PhCHO", "CF3CH2OH"),
    ],
)
@pytest.mark.parametrize("neighbor_dx", [-17.0, 17.0])
def test_words_and_ambiguous_groups_keep_their_spelling(text, neighbor_dx):
    assert attachment_at_end(text) is None
    assert _label(text, neighbor_dx)[0] == text


@pytest.mark.parametrize("typed", ["N3", "Ph2", "NH4+", "[C6H5]"])
def test_label_without_a_known_bonded_end_has_no_anchor_on_a_counted_atom(typed):
    assert _label(typed, 17.0) == (typed, None, False)
