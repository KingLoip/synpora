"""PostgreSQL schema migrations must not execute on every API request."""
import ast
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.app import saas_api


class FakePostgresConnection:
    is_postgres = True

    def __init__(self, fail_at=None):
        self.statements = []
        self.fail_at = fail_at

    def execute(self, statement, params=None):
        self.statements.append(statement)
        if self.fail_at == len(self.statements):
            raise RuntimeError("simulated migration failure")
        return self


class PostgresSchemaInitCacheTests(unittest.TestCase):
    def setUp(self):
        self.previous_ready = set(saas_api._POSTGRES_SCHEMA_READY)
        saas_api._POSTGRES_SCHEMA_READY.clear()

    def tearDown(self):
        saas_api._POSTGRES_SCHEMA_READY.clear()
        saas_api._POSTGRES_SCHEMA_READY.update(self.previous_ready)

    def test_schema_ddl_runs_once_per_schema_and_database(self):
        first = FakePostgresConnection()
        second = FakePostgresConnection()
        third = FakePostgresConnection()
        with patch.object(saas_api, "DB_URL", "postgresql://test/db-a"):
            self.assertTrue(saas_api._ensure_postgres_schema_once(first, "base", ["CREATE A", "ALTER A"]))
            self.assertTrue(saas_api._ensure_postgres_schema_once(second, "base", ["CREATE A", "ALTER A"]))
            self.assertTrue(saas_api._ensure_postgres_schema_once(third, "market", ["CREATE B"]))

        self.assertEqual(first.statements, ["CREATE A", "ALTER A"])
        self.assertEqual(second.statements, [])
        self.assertEqual(third.statements, ["CREATE B"])

    def test_different_database_url_gets_its_own_schema_initialization(self):
        first = FakePostgresConnection()
        second = FakePostgresConnection()
        with patch.object(saas_api, "DB_URL", "postgresql://test/db-a"):
            saas_api._ensure_postgres_schema_once(first, "base", ["CREATE A"])
        with patch.object(saas_api, "DB_URL", "postgresql://test/db-b"):
            saas_api._ensure_postgres_schema_once(second, "base", ["CREATE A"])

        self.assertEqual(first.statements, ["CREATE A"])
        self.assertEqual(second.statements, ["CREATE A"])

    def test_failed_migration_is_not_cached_and_can_be_retried(self):
        failed = FakePostgresConnection(fail_at=2)
        recovered = FakePostgresConnection()
        with patch.object(saas_api, "DB_URL", "postgresql://test/retry"):
            with self.assertRaisesRegex(RuntimeError, "simulated migration failure"):
                saas_api._ensure_postgres_schema_once(failed, "base", ["CREATE A", "ALTER A"])
            saas_api._ensure_postgres_schema_once(recovered, "base", ["CREATE A", "ALTER A"])

        self.assertEqual(failed.statements, ["CREATE A", "ALTER A"])
        self.assertEqual(recovered.statements, ["CREATE A", "ALTER A"])

    def test_all_postgres_schema_paths_use_the_one_time_guard(self):
        source = (Path(__file__).resolve().parents[1] / "saas_api.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        for function_name in ("init_db", "_ensure_market_table", "_ensure_learning_tables"):
            functions = [
                node for node in ast.walk(tree)
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == function_name
            ]
            self.assertTrue(functions, f"Missing function: {function_name}")
            calls = [
                node for node in ast.walk(functions[0])
                if isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "_ensure_postgres_schema_once"
            ]
            self.assertTrue(calls, f"{function_name} must use the PostgreSQL schema guard")

    def test_market_table_keeps_sqlite_gpu_power_migration(self):
        source = (Path(__file__).resolve().parents[1] / "saas_api.py").read_text(encoding="utf-8")
        self.assertIn('"gpu_l40s_power_kw"', source)


if __name__ == "__main__":
    unittest.main()
