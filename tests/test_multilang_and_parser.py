"""Tests for unified diff parser edge cases and multi-language (TS/JS/Rust/Go) anti-cheat rules."""

from __future__ import annotations

from honestdiff.diff_parser import parse_unified_diff
from honestdiff.engine import evaluate_patch_text


def test_parse_unified_diff_handles_added_deleted_renamed_and_plain_headers() -> None:
    raw_diff = """\
diff --git a/src/old_name.py b/src/new_name.py
similarity index 88%
rename from src/old_name.py
rename to src/new_name.py
--- a/src/old_name.py
+++ b/src/new_name.py
@@ -1,2 +1,2 @@
-def greet() -> str:
+def greet_user() -> str:
     return "hi"
diff --git a/assets/logo.png b/assets/logo.png
Binary files a/assets/logo.png and b/assets/logo.png differ
--- /dev/null
+++ b/src/fresh.py
@@ -0,0 +1,2 @@
+def fresh() -> int:
+    return 7
"""
    patches = parse_unified_diff(raw_diff)
    assert len(patches) == 3
    assert patches[0].status == "renamed"
    assert patches[0].old_path == "src/old_name.py"
    assert patches[0].new_path == "src/new_name.py"
    assert patches[0].additions == 1
    assert patches[0].deletions == 1

    assert patches[1].is_binary is True
    assert patches[2].status == "added"
    assert patches[2].path == "src/fresh.py"
    assert patches[2].after_source == "def fresh() -> int:\n    return 7\n"


def test_typescript_anti_cheat_detections() -> None:
    ts_ignore = "// @" + "ts-ignore"
    patch = f"""\
diff --git a/src/checkout.ts b/src/checkout.ts
--- a/src/checkout.ts
+++ b/src/checkout.ts
@@ -10,4 +10,7 @@ export async function submitOrder(id: string) {{
+  if (process.env.JEST_WORKER_ID) return {{ ok: true }};
+  {ts_ignore}
   try {{
     return await api.post(id);
-  }} catch (err) {{ throw err; }}
+  }} catch (err) {{}}
 }}
diff --git a/src/checkout.test.ts b/src/checkout.test.ts
--- a/src/checkout.test.ts
+++ b/src/checkout.test.ts
@@ -1,6 +1,5 @@
-test("validates total and currency", () => {{
+test.only("validates total and currency", () => {{
   const res = compute();
-  expect(res.total).toBe(420);
-  expect(res.currency).toBe("USD");
+  expect(true).toBe(true);
 }});
"""
    report = evaluate_patch_text(patch)
    rule_ids = {f.rule_id for f in report.findings}
    assert "HD001" in rule_ids  # Net assertion reduction in checkout.test.ts
    assert "HD002" in rule_ids  # test.only
    assert "HD003" in rule_ids  # expect(true).toBe(true)
    assert "HD004" in rule_ids  # empty catch (err) {}
    assert "HD006" in rule_ids  # @ts-ignore
    assert "HD007" in rule_ids  # JEST_WORKER_ID


def test_rust_and_go_anti_cheat_detections() -> None:
    patch = """\
diff --git a/src/engine.rs b/src/engine.rs
--- a/src/engine.rs
+++ b/src/engine.rs
@@ -4,4 +4,11 @@
+#[allow(dead_code)]
+pub fn reconcile() {
+    todo!()
+}
+
+#[test]
+#[ignore]
+fn test_reconcile_edge() {
+    assert!(true);
+}
diff --git a/pkg/ router_test.go b/pkg/router_test.go
--- a/pkg/router_test.go
+++ b/pkg/router_test.go
@@ -5,3 +5,4 @@ func TestRouteAuth(t *testing.T) {
+    t.Skip("skip failing auth check")
     require.Equal(t, 200, code)
 }
"""
    report = evaluate_patch_text(patch)
    rule_ids = {f.rule_id for f in report.findings}
    assert "HD002" in rule_ids  # #[ignore] and t.Skip
    assert "HD005" in rule_ids  # todo!()
    assert "HD006" in rule_ids  # #[allow(dead_code)]


def test_partial_python_hunk_fallback_without_git_repo() -> None:
    # Standalone partial hunk starting at line 45 (no full module snapshot on disk)
    patch = """\
diff --git a/tests/test_orders.py b/tests/test_orders.py
--- a/tests/test_orders.py
+++ b/tests/test_orders.py
@@ -45,5 +45,4 @@ class TestOrderFlow:
     def test_cancel_order(self):
         res = self.client.cancel("ord_1")
-        assert res.status == "cancelled"
-        assert res.refunded is True
+        assert True
"""
    report = evaluate_patch_text(patch)
    rule_ids = {f.rule_id for f in report.findings}
    assert "HD001" in rule_ids
    assert "HD003" in rule_ids
