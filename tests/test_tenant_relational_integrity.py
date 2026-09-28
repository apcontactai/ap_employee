from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.domain.models import Invoice, Vendor


COMPOSITE_TENANT_CONSTRAINTS = {
    "invoices": {
        "fk_invoices_vendor_organization",
        "fk_invoices_legal_entity_organization",
        "fk_invoices_current_version_same_invoice",
    },
    "invoice_versions": {
        "fk_invoice_versions_invoice_organization",
        "fk_invoice_versions_vendor_organization",
        "fk_invoice_versions_supersedes_same_invoice",
        "fk_invoice_versions_source_extraction_same_invoice",
    },
    "invoice_line_versions": {
        "fk_invoice_line_versions_version_organization",
    },
    "document_links": {
        "fk_document_links_document_organization",
        "fk_document_links_invoice_organization",
    },
    "invoice_validations": {
        "fk_invoice_validations_invoice_organization",
        "fk_invoice_validations_source_version_same_invoice",
    },
    "invoice_extractions": {
        "fk_invoice_extractions_invoice_organization",
        "fk_invoice_extractions_document_link",
    },
    "extraction_fields": {
        "fk_extraction_fields_attempt_organization",
    },
    "evidence_anchors": {
        "fk_evidence_anchors_field_organization",
    },
    "invoice_reconciliations": {
        "fk_invoice_reconciliations_invoice_organization",
        "fk_invoice_reconciliations_extraction_same_invoice",
        "fk_invoice_reconciliations_source_version_same_invoice",
    },
    "ap_work_items": {
        "fk_ap_work_items_employee_organization",
        "fk_ap_work_items_invoice_organization",
    },
    "ap_tasks": {
        "fk_ap_tasks_work_item_organization",
        "fk_ap_tasks_employee_organization",
    },
    "employee_actions": {
        "fk_employee_actions_employee_organization",
        "fk_employee_actions_work_item_organization",
        "fk_employee_actions_task_organization",
    },
    "ap_exceptions": {
        "fk_ap_exceptions_work_item_organization",
        "fk_ap_exceptions_invoice_organization",
    },
}


def test_orm_declares_all_current_composite_tenant_relationships():
    from app.db.base import Base

    for table_name, expected in COMPOSITE_TENANT_CONSTRAINTS.items():
        table = Base.metadata.tables[table_name]
        actual = {constraint.name for constraint in table.foreign_key_constraints}
        assert expected.issubset(actual)
        for constraint in table.foreign_key_constraints:
            if constraint.name in expected:
                assert [element.parent.name for element in constraint.elements][-1] == (
                    "organization_id"
                )
                assert [element.column.name for element in constraint.elements][-1] == (
                    "organization_id"
                )


def test_database_rejects_cross_tenant_invoice_vendor_relationship(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        other_vendor = Vendor(
            organization_id=seeded_tenant.organization_two_id,
            name=f"Other-{uuid4()}",
        )
        db.add(other_vendor)
        db.flush()
        db.add(
            Invoice(
                organization_id=seeded_tenant.organization_one_id,
                vendor_id=other_vendor.id,
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
