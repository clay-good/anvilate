"""Anvilate standards & materials data: curated, provenance-tagged, offline.

The bundled databases are the sole source of standard dimensions and material
property values in the pipeline — the "retrieval, not recall" rule. This package
ships the materials database, the NEMA stepper-frame component database, the
ISO 273 clearance-hole and ISO 261/724 metric-thread tables, the ISO 15 ball
bearing boundary-dimension table, the ISO 2338 dowel-pin table, the ISO 4762
socket-head cap screw head-geometry table, the ISO 7089 plain-washer table, the
ISO 4032 hex-nut table, the ISO 4014/4017 hex-bolt table, the T-slot extrusion
profile table, the EN 10365 IPE/HEA rolled-profile table, the ASME B36.10M pipe
schedule table, the DB-backed reference resolver, and the
standards-effectivity layer that says which EDITION a citation means and refuses to
let one bundle span two of them without a recorded waiver. Further
component families land here as they are built out (see
openspec/specs/standards-data/).
"""

from __future__ import annotations

from .bearings import (
    Bearing,
    BearingTable,
    UnknownBearingError,
    default_bearing_table,
)
from .capscrews import (
    CapScrewTable,
    SocketHeadCapScrew,
    UnknownCapScrewError,
    default_cap_screw_table,
)
from .components import (
    ComponentsDatabase,
    NemaFrame,
    UnknownComponentError,
    default_components_db,
)
from .datasets import DatasetVersion, bundled_datasets
from .dowels import (
    DowelPin,
    DowelPinTable,
    UnknownDowelPinError,
    default_dowel_pin_table,
)
from .edition_differences import (
    EditionChange,
    EditionComparison,
    EditionDifference,
    EditionDifferenceTable,
    UnknownEditionDifferenceError,
    compare_editions,
    default_edition_differences,
)
from .effectivity import (
    STANDARDS_BODIES,
    WRITTEN_AGAINST,
    Citation,
    DesignBasis,
    EditionAgreement,
    MixedEditionWaiver,
    design_basis_scorecard,
    names_a_standard,
    parse_citation,
    standard_identity,
)
from .extrusions import (
    ExtrusionProfile,
    ExtrusionTable,
    UnknownExtrusionError,
    default_extrusion_table,
)
from .fatigue import (
    EN1993_NORMAL_DETAIL_CATEGORIES,
    CurveSurvival,
    DatasetProvenance,
    FatigueCurve,
    FatigueRecord,
    FatigueSegment,
    LoadingMode,
    SpecimenGeometry,
    SpecimenMetadata,
    WeldDetailCategory,
    WeldStressKind,
    en1993_detail_category_curve,
)
from .galvanic import (
    GALVANIC_SERIES,
    GALVANIC_SERIES_CITATION,
    LISTED_TWICE,
    WORST_ENVIRONMENT,
    GalvanicCouple,
    GalvanicEnvironment,
    GalvanicVerdict,
    screen_galvanic_couple,
    series_position,
)
from .hexbolts import (
    HexBolt,
    HexBoltTable,
    UnknownHexBoltError,
    default_hex_bolt_table,
)
from .hexnuts import (
    HexNut,
    HexNutTable,
    UnknownHexNutError,
    default_hex_nut_table,
)
from .materials import (
    Material,
    MaterialPropertyUnavailable,
    MaterialsDatabase,
    UnknownMaterialError,
    default_materials_db,
)
from .pipe import (
    PipeDimensions,
    PipeScheduleTable,
    UnknownPipeError,
    default_pipe_schedule_table,
)
from .profiles import (
    AISC_SHAPES_V16,
    AiscProfileDataRequired,
    AiscProfileTable,
    AngleProfile,
    ChannelProfile,
    EnHollowTable,
    ProfileTable,
    RolledProfile,
    UnknownProfileError,
    cached_aisc_profile_table,
    canonical_aisc_designation,
    canonical_angle_designation,
    canonical_channel_designation,
    canonical_designation,
    canonical_en_hollow_designation,
    default_en_hollow_table,
    default_profile_table,
    fetch_aisc_profile_table,
    resolve_profile,
)
from .records import (
    AllowableBasis,
    InsufficientBasis,
    PropertyCitation,
    QuantityProperty,
    ScalarProperty,
    dimensioned,
    require_basis,
)
from .resolver import StandardsResolver, default_standards_resolver
from .threads import (
    ClearanceHoleTable,
    Fit,
    MetricThread,
    MetricThreadTable,
    UnknownThreadSizeError,
    default_clearance_table,
    default_thread_table,
)
from .timber import (
    MAX_CONNECTION_LOAD_DURATION,
    NDS_APPLICABLE_FACTORS,
    NDS_CONNECTION_FACTORS,
    ConnectionDesignValue,
    ConnectionLoad,
    SizeClassification,
    TimberDesignValue,
    TimberProperty,
)
from .washers import (
    PlainWasher,
    UnknownWasherError,
    WasherTable,
    default_washer_table,
)
from .weld_fatigue import (
    UnknownWeldFatigueRecordError,
    WeldFatigueTable,
    default_weld_fatigue_records,
    mean_curve_from_failures,
)

