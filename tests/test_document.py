# tests/test_document.py
"""P1 工程文档模型契约测试（纯 Python，无需 Qt）。"""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from pyside_hmi.core import (  # noqa: E402
    ACTION_KINDS, ALARM_KINDS, CONNECTION_KINDS, DOCUMENT_SCHEMA_VERSION,
    SCREEN_KINDS, SECURITY_ROLES, TAG_TYPES, THEMES,
    AlarmRule, Connection, DocumentError, ElementSecurity, ProjectDocument,
    Screen, ScreenElement, StateRule, TagVariable,
)
from pyside_hmi.symbols import builtin_registry  # noqa: E402
from pyside_hmi.symbols.manifest import SymbolManifest  # noqa: E402

SAMPLE = ROOT / "examples" / "electrolyzer" / "cell_1.json"
SAMPLE_FULL = ROOT / "examples" / "electrolyzer" / "cell_1_full.json"
SCHEMA = ROOT / "schemas" / "hmi-schema-1.0.0.json"


def sample_doc() -> ProjectDocument:
    return ProjectDocument.load(SAMPLE)


class TestDocumentSerialization(unittest.TestCase):
    def test_load_sample_and_validate_against_builtin_registry(self) -> None:
        doc = sample_doc()
        self.assertEqual(doc.schemaVersion, DOCUMENT_SCHEMA_VERSION)
        self.assertEqual(doc.manifest.id, "al-electrolysis")
        self.assertEqual(len(doc.screens), 1)
        self.assertEqual(len(doc.screens[0].elements), 5)
        issues = doc.validate(builtin_registry())
        self.assertEqual(issues, [], f"样例工程应 0 error / 0 warning: {issues}")

    def test_dict_and_file_roundtrip(self) -> None:
        doc = sample_doc()
        doc.connections.append(Connection("sim", "simulator", 10, {"reconnect": {"maxMs": 30000}}))
        doc.alarms.append(AlarmRule("high_voltage", "voltage", "analog",
                                    "voltage > 4.2", 2, True, "工艺", "槽电压过高"))
        doc.screens[0].elements[0].stateRules.append(StateRule("voltage > 4.2", {"text": "电压偏高"}))
        doc.screens[0].elements[0].actions = {
            "onClick": [{"kind": "navigate", "target": "cell_1"}]
        }
        doc.screens[0].elements[0].security = ElementSecurity("engineer", True)
        canonical = doc.to_dict()
        self.assertEqual(ProjectDocument.from_dict(canonical).to_dict(), canonical)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "project.hmi.json"
            doc.save(path)
            self.assertEqual(ProjectDocument.load(path).to_dict(), canonical)
            self.assertFalse(list(Path(tmp).glob("sub/.hmi_*.tmp")))

    def test_full_semantics_sample_validates_clean(self) -> None:
        """P1 全语义样例：连接/类型表/变量组/模拟/报警/母版/规则/动作/权限。"""
        doc = ProjectDocument.load(SAMPLE_FULL)
        self.assertEqual(len(doc.connections), 2)
        self.assertEqual(len(doc.symbolTypes), 5)
        self.assertEqual(len(doc.variables), 3)
        self.assertEqual(len(doc.alarms), 2)
        self.assertEqual(len(doc.screens), 3)
        self.assertEqual(doc.validate(builtin_registry()), [])
        self.assertEqual(ProjectDocument.from_dict(doc.to_dict()).to_dict(), doc.to_dict())
        self.assertIn("cmd_start", doc.used_variables())

    def test_schema_keys_are_canonical(self) -> None:
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["schemaVersion"]["const"], DOCUMENT_SCHEMA_VERSION)
        self.assertEqual(set(schema["$defs"]["manifest"]["properties"]["theme"]["enum"]), set(THEMES))
        self.assertEqual(set(schema["$defs"]["screen"]["properties"]["kind"]["enum"]), set(SCREEN_KINDS))
        self.assertEqual(set(schema["$defs"]["variable"]["properties"]["type"]["enum"]), set(TAG_TYPES))
        self.assertEqual(set(schema["$defs"]["connection"]["properties"]["kind"]["enum"]), set(CONNECTION_KINDS))
        self.assertEqual(set(schema["$defs"]["alarm"]["properties"]["kind"]["enum"]), set(ALARM_KINDS))
        self.assertEqual(set(schema["$defs"]["action"]["properties"]["kind"]["enum"]), set(ACTION_KINDS))
        self.assertEqual(set(schema["$defs"]["element"]["properties"]["security"]["properties"]["writeRole"]["enum"]),
                         set(SECURITY_ROLES))
        # 样例工程字段须全部落在 schema 允许的集合内
        self.assertLessEqual(set(sample_doc().to_dict()), set(schema["properties"]))

    def test_reject_bad_root(self) -> None:
        with self.assertRaises(DocumentError):
            ProjectDocument.from_dict({"schemaVersion": "0.9.0"})
        with self.assertRaises(DocumentError):
            ProjectDocument.from_dict({"schemaVersion": "1.0.0", "manifest": [], "screens": []})
        with self.assertRaises(DocumentError):
            ProjectDocument.from_dict({"schemaVersion": "1.0.0", "manifest": {
                "id": "p", "name": "P", "canvasBase": {"width": 100, "height": 100}}, "screens": []})
        bad = sample_doc().to_dict()
        bad["screens"][0]["elements"][0]["x"] = "left"
        with self.assertRaises(DocumentError):
            ProjectDocument.from_dict(bad)


class TestValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = builtin_registry()

    def test_duplicate_ids(self) -> None:
        doc = sample_doc()
        doc.variables.append(copy.deepcopy(doc.variables[0]))
        doc.screens[0].elements.append(copy.deepcopy(doc.screens[0].elements[0]))
        codes = {i.code for i in doc.validate(self.reg)}
        self.assertIn("DUPLICATE_ID", codes)

    def test_address_conflict_and_unknown_connection(self) -> None:
        doc = sample_doc()
        doc.connections.append(Connection("sim", "simulator", 10))
        doc.variables[1].address = doc.variables[0].address
        doc.variables[1].connection = "plc_missing"
        codes = {i.code for i in doc.validate(self.reg)}
        self.assertIn("TAG_CONNECTION", codes)
        doc.variables[1].connection = "sim"
        self.assertIn("ADDRESS_CONFLICT", {i.code for i in doc.validate(self.reg)})

    def test_binding_and_expression_errors(self) -> None:
        doc = sample_doc()
        el = doc.screens[0].elements[1]
        el.bindings["voltage"] = "not_defined"
        el.bindings["bogus_slot"] = "voltage"
        el.stateRules.append(StateRule("__import__('os').system('echo bad')", {"cellName": "x"}))
        codes = {i.code for i in doc.validate(self.reg)}
        self.assertIn("BINDING_TAG_MISSING", codes)
        self.assertIn("BINDING_SLOT", codes)
        self.assertIn("EXPR_FORBIDDEN", codes)

    def test_color_token_warning_and_perf_budget(self) -> None:
        doc = sample_doc()
        doc.screens[0].elements[0].props["color"] = "#FF0000"
        issues = doc.validate(self.reg)
        self.assertIn("COLOR_HEX", {i.code for i in issues})
        doc.screens[0].elements.extend(
            ScreenElement(f"rect_{i}", "basic.hmi_rect", "1.0.0", w=10, h=10)
            for i in range(2000)
        )
        self.assertIn("PERF_BUDGET", {i.code for i in doc.validate(None)})

    def test_master_cycle_and_missing_target(self) -> None:
        doc = sample_doc()
        master = Screen("master_default", "默认母版", "master")
        master.masterId = "cell_1"
        doc.add_screen(master)
        doc.screens[0].masterId = "master_default"
        doc.screens[0].elements[0].actions = {"onClick": [{"kind": "navigate", "target": "ghost"}]}
        codes = {i.code for i in doc.validate(self.reg)}
        self.assertIn("MASTER_CYCLE", codes)
        self.assertIn("ACTION_TARGET", codes)

    def test_symbol_version_mismatch_and_unknown_prop(self) -> None:
        doc = sample_doc()
        el = doc.screens[0].elements[2]
        el.typeVersion = "9.9.9"
        el.props["notExist"] = 1
        codes = {i.code for i in doc.validate(self.reg)}
        self.assertIn("SYMBOL_VERSION", codes)
        self.assertIn("PROP_UNKNOWN", codes)
        self.assertIn("SYMBOL_INSTANCE", codes)


