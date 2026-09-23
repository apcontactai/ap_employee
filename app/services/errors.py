class ResourceNotFoundError(LookupError):
    pass


class InvalidInvoiceStatusTransition(ValueError):
    pass


class AuthoritativeInvoiceStateError(RuntimeError):
    """The stable invoice cannot resolve its authoritative current version."""

    pass
