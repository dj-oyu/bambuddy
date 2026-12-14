"""
Code quality tests for BamBuddy backend.

These tests check for common anti-patterns and code quality issues
that could cause runtime errors but aren't caught by normal tests.
"""

import ast
import re
from collections import deque
from pathlib import Path

import pytest

# Get the backend source directory
BACKEND_DIR = Path(__file__).parent.parent.parent / "app"


# Safe imports that are commonly re-imported in functions without issues
# These are typically imported at the START of a function, not midway through
SAFE_REIMPORT_NAMES = {
    "logging",
    "re",
    "os",
    "sys",
    "json",
    "Path",
    "datetime",
    "timedelta",
    "asyncio",
    "time",
    "typing",
    "Optional",
    "List",
    "Dict",
    "Any",
    "Union",
}


class DangerousImportVisitor(ast.NodeVisitor):
    """AST visitor that detects dangerous import patterns.

    Specifically looks for cases where:
    1. A name is imported at module level
    2. The same name is imported locally in a function
    3. The name is USED before the local import in that function

    This pattern causes 'cannot access local variable' errors.
    """

    def __init__(self):
        self.module_imports: set[str] = set()
        self.dangerous_imports: list[tuple[str, int, str, int]] = []  # (name, import_line, function, first_use_line)
        self.current_function: str | None = None
        self.function_start_line: int = 0
        self.in_function = False

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            name = alias.asname or alias.name
            if not self.in_function:
                self.module_imports.add(name)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        for alias in node.names:
            name = alias.asname or alias.name
            if not self.in_function:
                self.module_imports.add(name)
        self.generic_visit(node)

    def _check_function(self, node):
        """Check a function for dangerous import patterns."""
        if not self.in_function:
            return

        # Skip safe reimports
        # Collect all local imports in this function
        local_imports: dict[str, int] = {}  # name -> line number
        name_uses: dict[str, int] = {}  # name -> first use line number

        for child in ast.walk(node):
            # Find local imports
            if isinstance(child, (ast.Import, ast.ImportFrom)):
                for alias in child.names:
                    name = alias.asname or alias.name
                    if name in self.module_imports and name not in SAFE_REIMPORT_NAMES:
                        local_imports[name] = child.lineno

            # Find name uses
            if isinstance(child, ast.Name):
                if child.id not in name_uses:
                    name_uses[child.id] = child.lineno

        # Check for dangerous pattern: use before import
        for name, import_line in local_imports.items():
            if name in name_uses:
                first_use = name_uses[name]
                if first_use < import_line:
                    self.dangerous_imports.append((name, import_line, self.current_function, first_use))

    def visit_FunctionDef(self, node: ast.FunctionDef):
        old_function = self.current_function
        old_in_function = self.in_function
        old_start_line = self.function_start_line

        self.current_function = node.name
        self.in_function = True
        self.function_start_line = node.lineno

        self._check_function(node)
        self.generic_visit(node)

        self.current_function = old_function
        self.in_function = old_in_function
        self.function_start_line = old_start_line

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        old_function = self.current_function
        old_in_function = self.in_function
        old_start_line = self.function_start_line

        self.current_function = node.name
        self.in_function = True
        self.function_start_line = node.lineno

        self._check_function(node)
        self.generic_visit(node)

        self.current_function = old_function
        self.in_function = old_in_function
        self.function_start_line = old_start_line


def find_import_shadowing(file_path: Path) -> list[tuple[str, int, str]]:
    """Find cases where local imports shadow module-level imports AND are used before import.

    Returns list of (name, line_number, function_name) tuples.
    """
    try:
        with open(file_path, encoding="utf-8") as f:
            source = f.read()
        tree = ast.parse(source)
        visitor = DangerousImportVisitor()
        visitor.visit(tree)
        # Convert (name, import_line, function, first_use_line) to (name, import_line, function)
        return [(name, import_line, func) for name, import_line, func, _ in visitor.dangerous_imports]
    except SyntaxError:
        return []  # Skip files with syntax errors


def get_python_files(directory: Path) -> list[Path]:
    """Get all Python files in a directory recursively."""
    return list(directory.rglob("*.py"))


