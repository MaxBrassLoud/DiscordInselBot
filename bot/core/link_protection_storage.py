"""Compatibility checks for the optional exact-link migration."""


def is_missing_exact_table(error: Exception) -> bool:
    """Only treat the missing exact-link table as an unapplied migration."""
    code = getattr(error, "code", None)
    if code not in ("PGRST205", "42P01"):
        return False
    return "link_protection_exact_allow" in str(error)
