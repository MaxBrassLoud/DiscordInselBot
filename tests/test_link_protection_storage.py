from bot.core.link_protection_storage import is_missing_exact_table


class DatabaseError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def test_only_missing_exact_table_is_optional():
    assert is_missing_exact_table(DatabaseError("PGRST205", "Could not find table public.link_protection_exact_allow"))
    assert is_missing_exact_table(DatabaseError("42P01", "relation link_protection_exact_allow does not exist"))
    assert not is_missing_exact_table(DatabaseError("PGRST205", "Could not find another table"))
    assert not is_missing_exact_table(DatabaseError("42501", "permission denied for link_protection_exact_allow"))
    assert not is_missing_exact_table(RuntimeError("connection failed"))
