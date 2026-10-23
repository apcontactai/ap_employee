from enum import Enum


class PermissionCode(str, Enum):
    VENDOR_READ = "vendor.read"
    VENDOR_CREATE = "vendor.create"
    INVOICE_READ = "invoice.read"
    INVOICE_CREATE = "invoice.create"
    INVOICE_CORRECT = "invoice.correct"
    INVOICE_PROCESS = "invoice.process"
    INVOICE_REVIEW = "invoice.review"
    INVOICE_COMPLETE = "invoice.complete"
    DOCUMENT_READ = "document.read"
    DOCUMENT_UPLOAD = "document.upload"
    # RBAC prerequisite only; not M9 policy/limits/SoD/version-bound authority.
    APPROVAL_DECIDE = "approval.decide"
    EMPLOYEE_CAPABILITIES_MANAGE = "employee.capabilities.manage"


DEVELOPMENT_OPERATIONAL_PERMISSIONS = frozenset({
    PermissionCode.VENDOR_READ, PermissionCode.VENDOR_CREATE,
    PermissionCode.INVOICE_READ, PermissionCode.INVOICE_CREATE,
    PermissionCode.INVOICE_CORRECT, PermissionCode.INVOICE_PROCESS,
    PermissionCode.INVOICE_REVIEW, PermissionCode.DOCUMENT_READ,
    PermissionCode.DOCUMENT_UPLOAD,
})