class TestImportShadowing:
    """Tests for import shadowing anti-pattern."""

    def test_no_import_shadowing_in_main(self):
        """Check main.py has no import shadowing issues.

        This test would have caught the ArchiveService scoping bug.
        """
        main_file = BACKEND_DIR / "main.py"
        if not main_file.exists():
            pytest.skip("main.py not found")

        shadows = find_import_shadowing(main_file)

        if shadows:
            error_msg = "Import shadowing detected in main.py:\n"
            for name, line, func in shadows:
                error_msg += f"  - '{name}' at line {line} in function '{func}' shadows module-level import\n"
            error_msg += "\nThis can cause 'cannot access local variable' errors."
            pytest.fail(error_msg)

    def test_no_import_shadowing_in_services(self):
        """Check service files have no import shadowing issues."""
        services_dir = BACKEND_DIR / "services"
        if not services_dir.exists():
            pytest.skip("services directory not found")

        all_shadows = []
        for py_file in get_python_files(services_dir):
            shadows = find_import_shadowing(py_file)
            for name, line, func in shadows:
                all_shadows.append((py_file.name, name, line, func))

        if all_shadows:
            error_msg = "Import shadowing detected in services:\n"
            for filename, name, line, func in all_shadows:
                error_msg += f"  - {filename}: '{name}' at line {line} in function '{func}'\n"
            pytest.fail(error_msg)

    def test_no_import_shadowing_in_routes(self):
        """Check route files have no import shadowing issues."""
        routes_dir = BACKEND_DIR / "api" / "routes"
        if not routes_dir.exists():
            pytest.skip("routes directory not found")

        all_shadows = []
        for py_file in get_python_files(routes_dir):
            shadows = find_import_shadowing(py_file)
            for name, line, func in shadows:
                all_shadows.append((py_file.name, name, line, func))

        if all_shadows:
            error_msg = "Import shadowing detected in routes:\n"
            for filename, name, line, func in all_shadows:
                error_msg += f"  - {filename}: '{name}' at line {line} in function '{func}'\n"
            pytest.fail(error_msg)


class TestModuleImports:
    """Tests for module import health."""

    def test_all_modules_importable(self):
        """Verify all Python modules can be imported without errors.

        This catches syntax errors and missing dependencies.

        IMPORTANT: We must NOT ``del sys.modules[name]`` to force a fresh
        import here. ``backend.app.main`` is a stateful module — re-importing
        it builds NEW module-level dicts (_timelapse_baselines,
        _expected_prints, _active_prints, …) and re-runs ``root_logger.
        addHandler(console_handler)``. Any test that already bound those
        names via ``from backend.app.main import _timelapse_baselines`` now
        holds a stale reference, while production code resolves the symbol
        through the new module instance — they're two different dicts. CI
        under -n 2 puts test_code_quality.py on the same worker as
        test_print_start_assigns_printer_id_to_vp_archive.py and
        test_timelapse_baseline_restart_recovery.py, and those tests see
        their mock_archive un-mutated / their baseline dict empty even
        though production logged the mutations went through. Local -n 30
        spreads the tests across workers and the collision never happens.

        ``importlib.import_module`` already covers the "is this importable"
        check — it returns the cached module if cached, or runs the import
        machinery if not. Either way, an import-time error surfaces here.
        """
        import importlib

        # Modules to test importing
        modules = [
            "backend.app.main",
            "backend.app.services.bambu_mqtt",
            "backend.app.services.printer_manager",
            "backend.app.services.archive",
            "backend.app.services.notification_service",
            "backend.app.services.smart_plug_manager",
        ]

        errors = []
        for module_name in modules:
            try:
                importlib.import_module(module_name)
            except Exception as e:
                errors.append(f"{module_name}: {type(e).__name__}: {e}")

        if errors:
            pytest.fail("Failed to import modules:\n" + "\n".join(errors))


# ---------------------------------------------------------------------------
# print_queue.status write fence (lifecycle refactor, 2026-07-12)
#
# Motivated by the BMCU double-feed incident: a helper force-wrote a live
# "printing" job back to "pending" and the printer received the project twice.
# Every write site to PrintQueueItem.status must be enumerated here with its
# concurrency polarity:
#   CAS   — guarded by a current-status check (explicit compare, status-scoped
#           SELECT, or UPDATE ... WHERE status IN (...) + rowcount).
#   FORCE — unconditional write (error paths, intentional overrides).
# New writes smuggled in (e.g. via upstream merges) fail this test until they
# are reviewed and added here with an explicit polarity. Removed sites also
# fail (delete the stale entry) — the shrinking allowlist is the migration
# progress meter for backend/app/services/printer_lifecycle.py.
# ---------------------------------------------------------------------------

