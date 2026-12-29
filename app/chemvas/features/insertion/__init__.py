"""Structure and template insertion planning."""

from .annotation_marks import (
    AnnotationMarkPlacement,
    annotation_mark_direction,
    annotation_mark_kinds,
    normalized_atom_annotation,
)
from .structure_payload import (
    build_atom_annotations,
    build_mol_export_payload,
    build_structure_payload,
    build_submodel,
    expand_atom_ids_for_structure,
    opposite_charge_mark,
    plan_mark_rebind,
)
from .template import (
    Point2D,
    TemplateInsertPlan,
    TemplateInsertRequest,
    TemplateInsertResolution,
    TemplatePointResolvers,
    normalize_template_ring_style,
    plan_template_commit,
    plan_template_preview,
    resolve_template_insert,
)
from .template_preview import (
    TemplatePreviewGeometry,
    build_benzene_template_preview_geometry,
    build_template_preview_geometry,
    plan_template_preview_update,
)
from .template_request import MAX_TEMPLATE_POSITION, parse_template_request

__all__ = [
    "MAX_TEMPLATE_POSITION",
    "AnnotationMarkPlacement",
    "Point2D",
    "TemplateInsertPlan",
    "TemplateInsertRequest",
    "TemplateInsertResolution",
    "TemplatePointResolvers",
    "TemplatePreviewGeometry",
    "annotation_mark_direction",
    "annotation_mark_kinds",
    "build_atom_annotations",
    "build_benzene_template_preview_geometry",
    "build_mol_export_payload",
    "build_structure_payload",
    "build_submodel",
    "build_template_preview_geometry",
    "expand_atom_ids_for_structure",
    "normalize_template_ring_style",
    "normalized_atom_annotation",
    "opposite_charge_mark",
    "parse_template_request",
    "plan_mark_rebind",
    "plan_template_commit",
    "plan_template_preview",
    "plan_template_preview_update",
    "resolve_template_insert",
]