__all__ = [
    "DatasetVersion",
    "bundled_datasets",
    "EditionChange",
    "EditionComparison",
    "EditionDifference",
    "EditionDifferenceTable",
    "UnknownEditionDifferenceError",
    "compare_editions",
    "default_edition_differences",
    "GALVANIC_SERIES",
    "GALVANIC_SERIES_CITATION",
    "LISTED_TWICE",
    "WORST_ENVIRONMENT",
    "GalvanicCouple",
    "GalvanicEnvironment",
    "GalvanicVerdict",
    "screen_galvanic_couple",
    "series_position",
    "MAX_CONNECTION_LOAD_DURATION",
    "NDS_APPLICABLE_FACTORS",
    "NDS_CONNECTION_FACTORS",
    "ConnectionDesignValue",
    "ConnectionLoad",
    "SizeClassification",
    "TimberDesignValue",
    "TimberProperty",
    "CurveSurvival",
    "DatasetProvenance",
    "FatigueCurve",
    "FatigueRecord",
    "FatigueSegment",
    "LoadingMode",
    "SpecimenGeometry",
    "SpecimenMetadata",
    "WeldDetailCategory",
    "WeldStressKind",
    "EN1993_NORMAL_DETAIL_CATEGORIES",
    "en1993_detail_category_curve",
    "require_basis",
    "InsufficientBasis",
    "AllowableBasis",
    "STANDARDS_BODIES",
    "Citation",
    "EditionAgreement",
    "MixedEditionWaiver",
    "DesignBasis",
    "WRITTEN_AGAINST",
    "parse_citation",
    "names_a_standard",
    "standard_identity",
    "design_basis_scorecard",
    "Material",
    "MaterialsDatabase",
    "PropertyCitation",
    "QuantityProperty",
    "ScalarProperty",
    "dimensioned",
    "UnknownMaterialError",
    "MaterialPropertyUnavailable",
    "default_materials_db",
    "NemaFrame",
    "ComponentsDatabase",
    "UnknownComponentError",
    "default_components_db",
    "Bearing",
    "BearingTable",
    "UnknownBearingError",
    "default_bearing_table",
    "DowelPin",
    "DowelPinTable",
    "UnknownDowelPinError",
    "default_dowel_pin_table",
    "PipeDimensions",
    "PipeScheduleTable",
    "UnknownPipeError",
    "default_pipe_schedule_table",
    "SocketHeadCapScrew",
    "CapScrewTable",
    "UnknownCapScrewError",
    "default_cap_screw_table",
    "PlainWasher",
    "WasherTable",
    "UnknownWasherError",
    "default_washer_table",
    "default_weld_fatigue_records",
    "UnknownWeldFatigueRecordError",
    "WeldFatigueTable",
    "mean_curve_from_failures",
    "HexNut",
    "HexNutTable",
    "UnknownHexNutError",
    "default_hex_nut_table",
    "HexBolt",
    "HexBoltTable",
    "UnknownHexBoltError",
    "default_hex_bolt_table",
    "ExtrusionProfile",
    "ExtrusionTable",
    "UnknownExtrusionError",
    "default_extrusion_table",
    "RolledProfile",
    "AngleProfile",
    "ChannelProfile",
    "ProfileTable",
    "EnHollowTable",
    "AiscProfileDataRequired",
    "AiscProfileTable",
    "AISC_SHAPES_V16",
    "UnknownProfileError",
    "canonical_aisc_designation",
    "canonical_angle_designation",
    "canonical_channel_designation",
    "canonical_designation",
    "canonical_en_hollow_designation",
    "cached_aisc_profile_table",
    "default_en_hollow_table",
    "default_profile_table",
    "fetch_aisc_profile_table",
    "resolve_profile",
    "Fit",
    "ClearanceHoleTable",
    "MetricThread",
    "MetricThreadTable",
    "UnknownThreadSizeError",
    "default_clearance_table",
    "default_thread_table",
    "StandardsResolver",
    "default_standards_resolver",
]