PQ_MODEL_NAME = "PrintQueueItem"

# (path relative to backend/app, function, kind, value) -> (count, polarity)
ALLOWED_PQ_STATUS_WRITES = {
    # --- services/print_scheduler.py ---
    # (check_queue's skipped writes migrated to _skip_queue_item -> CAS on
    #  ("pending",): a mid-loop cancel wins the row and suppresses the
    #  'skipped' notification — user decision 2026-07-12)
    # (_start_print error paths migrated to _fail_queue_item -> CAS on
    #  ("pending","printing"): a concurrent cancel wins the row, the failure
    #  stays visible via logs — user decision 2026-07-12)
    # (dispatch pending->printing CAS, its mirror, and the watchdog revert
    #  migrated into printer_lifecycle.transition — commit history has details)
    # --- main.py ---
    # (HMS requeue + _update_queue_status migrated to printer_lifecycle.transition
    #  -> CAS on ("printing",): a concurrent terminal write wins the row)
    # --- api/routes/print_queue.py ---
    # (cancel_batch / resume_queue_after_failure / cancel_queue_item /
    #  stop_queue_item migrated to printer_lifecycle.transition. /stop keeps
    #  its documented polarity: CAS on status, FORCE w.r.t. printer
    #  connectivity — the cancel sticks even when the stop command failed.)
    ("api/routes/print_queue.py", "add_to_queue", "ctor", "'pending'"): (1, "CREATE"),
    # --- api/routes/pipeline_runs.py ---
    # (_orchestrate dispatch-window cancel + cancel_run migrated to
    #  printer_lifecycle.transition -> CAS on ("pending","queued"),
    #  commit=False preserving the caller-owned commit)
    ("api/routes/pipeline_runs.py", "_orchestrate", "ctor", "'pending'"): (1, "CREATE"),
    # --- other creators ---
    ("api/routes/library.py", "add_files_to_queue", "ctor", "'pending'"): (1, "CREATE"),
    ("services/virtual_printer/manager.py", "_add_to_print_queue", "ctor", "'pending'"): (1, "CREATE"),
    # library_trash rechecks the selected pending/skipped states in the bulk
    # UPDATE, so a concurrent dispatch/cancel cannot be clobbered.
    ("services/library_trash.py", "release_queue_references", "bulk", "'cancelled'"): (1, "CAS(sql-scoped)"),
    # Batch clones are fresh rows; pending is their initial lifecycle state.
    ("services/print_batch.py", "_clone_queue_item", "ctor", "'pending'"): (1, "CREATE"),
    # --- services/printer_lifecycle.py (the facade itself) ---
    # single UPDATE serving both transition() (WHERE status IN + rowcount)
    # and force_transition() (no status predicate); the only writer that is
    # allowed to grow, everything above should shrink into it.
    ("services/printer_lifecycle.py", "_execute", "bulk", "<dynamic>"): (1, "FACADE(cas-or-force)"),
    # --- core/database.py ---
    # startup migration #1667: raw SQL scoped by WHERE pq.status='skipped'
    ("core/database.py", "_run_migrations", "rawsql", "<sql>"): (1, "CAS(sql-scoped)"),
    # This scanner also sees BudgetReservation.status, not a queue write.
    ("api/routes/users.py", "delete_user", "bulk", "'released'"): (1, "NOT_QUEUE(budget reservation)"),
    # Both dispatch transitions recheck the prior status in their UPDATE.
    ("services/print_scheduler.py", "_defer_until_printer_idle", "bulk", "'pending'"): (1, "CAS(printing)"),
    ("services/print_scheduler.py", "_fail_dispatch", "bulk", "'failed'"): (1, "CAS(pending-or-printing)"),
}


def _pq_subtree_names(node) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


