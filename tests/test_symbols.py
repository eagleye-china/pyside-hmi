# tests/test_symbols.py
"""P0 图元库契约测试：清单、依赖拓扑、版本兼容、Type→Instance 同步、静态治理。"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.symbols import (  # noqa: E402
    MANIFESTS_DIR,
    SymbolInstance,
    SymbolManifest,
    SymbolManifestError,
    SymbolRegistry,
    SymbolRegistryError,
    builtin_registry,
    is_version_compatible,
    parse_dependency,
    validate_manifest_dict,
)

QML_SYMBOLS = ROOT / "src" / "pyside_hmi" / "qml" / "Nova" / "HMI" / "Symbols"


class TestManifest(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = builtin_registry()

    def test_builtin_count_and_kinds(self) -> None:
        self.assertEqual(len(self.reg.all()), 21)
        self.assertEqual(len(self.reg.by_kind("Primitive")), 12)
        self.assertEqual(len(self.reg.by_kind("Industrial")), 8)
        self.assertEqual(len(self.reg.by_kind("Composite")), 1)

    def test_manifest_qml_qmldir_triangulation(self) -> None:
        qmldir = (QML_SYMBOLS / "qmldir").read_text(encoding="utf-8")
        entries = set(re.findall(r"^([A-Za-z][A-Za-z0-9]+)\s+1\.0\s+(\S+\.qml)$",
                                 qmldir, flags=re.MULTILINE))
        qml_by_path = {path: name for name, path in entries}
        prefix = "Nova/HMI/Symbols/"
        for manifest in self.reg.all():
            self.assertTrue(manifest.qmlComponent.startswith(prefix))
            relative = manifest.qmlComponent[len(prefix):]
            target = QML_SYMBOLS / relative
            self.assertTrue(target.is_file(), f"缺少 QML 文件: {target}")
            self.assertIn(relative, qml_by_path, f"qmldir 未登记: {relative}")
            self.assertTrue(qml_by_path[relative].startswith("Hmi")
                            or qml_by_path[relative] == "ElectrolyticCell")

    def test_bad_manifest_rejected(self) -> None:
        base = {
            "schemaVersion": "1.0.0", "id": "basic.bad", "kind": "Primitive",
            "category": "测试", "version": "1.0.0",
            "qmlComponent": "../escape.qml", "displayName": "非法",
            "a11y": {"role": "graphic", "label": "非法"},
            "perf": {"maxInstances": 10},
        }
        errors = validate_manifest_dict(base)
        self.assertTrue(any("qmlComponent" in e for e in errors))
        base["qmlComponent"] = "Primitives/HmiRect.qml"
        base["dependencies"] = ["basic.bad@^1.0.0"]
        errors = validate_manifest_dict(base)
        self.assertTrue(any("自依赖" in e for e in errors))
        with self.assertRaises(SymbolManifestError):
            SymbolManifest.from_dict(base)

    def test_dependency_topology_and_cycles(self) -> None:
        self.assertEqual(self.reg.validate_all_dependencies(), [])
        order = self.reg.resolve_dependencies("industry.electrolytic_cell")
        ids = [m.id for m in order]
        self.assertEqual(ids[-1], "industry.electrolytic_cell")
        self.assertLess(ids.index("basic.hmi_rect"), ids.index("industry.electrolytic_cell"))

        # 注入循环依赖
        reg2 = builtin_registry()
        a = reg2.get("basic.hmi_rect").to_dict()
        a["dependencies"] = ["industry.electrolytic_cell@^1.0.0"]
        reg2.register(SymbolManifest.from_dict(a), replace=True)
        with self.assertRaises(SymbolRegistryError):
            reg2.resolve_dependencies("industry.electrolytic_cell")

    def test_version_compatibility(self) -> None:
        self.assertEqual(parse_dependency("basic.hmi_rect@^1.0.0"),
                         ("basic.hmi_rect", (1, 0, 0), True))
        self.assertTrue(is_version_compatible("basic.hmi_rect@^1.0.0", "1.2.0"))
        self.assertFalse(is_version_compatible("basic.hmi_rect@^1.0.0", "2.0.0"))
        self.assertFalse(is_version_compatible("basic.hmi_rect@1.0.0", "1.1.0"))
        self.assertTrue(is_version_compatible("basic.hmi_rect", "9.0.0"))


class TestInstanceSync(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = builtin_registry()

    def test_make_resolve_and_validate(self) -> None:
        inst = self.reg.make_instance("industry.hmi_gauge", "g1", x=10, y=20,
                                      overrides={"value": 42.5})
        props = self.reg.resolved_properties(inst)
        self.assertEqual(props["value"], 42.5)
        self.assertEqual(props["minValue"], 0)
        self.assertEqual(inst.w, 160)
        self.assertEqual(self.reg.validate_instance(inst), [])
        with self.assertRaises(SymbolManifestError):
            self.reg.make_instance("industry.hmi_gauge", "g2", overrides={"unknown": 1})

    def test_follow_version_and_detach(self) -> None:
        inst = self.reg.make_instance("industry.hmi_gauge", "g1", overrides={"value": 42.5})
        old = self.reg.get(inst.typeId).to_dict()
        upgraded = dict(old)
        upgraded["version"] = "1.1.0"
        upgraded["properties"] = dict(old["properties"])
        upgraded["properties"]["precision"] = {"type": "number", "default": 2, "group": "外观"}
        del upgraded["properties"]["decimals"]
        self.reg.register(SymbolManifest.from_dict(upgraded), replace=True)

        report = self.reg.sync_instance(inst)
        self.assertTrue(report.changed)
        self.assertEqual(report.fromVersion, "1.0.0")
        self.assertEqual(report.toVersion, "1.1.0")
        self.assertEqual(report.addedProperties, ["precision"])
        self.assertEqual(report.removedProperties, ["decimals"])
        self.assertIn("precision", self.reg.resolved_properties(inst))
        self.assertNotIn("decimals", self.reg.resolved_properties(inst))
        self.assertEqual(self.reg.resolved_properties(inst)["value"], 42.5)

        detach = self.reg.detach_instance(inst)
        self.assertTrue(detach.detaching)
        self.assertEqual(inst.symbolMode, "detach")
        self.assertEqual(self.reg.sync_instance(inst).changed, False)

    def test_all_dependency_versions_compatible(self) -> None:
        for manifest in self.reg.all():
            for dep in manifest.dependencies:
                dep_id, _, _ = parse_dependency(dep)
                self.assertTrue(is_version_compatible(dep, self.reg.get(dep_id).version))


class TestGovernance(unittest.TestCase):
    def test_api_freeze_snapshot_matches_file(self) -> None:
        snap = builtin_registry().api_snapshot()
        path = ROOT / "api" / "hmi-api-1.0.0.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(snap["fingerprint"], saved["fingerprint"])
        self.assertEqual(len(saved["types"]), 21)

    def test_qml_dogfooding_static(self) -> None:
        qml_files = sorted(QML_SYMBOLS.rglob("*.qml"))
        self.assertEqual(len(qml_files), 22)  # 21 图元 + 安全色单例
        for qml in qml_files:
            text = qml.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r'"#[0-9A-Fa-f]{6,8}"', text),
                              f"硬编码 hex 色: {qml.name}")
            self.assertNotIn("QtQuick.Layouts", text, f"裸布局模块: {qml.name}")

    def test_symbol_instance_serialization_roundtrip(self) -> None:
        reg = builtin_registry()
        inst = reg.make_instance("industry.electrolytic_cell", "cell_1", x=80, y=120,
                                 overrides={"cellName": "1# 电解槽"})
        restored = SymbolInstance.from_dict(inst.to_dict())
        self.assertEqual(restored.to_dict(), inst.to_dict())
        self.assertEqual(reg.resolved_properties(restored)["cellName"], "1# 电解槽")


if __name__ == "__main__":
    unittest.main()
