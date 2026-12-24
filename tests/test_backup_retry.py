import errno
import unittest
from unittest.mock import MagicMock, patch

from bot.core.database_backup import _store_backup


class BackupRetryTests(unittest.TestCase):
    def test_retries_temporary_resource_error(self):
        client = MagicMock()
        execute = client.table.return_value.upsert.return_value.execute
        execute.side_effect = [OSError(errno.EAGAIN, "temporary"), None]
        with patch("bot.core.database_backup.time.sleep"):
            _store_backup(client, {"filename": "test.zip"})
        self.assertEqual(execute.call_count, 2)

    def test_does_not_retry_other_errors(self):
        client = MagicMock()
        client.table.return_value.upsert.return_value.execute.side_effect = ValueError("invalid")
        with self.assertRaises(ValueError):
            _store_backup(client, {"filename": "test.zip"})