class PrintQueueStatusWriteScanner:
    """Find PrintQueueItem.status writes in one function via light taint tracking.

    A variable is 'tainted' (treated as a PrintQueueItem) when bound from an
    expression mentioning PrintQueueItem, or from another tainted name.
    Binding from an expression that mentions a DIFFERENT class-like name
    clears the taint (e.g. `batch = db.get(PrintBatch, ...)` reusing a name).
    Attribute/subscript writes never rebind, so they never change taint.

    Known limitation: taint does not cross function boundaries — a status
    write on a value returned from a helper that hides the PrintQueueItem
    query is invisible to this fence. Keep queue-item queries and their
    status writes in the same function, or add the site by hand.
    """

    def __init__(self):
        self.tainted: set[str] = set()
        self.findings: list[tuple[int, str, str]] = []  # (lineno, kind, value_repr)

    @staticmethod
    def _class_like(names: set[str]) -> set[str]:
        return {n for n in names if n[:1].isupper() and n != PQ_MODEL_NAME}

    def _apply_taint(self, rhs_names: set[str], target_names: set[str]):
        if PQ_MODEL_NAME in rhs_names:
            self.tainted |= target_names
        elif self._class_like(rhs_names):
            self.tainted -= target_names
        elif rhs_names & self.tainted:
            self.tainted |= target_names

    def _taint_pass(self, nodes):
        for _ in range(2):  # simple fixpoint
            for node in nodes:
                if isinstance(node, ast.Assign) and node.value is not None:
                    tgts = set()
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            tgts.add(tgt.id)
                        elif isinstance(tgt, (ast.Tuple, ast.List)):
                            tgts |= {e.id for e in tgt.elts if isinstance(e, ast.Name)}
                    if tgts:
                        self._apply_taint(_pq_subtree_names(node.value), tgts)
                elif isinstance(node, (ast.For, ast.AsyncFor)):
                    tgts = {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)}
                    self._apply_taint(_pq_subtree_names(node.iter), tgts)
                elif isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
                    # walrus: `if (item := await db.get(PrintQueueItem, id)):`
                    self._apply_taint(_pq_subtree_names(node.value), {node.target.id})
                elif isinstance(node, ast.comprehension):
                    tgts = {n.id for n in ast.walk(node.target) if isinstance(n, ast.Name)}
                    self._apply_taint(_pq_subtree_names(node.iter), tgts)

    @staticmethod
    def _value_repr(node) -> str:
        if isinstance(node, ast.Constant):
            return repr(node.value)
        return "<dynamic>"

    def scan(self, func_node):
        # Own body only — nested functions get their own scan pass in
        # find_pq_status_writes, and letting their taint leak into this scope
        # makes results walk-order dependent.
        # BFS in source order (like ast.walk) so the 2-pass taint fixpoint
        # converges on multi-step assignment chains.
        nodes = [func_node]
        queue = deque(ast.iter_child_nodes(func_node))
        while queue:
            node = queue.popleft()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nodes.append(node)
            queue.extend(ast.iter_child_nodes(node))
        self._taint_pass(nodes)
        for node in nodes:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if (
                        isinstance(tgt, ast.Attribute)
                        and tgt.attr == "status"
                        and isinstance(tgt.value, ast.Name)
                        and tgt.value.id in self.tainted
                    ):
                        self.findings.append((node.lineno, "attr", self._value_repr(node.value)))
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == PQ_MODEL_NAME:
                    for kw in node.keywords:
                        if kw.arg == "status":
                            self.findings.append((node.lineno, "ctor", self._value_repr(kw.value)))
                if isinstance(node.func, ast.Attribute) and node.func.attr == "values":
                    for kw in node.keywords:
                        if kw.arg == "status" and PQ_MODEL_NAME in _pq_subtree_names(node):
                            self.findings.append((node.lineno, "bulk", self._value_repr(kw.value)))
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                lowered = node.value.lower()
                if re.search(r"\bupdate\s+print_queue\b", lowered) and "status" in lowered:
                    self.findings.append((node.lineno, "rawsql", "<sql>"))


