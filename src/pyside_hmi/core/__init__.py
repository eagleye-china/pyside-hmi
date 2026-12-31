# src/pyside_hmi/core/__init__.py
"""L2 纯 Python 领域核心（UI 无关，可独立单测）。"""
from .document import (
    ACTION_KINDS,
    ALARM_KINDS,
    CONNECTION_KINDS,
    DOCUMENT_SCHEMA_VERSION,
    MACRO_ACTION_DEPTH_LIMIT, MACRO_ACTION_KINDS, MACRO_DERIVED_LIMIT,
    MACRO_EXPR_LIMIT, MACRO_LOCALS_LIMIT, MACRO_MAX_DEPTH,
    MACRO_MAX_STATEMENTS, MACRO_OPS, MACRO_STEP_BUDGET,
    MAX_ELEMENTS_PER_SCREEN, ROLE_ORDER,
    QUALITY_CODES,
    SCREEN_KINDS,
    SECURITY_ROLES,
    SIM_WAVES,
    SOURCE_SCOPES,
    TAG_TYPES,
    THEMES,
    AlarmRule,
    CanvasBase,
    Connection,
    DocumentError,
    ElementSecurity,
    ProjectDocument,
    ProjectManifest,
    Screen,
    ScreenElement,
    ScreenGrid,
    SimSpec,
    StateRule,
    SymbolTypeRef,
    TagVariable,
    ValidationIssue,
)
from .simulator import SimSample, SimulatorEngine, SimulatorError  # noqa: E402
from .tags import TagError, TagRuntime, TagStore  # noqa: E402
from .expression import CompiledExpression, ExpressionCompiler, ExpressionError  # noqa: E402
from .state_rules import (  # noqa: E402
    EvaluationResult, RuleHit, StateRuleEngine, StateRuleError,
)
from .library import (  # noqa: E402
    ALL_KINDS, FAVORITES_KIND, KIND_LABELS, RECENT_KIND,
    DropPlan, LibraryDropController, LibraryItem, SymbolLibrary,
    normalize_query, pinyin_initials,
)
from .inspector import (  # noqa: E402
    GROUP_ORDER, InspectorController, InspectorError, InspectorField, InspectorSchema,
)
from .commands import (  # noqa: E402
    MISSING, BindingPatchCommand, CommandStack, ElementMetaPatchCommand,
    PropertyPatchCommand, ScreenAddCommand, ScreenMoveCommand,
    ScreenPatchCommand, ScreenRemoveCommand, SecurityPatchCommand,
)
from .layers import (  # noqa: E402
    LAYER_GROUP_MODES, LayerController, LayerError, LayerNode, LayerSnapshot, LayerTree,
)
from .screens import (  # noqa: E402
    SCREEN_KIND_LABELS, ScreenTab, ScreenTabCatalog, ScreenTabController, ScreenTabError,
)
from .shortcuts import (  # noqa: E402
    ACTION_BY_ID, ACTION_CATEGORIES, ACTION_CATALOG, CommandPalette, KeyCombo,
    Resolution, ShortcutController, ShortcutError, ShortcutMap, StudioAction,
    WHEN_CONTEXTS, combo_label, is_enabled, parse_chord, parse_sequence,
)
from .virtualization import (  # noqa: E402
    DEFAULT_FRAME_BUDGET_MS, DEFAULT_OVERSCAN, FrameStats, ObjectPool,
    VirtualWindow, VirtualizationError, WindowSlice, cull_ratio, cull_rects,
)
from .engineering import (  # noqa: E402
    EXECUTABLE_KINDS, ActionPipeline, ActionResult, AlarmEngine,
    AlarmEvaluation, AlarmEvent, EngineeringError, EngineeringValidator,
    InheritedElement, InstanceDiff, MasterInheritance, MasterSyncReport, Problem,
    SymbolSyncCommand, TypeInstanceDiff,
)
from .macro import (  # noqa: E402
    MACRO_LIMITS, CompiledMacro, MacroEngine, MacroError, MacroRun,
    MacroStatement, script_of,
)
from .communication import (  # noqa: E402
    CONNECTION_STATES, AddressConflict, AddressRegistry, AuditEntry,
    CommunicationError, ConnectionAdapter, QualitySample, WriteGuard,
)
from .nhmpack import (  # noqa: E402
    MAX_ENTRIES, MAX_ENTRY_BYTES, MAX_PACK_BYTES, NHMPACK_FORMAT,
    NHMPACK_FORMAT_VERSION, NHMPACK_MANIFEST, NHMPACK_PROJECT, NhmPack,
    NhmPackError, PackInfo,
)

