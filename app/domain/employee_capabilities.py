"""Built-in V1 Employee capability definition; assignment is tenant-owned data."""

AP_DETERMINISTIC_CHECKS_KEY = "AP_DETERMINISTIC_CHECKS"
AP_DETERMINISTIC_CHECKS_VERSION = 1
AP_DETERMINISTIC_CHECKS_ACTIONS = frozenset({
    ("CHECK_DUPLICATE", 1),
    ("VALIDATE_INVOICE", 1),
})