def find_pq_status_writes(file_path: Path) -> list[tuple[str, int, str, str]]:
    """Return (function, lineno, kind, value_repr) for PrintQueueItem.status writes."""
    try:
        tree = ast.parse(file_path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    results = []
    seen = set()
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        scanner = PrintQueueStatusWriteScanner()
        scanner.scan(func)
        for lineno, kind, value in scanner.findings:
            # ctor/bulk/rawsql findings inside nested functions are collected
            # by both the outer and inner pass; keep one attribution only
            key = (lineno, kind, value)
            if key not in seen:
                seen.add(key)
                results.append((func.name, lineno, kind, value))
    return results


class TestPrintQueueStatusFence:
    """Fence: every PrintQueueItem.status write must be allowlisted with polarity."""

    def test_all_status_writes_are_allowlisted(self):
        found: dict[tuple[str, str, str, str], list[int]] = {}
        for py_file in get_python_files(BACKEND_DIR):
            rel = py_file.relative_to(BACKEND_DIR).as_posix()
            for func, lineno, kind, value in find_pq_status_writes(py_file):
                found.setdefault((rel, func, kind, value), []).append(lineno)

        errors = []
        for key, linenos in sorted(found.items()):
            allowed = ALLOWED_PQ_STATUS_WRITES.get(key)
            if allowed is None:
                errors.append(
                    f"UNREVIEWED write site: {key[0]}:{sorted(linenos)} in {key[1]}() "
                    f"[{key[2]} -> {key[3]}] — review its CAS/FORCE polarity and add "
                    f"it to ALLOWED_PQ_STATUS_WRITES (or route it through printer_lifecycle)."
                )
            elif len(linenos) > allowed[0]:
                errors.append(
                    f"NEW write site(s): {key[0]} in {key[1]}() [{key[2]} -> {key[3]}] "
                    f"found {len(linenos)} at lines {sorted(linenos)}, allowlist permits {allowed[0]}."
                )
        for key, (count, polarity) in sorted(ALLOWED_PQ_STATUS_WRITES.items()):
            n_found = len(found.get(key, []))
            if n_found < count:
                errors.append(
                    f"STALE allowlist entry: {key} [{polarity}] expects {count} site(s), found {n_found} "
                    f"— if the write moved into printer_lifecycle, shrink/remove the entry."
                )

        if errors:
            pytest.fail("print_queue.status write fence violations:\n  " + "\n  ".join(errors))


# ---------------------------------------------------------------------------
# Gcode-state vocabulary fence (phase 3)
# ---------------------------------------------------------------------------

GCODE_STATE_VOCAB = {"IDLE", "FINISH", "FAILED", "RUNNING", "PAUSE", "PREPARE", "SLICING"}

# (path relative to backend/app, function, sorted literal values) -> (count, note)
# Literal membership sets over the gcode-state vocabulary re-encode a busy/idle
# judgment; new ones should use the printer_lifecycle constants/predicates
# instead. Single-state equality (== "PAUSE") is legitimate and NOT fenced.
ALLOWED_GCODE_STATE_LITERALS = {
    ("main.py", "_reconciled_outcome", ("FAILED", "FINISH")): (1, "known outcome for same job"),
    ("main.py", "_sd_files_in_use", ("", "FAILED", "FINISH", "IDLE", "UNKNOWN")): (
        1,
        "protect SD files while state is uncertain",
    ),
    ("services/bambu_mqtt.py", "_check_unconfirmed_skips", ("PAUSE", "RUNNING")): (1, "skip command verification"),
    ("services/notify_live_activities.py", "content", ("PREPARE", "SLICING")): (1, "notification presentation"),
    ("services/notify_widgets.py", "widget_content", ("PREPARE", "PRINTING", "RUNNING", "SLICING")): (
        1,
        "widget presentation",
    ),
    ("services/octoeverywhere_detection.py", "_poll_once", ("FAILED", "FINISH", "IDLE")): (
        1,
        "detection session ended",
    ),
    ("services/wled.py", "_applicable_wled_statuses", ("FAILED", "FINISH", "IDLE")): (1, "lighting presentation"),
    ("services/wled.py", "_applicable_wled_statuses", ("PREPARE", "SLICING")): (1, "lighting presentation"),
    ("services/wled.py", "handle_status", ("PREPARE", "PRINTING", "RUNNING", "SLICING")): (1, "lighting presentation"),
    # UI serialization of "is a print in progress" for status endpoints — pure
    # display, not a dispatch/requeue judgment.
    ("api/routes/printers.py", "_printer_status", ("PAUSE", "RUNNING")): (2, "UI serialization"),
    ("api/routes/printers.py", "get_printable_objects", ("PAUSE", "RUNNING")): (1, "skip-objects guard"),
    # Plate-clear ack: FINISH/FAILED is the "post-print" condition, a different
    # state machine (printers table) — explicitly out of phase-3 scope.
    ("api/routes/printers.py", "clear_plate", ("FAILED", "FINISH")): (1, "plate-clear gate"),
    # Completion-detection edge latches — the state machine that PRODUCES the
    # events the lifecycle predicates consume; stays in bambu_mqtt by design.
    ("services/bambu_mqtt.py", "_update_state", ("FAILED", "FINISH")): (2, "completion edges"),
    ("services/bambu_mqtt.py", "_update_state", ("PREPARE", "SLICING")): (1, "pre-print failure #1111"),
    ("services/printer_manager.py", "get_derived_status_name", ("PAUSE", "RUNNING")): (1, "UI status name"),
    ("services/printer_manager.py", "printer_state_to_dict", ("PAUSE", "RUNNING")): (1, "UI serialization"),
}


def find_gcode_state_literals(file_path: Path) -> list[tuple[str, int, tuple[str, ...]]]:
    """Return (function, lineno, sorted_values) for `x in ("RUNNING", ...)`-style
    membership tests whose literal container holds >=2 gcode-state words."""
    try:
        tree = ast.parse(file_path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []

    func_of: dict[ast.AST, str] = {}

    def _assign(node: ast.AST, fn: str) -> None:
        for child in ast.iter_child_nodes(node):
            child_fn = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            func_of[child] = child_fn
            _assign(child, child_fn)

    _assign(tree, "<module>")

    results = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)):
            continue
        for comp in node.comparators:
            elts = None
            if isinstance(comp, (ast.Tuple, ast.List, ast.Set)):
                elts = comp.elts
            elif (
                isinstance(comp, ast.Call)
                and isinstance(comp.func, ast.Name)
                and comp.func.id == "frozenset"
                and comp.args
                and isinstance(comp.args[0], (ast.Tuple, ast.List, ast.Set))
            ):
                elts = comp.args[0].elts
            if not elts:
                continue
            values = sorted(e.value for e in elts if isinstance(e, ast.Constant) and isinstance(e.value, str))
            if len({v.upper() for v in values} & GCODE_STATE_VOCAB) >= 2:
                results.append((func_of.get(node, "<module>"), node.lineno, tuple(values)))
    return results


