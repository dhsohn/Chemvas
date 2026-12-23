# ADR 0092: Export verified group labels and wavy bonds to CDXML

- Status: Accepted
- Date: 2026-12-23

## Problem

[The CDXML export reference](../CDXML_EXPORT.md) listed three expanded group
labels (`Me`, `Ph`, `tBu`) and refused the other registered atom aliases. Its
supported bond list did not include the `wavy` bond style. The record does not
show why the set stopped there.

## Decision

[The exporter](../../app/chemvas/ui/export/export_cdxml.py) owns a table of
verified group graphs. A label in the table becomes a `Nickname` node with an
inner `<fragment>` and one `ExternalConnectionPoint`, as the three original
groups already did. The table now holds 20 labels: `Me`, `Et`, `Ph`, `tBu`,
`t-Bu`, `i-Pr`, `OH`, `NH2`, `SH`, `OMe`, `CF3`, `CO2Me`, `Boc`, `OAc`, `Ms`,
`OMs`, `Tf`, `OTf`, `OTs` and `PPh3`. `PPh3` carries its +1 charge on the inner
phosphorus. Only `Me` and `tBu` label text may be re-read chemically.

The module checks every graph when it loads: the label must be a registered
alias, the graph connected, each atom's valence satisfied, and the hydrogen
count (when the alias defines one) and net charge equal to the alias
definition. `Ac`, `Ts` and `Ns` have no graph and keep refusing. `Ac` and `Ts`
are also element symbols, and `Ns` does not say where its nitro group sits.

A `wavy` bond with order exactly integer 1 exports as
`<b Order="1" Display="Wavy">` between its stored begin and end nodes. Other
orders are refused with the exact-integer rule that dotted and bold bonds use.
The `Lines` refusal for wavy page lines is unchanged.

## Verification and limits

[Export tests](../../tests/test_cdxml_export.py) check each group against a
hand-written expectation for its atoms, hydrogens, bonds, charge and attachment
atom, and require every registered alias to export a graph or refuse. The two
atomic-write tests now use `Ns` as their unsupported label, because `CO2Me`
exports. [Wavy tests](../../tests/test_wavy_cdxml.py) cover the XML, bond
direction, non-exact orders and a desktop save and reopen read by Chemvas's own
reader.

These checks inspect the XML the exporter writes. They do not show how ChemDraw
displays the new groups or `Wavy` bonds, or that ChemDraw round-trips them.