__all__ = [
    "ACTION_KINDS", "ALARM_KINDS", "CONNECTION_KINDS", "DOCUMENT_SCHEMA_VERSION",
    "MAX_ELEMENTS_PER_SCREEN", "MACRO_ACTION_DEPTH_LIMIT", "MACRO_ACTION_KINDS",
    "MACRO_DERIVED_LIMIT", "MACRO_EXPR_LIMIT", "MACRO_LOCALS_LIMIT",
    "MACRO_MAX_DEPTH", "MACRO_MAX_STATEMENTS", "MACRO_OPS", "MACRO_STEP_BUDGET",
    "QUALITY_CODES", "SCREEN_KINDS", "SECURITY_ROLES",
    "SIM_WAVES", "SOURCE_SCOPES", "TAG_TYPES", "THEMES",
    "AlarmRule", "CanvasBase", "Connection", "DocumentError", "ElementSecurity",
    "ProjectDocument", "ProjectManifest", "Screen", "ScreenElement", "ScreenGrid",
    "SimSpec", "StateRule", "SymbolTypeRef", "TagVariable", "ValidationIssue",
    "SimSample", "SimulatorEngine", "SimulatorError",
    "TagError", "TagRuntime", "TagStore",
    "CompiledExpression", "ExpressionCompiler", "ExpressionError",
    "EvaluationResult", "RuleHit", "StateRuleEngine", "StateRuleError",
    "ALL_KINDS", "FAVORITES_KIND", "KIND_LABELS", "RECENT_KIND",
    "DropPlan", "LibraryDropController", "LibraryItem", "SymbolLibrary",
    "normalize_query", "pinyin_initials",
    "GROUP_ORDER", "InspectorController", "InspectorError", "InspectorField",
    "InspectorSchema",
    "MISSING", "BindingPatchCommand", "CommandStack", "ElementMetaPatchCommand",
    "PropertyPatchCommand", "ScreenAddCommand", "ScreenMoveCommand",
    "ScreenPatchCommand", "ScreenRemoveCommand", "SecurityPatchCommand",
    "LAYER_GROUP_MODES", "LayerController", "LayerError", "LayerNode",
    "LayerSnapshot", "LayerTree",
    "SCREEN_KIND_LABELS", "ScreenTab", "ScreenTabCatalog", "ScreenTabController",
    "ScreenTabError",
    "ACTION_BY_ID", "ACTION_CATEGORIES", "ACTION_CATALOG", "CommandPalette",
    "KeyCombo", "Resolution", "ShortcutController", "ShortcutError", "ShortcutMap",
    "StudioAction", "WHEN_CONTEXTS", "combo_label", "is_enabled",
    "parse_chord", "parse_sequence",
    "DEFAULT_FRAME_BUDGET_MS", "DEFAULT_OVERSCAN", "FrameStats", "ObjectPool",
    "VirtualWindow", "VirtualizationError", "WindowSlice", "cull_ratio", "cull_rects",
    "EXECUTABLE_KINDS", "ROLE_ORDER", "ActionPipeline", "ActionResult", "AlarmEngine",
    "AlarmEvaluation", "AlarmEvent", "EngineeringError", "EngineeringValidator",
    "InheritedElement", "InstanceDiff", "MasterInheritance", "MasterSyncReport",
    "Problem", "SymbolSyncCommand", "TypeInstanceDiff",
    "MACRO_LIMITS", "CompiledMacro", "MacroEngine", "MacroError", "MacroRun",
    "MacroStatement", "script_of",
    "CONNECTION_STATES", "AddressConflict", "AddressRegistry", "AuditEntry",
    "CommunicationError", "ConnectionAdapter", "QualitySample", "WriteGuard",
    "MAX_ENTRIES", "MAX_ENTRY_BYTES", "MAX_PACK_BYTES", "NHMPACK_FORMAT",
    "NHMPACK_FORMAT_VERSION", "NHMPACK_MANIFEST", "NHMPACK_PROJECT", "NhmPack",
    "NhmPackError", "PackInfo",
]