class TestGcodeStateVocabularyFence:
    """Fence: literal gcode-state membership sets outside printer_lifecycle
    must be allowlisted. New busy/idle judgments belong in printer_lifecycle
    (TERMINAL_GCODE_STATES / ACTIVE_PRINT_STATES or a named predicate) — a
    fresh literal set smuggled in by an upstream merge re-scatters exactly
    the judgment logic phase 3 centralised."""

    def test_all_state_literal_sets_are_allowlisted(self):
        found: dict[tuple[str, str, tuple[str, ...]], list[int]] = {}
        for py_file in get_python_files(BACKEND_DIR):
            rel = py_file.relative_to(BACKEND_DIR).as_posix()
            if rel == "services/printer_lifecycle.py":
                continue  # the vocabulary's single home
            for func, lineno, values in find_gcode_state_literals(py_file):
                found.setdefault((rel, func, values), []).append(lineno)

        errors = []
        for key, linenos in sorted(found.items()):
            allowed = ALLOWED_GCODE_STATE_LITERALS.get(key)
            if allowed is None:
                errors.append(
                    f"UNREVIEWED state-set literal: {key[0]}:{sorted(linenos)} in {key[1]}() "
                    f"{key[2]} — use printer_lifecycle constants/predicates, or review and "
                    f"add it to ALLOWED_GCODE_STATE_LITERALS."
                )
            elif len(linenos) > allowed[0]:
                errors.append(
                    f"NEW state-set literal(s): {key[0]} in {key[1]}() {key[2]} "
                    f"found {len(linenos)} at lines {sorted(linenos)}, allowlist permits {allowed[0]}."
                )
        for key, (count, note) in sorted(ALLOWED_GCODE_STATE_LITERALS.items()):
            n_found = len(found.get(key, []))
            if n_found < count:
                errors.append(
                    f"STALE allowlist entry: {key} [{note}] expects {count} site(s), found {n_found} "
                    f"— shrink/remove the entry."
                )

        if errors:
            pytest.fail("gcode-state vocabulary fence violations:\n  " + "\n  ".join(errors))


