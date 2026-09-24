class ResourceNotFoundError(LookupError):
    pass


class InvalidInvoiceStatusTransition(ValueError):
    pass


class AuthoritativeInvoiceStateError(RuntimeError):
    """The stable invoice cannot resolve its authoritative current version."""

    pass


class StaleInvoiceVersionError(RuntimeError):
    """The requested mutation was based on an obsolete aggregate version."""

    pass


class NoInvoiceCorrectionChangesError(ValueError):
    """A correction supplied no changes to authoritative invoice facts."""

    pass