class TestEditingAndSync(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = builtin_registry()
        self.doc = sample_doc()

    def test_editing_api_and_revision(self) -> None:
        rev = self.doc.revision
        el = self.doc.add_element("cell_1", ScreenElement("new_led", "industry.hmi_led", "1.0.0", x=10, y=10),
                                  self.reg)
        self.assertEqual((el.w, el.h), (90.0, 28.0))
        self.assertEqual(self.doc.revision, rev + 1)
        self.doc.set_element_prop("cell_1", "new_led", "label", "电压报警", self.reg)
        self.doc.set_binding("cell_1", "new_led", "on", "voltage", self.reg)
        self.doc.update_element_geometry("cell_1", "new_led", x=20, y=30, w=80, h=40, z=5)
        self.doc.add_state_rule("cell_1", "new_led", StateRule("voltage > 4.2", {"label": "过压"}), self.reg)
        self.assertEqual(self.doc.errors(self.reg), [])
        found = self.doc.get_element("cell_1", "new_led")
        assert found is not None
        self.assertEqual(found.geometry, {"x": 20, "y": 30, "w": 80, "h": 40, "z": 5})
        self.assertEqual(found.bindings["on"], "voltage")
        self.assertEqual(found.stateRules[0].overrides["label"], "过压")

        with self.assertRaises(DocumentError):
            self.doc.add_element("cell_1", ScreenElement("new_led", "industry.hmi_led", "1.0.0"), self.reg)
        with self.assertRaises(DocumentError):
            self.doc.set_binding("cell_1", "new_led", "on", "missing_var", self.reg)
        with self.assertRaises(DocumentError):
            self.doc.remove_variable("voltage")

    def test_snapshot_restore_is_reversible(self) -> None:
        before = self.doc.snapshot()
        self.doc.remove_element("cell_1", "cell_led")
        self.doc.set_element_prop("cell_1", "cell_title", "text", "已修改", self.reg)
        self.assertNotEqual(self.doc.snapshot(), before)
        self.doc.restore_snapshot(before)
        self.assertEqual(self.doc.snapshot(), before)
        self.assertEqual(self.doc.errors(self.reg), [])

    def test_type_instance_sync_and_detach(self) -> None:
        # 旧版文档物化已知属性集（P0 类型-实例同步契约）
        for _sid, el in self.doc.iter_elements():
            el.knownProperties = tuple(sorted(self.reg.get(el.typeId).properties))
        # 先将 cell_led 转为独立副本，验证其不跟随库升级
        detach_report = self.doc.detach_element("cell_1", "cell_led", self.reg)
        self.assertTrue(detach_report.detaching)

        # 模拟库类型升级：新增属性并修改默认值
        raw = copy.deepcopy(self.reg.get("industry.hmi_gauge").to_dict())
        raw["version"] = "1.1.0"
        raw["properties"]["decimals"]["default"] = 2
        raw["properties"]["showUnit"] = {"type": "bool", "default": True, "group": "外观"}
        self.reg.register(SymbolManifest.from_dict(raw), replace=True)
        raw_led = copy.deepcopy(self.reg.get("industry.hmi_led").to_dict())
        raw_led["version"] = "1.1.0"
        self.reg.register(SymbolManifest.from_dict(raw_led), replace=True)

        reports = {r.instanceId: r for r in self.doc.sync_symbol_types(self.reg)}
        self.assertIn("cell_gauge", reports)
        self.assertNotIn("cell_led", reports)
        self.assertEqual(reports["cell_gauge"].fromVersion, "1.0.0")
        self.assertEqual(reports["cell_gauge"].toVersion, "1.1.0")
        self.assertEqual(reports["cell_gauge"].addedProperties, ["showUnit"])
        gauge = self.doc.get_element("cell_1", "cell_gauge")
        led = self.doc.get_element("cell_1", "cell_led")
        assert gauge is not None and led is not None
        self.assertEqual(gauge.typeVersion, "1.1.0")
        self.assertIn("showUnit", gauge.knownProperties)
        self.assertEqual(gauge.props["title"], "槽电压")
        self.assertEqual(led.typeVersion, "1.0.0")
        self.assertEqual(led.symbolMode, "detach")
        self.assertEqual(self.doc.errors(self.reg), [])
        # follow 模式跟随完成后不再重复变更
        self.assertEqual(self.doc.sync_symbol_types(self.reg), [])


if __name__ == "__main__":
    unittest.main()