class TestLogErrorPatterns:
    """Tests that use log capture to detect runtime errors."""

    def test_mqtt_message_processing_no_errors(self, capture_logs):
        """Test that MQTT message processing doesn't log errors."""
        from backend.app.services.bambu_mqtt import BambuMQTTClient

        client = BambuMQTTClient(
            ip_address="192.168.1.100",
            serial_number="TEST123",
            access_code="12345678",
        )
        client.on_print_start = lambda data: None
        client.on_print_complete = lambda data: None

        # Process a realistic print lifecycle
        messages = [
            {"print": {"gcode_state": "RUNNING", "gcode_file": "/test.gcode", "subtask_name": "Test"}},
            {"print": {"gcode_state": "RUNNING", "gcode_file": "/test.gcode", "mc_percent": 50}},
            {"print": {"gcode_state": "FINISH", "gcode_file": "/test.gcode", "subtask_name": "Test"}},
        ]

        for msg in messages:
            client._process_message(msg)

        assert not capture_logs.has_errors(), f"Errors during MQTT processing:\n{capture_logs.format_errors()}"


def _load_all_models():
    """Import every model module and return the declarative Base.

    The package __init__ does not import every model module; without this a
    table outside it would never be checked.
    """
    import importlib
    import pkgutil

    import backend.app.models
    from backend.app.core.database import Base

    for module in pkgutil.iter_modules(backend.app.models.__path__):
        importlib.import_module(f"backend.app.models.{module.name}")
    return Base


class TestDateTimeColumns:
    """No model column may be DateTime(timezone=True).

    On PostgreSQL every bound datetime reaches asyncpg naive (the engine strips
    tzinfo), and asyncpg reads a naive value for a timestamptz bind as
    process-local time. With TZ set on the host such a column is stored shifted
    by the UTC offset. Every column is plain DateTime holding naive UTC.
    """

    def test_no_timezone_aware_datetime_columns(self):
        from sqlalchemy import DateTime

        Base = _load_all_models()
        offenders = [
            f"{table.name}.{column.name}"
            for table in Base.metadata.sorted_tables
            for column in table.columns
            if isinstance(column.type, DateTime) and column.type.timezone
        ]
        assert not offenders, f"DateTime(timezone=True) columns: {offenders}"


class TestMappedColumns:
    """Every model column is declared with Mapped[], and its type says whether it can be NULL.

    A column assigned as ``x = Column(...)`` reaches the type checker as a
    Column, not as the value it holds, so every use of it is unchecked (or a
    false error in the type-check baseline). And a Mapped[] annotation that
    disagrees with the column's nullability lies to every reader: Mapped[str]
    on a nullable column hides the None the code must handle; Mapped[str | None]
    on a NOT NULL column asks for checks that can never matter.
    """

    def test_columns_are_mapped_and_nullability_matches(self):
        import typing

        Base = _load_all_models()
        models = {mapper.class_.__name__: mapper.class_ for mapper in Base.registry.mappers}
        legacy, mismatched = [], []
        for mapper in Base.registry.mappers:
            hints: dict = {}
            for klass in reversed(mapper.class_.__mro__):
                hints.update(typing.get_type_hints(klass, localns=models))
            for column in mapper.local_table.columns:
                if column.primary_key:
                    continue
                key = mapper.get_property_by_column(column).key
                name = f"{mapper.class_.__name__}.{key}"
                hint = hints.get(key)
                if hint is None:
                    legacy.append(name)
                    continue
                optional = type(None) in typing.get_args(typing.get_args(hint)[0])
                if optional != column.nullable:
                    mismatched.append(
                        f"{name}: annotated {'optional' if optional else 'required'}, "
                        f"column {'nullable' if column.nullable else 'NOT NULL'}"
                    )
        assert not legacy, f"declare these with Mapped[...] = mapped_column(...): {legacy}"
        assert not mismatched, f"Mapped[] annotation disagrees with the column: {mismatched}"
