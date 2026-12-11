"""PostgreSQL schema initialization must not execute DDL on every request."""
import unittest
from unittest.mock import patch

from backend.app import saas_api


class FakePostgresConnection:
    is_postgres = True

    def __init__(self, fail_first=False):
        self.statements = []
        self.fail_first = fail_first

    def execute(self, statement, params=None):
        self.statements.append(statement)
        if self.fail_first:
            self.fail_first = False
            raise RuntimeError("simulated migration failure")
        return self

    def close(self):
        pass


class PostgresSchemaInitCacheTests(unittest.TestCase):
    def setUp(self):
        self.previous_ready_url = saas_api._POSTGRES_SCHEMA_READY_URL
        saas_api._POSTGRES_SCHEMA_READY_URL = None

    def tearDown(self):
        saas_api._POSTGRES_SCHEMA_READY_URL = self.previous_ready_url

    def test_base_schema_ddl_runs_once_per_database_per_worker(self):
        first = FakePostgresConnection()
        second = FakePostgresConnection()
        with patch.object(saas_api, "DB_URL", "postgresql://test/db-a"), \
             patch.object(saas_api, "_conn", side_effect=[first, second]):
            self.assertIs(saas_api.init_db(), first)
            self.assertIs(saas_api.init_db(), second)

        self.assertEqual(len(first.statements), 9)
        self.assertEqual(second.statements, [])
        self.assertEqual(saas_api._POSTGRES_SCHEMA_READY_URL, "postgresql://test/db-a")

    def test_different_database_url_gets_its_own_schema_initialization(self):
        first = FakePostgresConnection()
        second = FakePostgresConnection()
        with patch.object(saas_api, "_conn", side_effect=[first, second]):
            with patch.object(saas_api, "DB_URL", "postgresql://test/db-a"):
                saas_api.init_db()
            with patch.object(saas_api, "DB_URL", "postgresql://test/db-b"):
                saas_api.init_db()

        self.assertEqual(len(first.statements), 9)
        self.assertEqual(len(second.statements), 9)
        self.assertEqual(saas_api._POSTGRES_SCHEMA_READY_URL, "postgresql://test/db-b")

    def test_failed_migration_is_not_cached_and_is_retried(self):
        failed = FakePostgresConnection(fail_first=True)
        recovered = FakePostgresConnection()
        with patch.object(saas_api, "DB_URL", "postgresql://test/retry"), \
             patch.object(saas_api, "_conn", side_effect=[failed, recovered]):
            with self.assertRaisesRegex(RuntimeError, "simulated migration failure"):
                saas_api.init_db()
            saas_api.init_db()

        self.assertEqual(len(failed.statements), 1)
        self.assertEqual(len(recovered.statements), 9)
        self.assertEqual(saas_api._POSTGRES_SCHEMA_READY_URL, "postgresql://test/retry")


if __name__ == "__main__":
    unittest.main()
