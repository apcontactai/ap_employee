from enum import Enum


class MembershipStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class LegalEntityStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class RegistrationStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class InvoiceStatus(str, Enum):
    RECEIVED = "RECEIVED"
    PROCESSING = "PROCESSING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    READY_FOR_APPROVAL = "READY_FOR_APPROVAL"
    APPROVED = "APPROVED"
    COMPLETED = "COMPLETED"
    EXCEPTION = "EXCEPTION"

    # Legacy states retained so existing database rows and the original
    # validation endpoint remain readable during the V1 transition.
    VALIDATION_REQUIRED = "VALIDATION_REQUIRED"
    VALIDATED = "VALIDATED"


class ExtractionStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class DocumentSource(str, Enum):
    MANUAL_UPLOAD = "MANUAL_UPLOAD"
    EMAIL = "EMAIL"
    API_INTEGRATION = "API_INTEGRATION"
    LEGACY_UNKNOWN = "LEGACY_UNKNOWN"


class DocumentSecurityStatus(str, Enum):
    UNASSESSED = "UNASSESSED"


class EmployeeType(str, Enum):
    ACCOUNTS_PAYABLE = "ACCOUNTS_PAYABLE"


class EmployeeStatus(str, Enum):
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"
    DISABLED = "DISABLED"


class WorkItemType(str, Enum):
    INVOICE = "INVOICE"


class WorkItemStatus(str, Enum):
    NEW = "NEW"
    WORKING = "WORKING"
    WAITING_FOR_INFORMATION = "WAITING_FOR_INFORMATION"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    WAITING_FOR_HUMAN = "WAITING_FOR_HUMAN"
    READY_FOR_ACCOUNTING = "READY_FOR_ACCOUNTING"
    READY_FOR_PAYMENT = "READY_FOR_PAYMENT"
    PAYMENT_PENDING_AUTHORIZATION = "PAYMENT_PENDING_AUTHORIZATION"
    RECONCILING = "RECONCILING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TaskStatus(str, Enum):
    PENDING = "PENDING"
    WORKING = "WORKING"
    WAITING = "WAITING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class ActionStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"


class ExceptionType(str, Enum):
    EXTRACTION = "EXTRACTION"
    DUPLICATE = "DUPLICATE"
    PO_MISMATCH = "PO_MISMATCH"
    GRN_MISMATCH = "GRN_MISMATCH"
    GST = "GST"
    TDS = "TDS"
    VENDOR = "VENDOR"
    APPROVAL = "APPROVAL"
    ACCOUNTING = "ACCOUNTING"
    PAYMENT = "PAYMENT"
    SYSTEM = "SYSTEM"


class ExceptionSeverity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class ExceptionStatus(str, Enum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    WAITING = "WAITING"
    HUMAN_DECISION = "HUMAN_DECISION"
    RESOLVED = "RESOLVED"
    DISMISSED = "DISMISSED"


class PolicyType(str, Enum):
    APPROVAL = "APPROVAL"
    PO_VARIANCE = "PO_VARIANCE"
    VENDOR_COMMUNICATION = "VENDOR_COMMUNICATION"
    TDS = "TDS"
    PAYMENT = "PAYMENT"
    ACCOUNTING = "ACCOUNTING"
    GST = "GST"
    DUPLICATE = "DUPLICATE"


class PolicyStatus(str, Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
