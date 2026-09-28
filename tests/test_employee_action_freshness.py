from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from app.domain.enums import (
    ActionStatus, EmployeeStatus, EmployeeType, WorkItemStatus, WorkItemType,
)
from app.domain.models import (
    APException, APWorkItem, Employee, EmployeeAction, Invoice,
    InvoiceValidation, InvoiceVersion, Vendor,
)
from app.services.employee_action_freshness import current_invoice_action_proof
from app.services.employee_actions import execute_registered_action
from app.services.employee_decisioning import interpret_action_result
from app.services.employee_planner import plan_next_action
from app.services.invoice import create_invoice


def _seed(db, tenant, *, number: str | None = None):
    organization_id = tenant.organization_one_id
    vendor = Vendor(organization_id=organization_id, name=f"Employee vendor {uuid4()}")
    db.add(vendor)
    db.flush()
    invoice = create_invoice(
        db, organization_id=organization_id, actor_user_id=tenant.user_one_id,
        vendor_id=vendor.id, invoice_number=number or str(uuid4()),
        invoice_date=date(2026, 9, 20), currency="INR",
        subtotal=Decimal("100"), tax=Decimal("18"), total=Decimal("118"),
    )
    employee = Employee(
        organization_id=organization_id, name="Freshness employee",
        employee_type=EmployeeType.ACCOUNTS_PAYABLE, status=EmployeeStatus.ACTIVE,
    )
    db.add(employee)
    db.flush()
    work_item = APWorkItem(
        organization_id=organization_id, employee_id=employee.id,
        invoice_id=invoice.id, work_type=WorkItemType.INVOICE,
        status=WorkItemStatus.WORKING,
    )
    db.add(work_item)
    db.commit()
    return invoice, vendor, work_item


def _execute(db, tenant, work_item, action_type):
    action = EmployeeAction(
        organization_id=tenant.organization_one_id,
        employee_id=work_item.employee_id, work_item_id=work_item.id,
        action_type=action_type, status=ActionStatus.PENDING,
    )
    db.add(action)
    db.commit()
    return execute_registered_action(
        db, organization_id=tenant.organization_one_id,
        actor_user_id=tenant.user_one_id, action_id=action.id,
    )


def _plan(db, tenant, work_item):
    return plan_next_action(
        db, organization_id=tenant.organization_one_id, work_item_id=work_item.id,
    )


def _interpret(db, tenant, action):
    return interpret_action_result(
        db, organization_id=tenant.organization_one_id,
        actor_user_id=tenant.user_one_id, action_id=action.id,
    )


def _advance_authority(db, tenant, invoice, origin, *, invoice_number=None):
    previous = db.get(InvoiceVersion, invoice.current_version_id)
    replacement = InvoiceVersion(
        organization_id=tenant.organization_one_id, invoice_id=invoice.id,
        version_number=previous.version_number + 1,
        supersedes_version_id=previous.id, origin=origin,
        vendor_id=previous.vendor_id,
        invoice_number=invoice_number or previous.invoice_number,
        invoice_date=previous.invoice_date, currency=previous.currency,
        subtotal=previous.subtotal, tax=previous.tax, total=previous.total,
        created_by_actor_type="HUMAN", created_by_user_id=tenant.user_one_id,
        reason="Test authority movement",
    )
    db.add(replacement)
    db.flush()
    invoice.current_version_id = replacement.id
    db.commit()
    return replacement


def test_new_action_outputs_bind_version_and_current_proof(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        invoice, _, item = _seed(db, seeded_tenant)
        duplicate = _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        assert duplicate.output_data["source_invoice_version_id"] == str(invoice.current_version_id)
        assert current_invoice_action_proof(db, action=duplicate)
        assert _plan(db, seeded_tenant, item).action_type == "VALIDATE_INVOICE"
        assert _interpret(db, seeded_tenant, duplicate)["decision"] == "CONTINUE"

        validation_action = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        assert validation_action.output_data["source_invoice_version_id"] == str(invoice.current_version_id)
        validation = db.get(InvoiceValidation, UUID(validation_action.output_data["validation_id"]))
        assert validation.source_invoice_version_id == invoice.current_version_id
        assert current_invoice_action_proof(db, action=validation_action)
        assert _interpret(db, seeded_tenant, validation_action)["decision"] == "CONTINUE"
        assert _plan(db, seeded_tenant, item) is None


def test_authority_movement_replans_and_rejects_old_actions(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        invoice, _, item = _seed(db, seeded_tenant)
        duplicate = _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        validation = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        old_source = validation.output_data["source_invoice_version_id"]
        replacement = _advance_authority(db, seeded_tenant, invoice, "HUMAN_CORRECTION")
        assert str(replacement.id) != old_source
        assert _plan(db, seeded_tenant, item).action_type == "CHECK_DUPLICATE"
        for action in (duplicate, validation):
            assert not current_invoice_action_proof(db, action=action)
            decision = _interpret(db, seeded_tenant, action)
            assert decision["continue_processing"] is False
            assert decision["exception_created"] is False
        assert db.scalar(select(APException.id)) is None
        assert db.get(EmployeeAction, validation.id).output_data["source_invoice_version_id"] == old_source


@pytest.mark.parametrize("bad_source", [None, "not-a-uuid", str(uuid4())])
def test_legacy_or_malformed_output_fails_closed(api_context, seeded_tenant, bad_source):
    with api_context.session_factory() as db:
        _, _, item = _seed(db, seeded_tenant)
        action = _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        output = dict(action.output_data)
        if bad_source is None:
            output.pop("source_invoice_version_id")
        else:
            output["source_invoice_version_id"] = bad_source
        action.output_data = output
        db.commit()
        assert _plan(db, seeded_tenant, item).action_type == "CHECK_DUPLICATE"
        assert _interpret(db, seeded_tenant, action)["continue_processing"] is False
        assert db.scalar(select(APException.id)) is None


def test_validation_reference_must_match_invoice_tenant_and_version(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        invoice, vendor, item = _seed(db, seeded_tenant)
        _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        action = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        other = create_invoice(
            db, organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id, vendor_id=vendor.id,
            invoice_number=str(uuid4()), invoice_date=date(2026, 9, 20),
            currency="INR", subtotal=Decimal("100"), tax=Decimal("18"),
            total=Decimal("118"),
        )
        wrong = InvoiceValidation(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=other.id, source_invoice_version_id=other.current_version_id,
            passed_checks=[], failed_checks=[], warnings=[],
        )
        db.add(wrong)
        db.commit()
        action.output_data = {**action.output_data, "validation_id": str(wrong.id)}
        db.commit()
        assert not current_invoice_action_proof(db, action=action)
        assert _plan(db, seeded_tenant, item).action_type == "VALIDATE_INVOICE"
        assert _interpret(db, seeded_tenant, action)["continue_processing"] is False


def test_new_duplicate_prevents_old_clearance(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        invoice, vendor, item = _seed(db, seeded_tenant)
        action = _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        validation_action = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        assert action.output_data["duplicate_found"] is False
        assert validation_action.output_data["is_valid"] is True
        create_invoice(
            db, organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id, vendor_id=vendor.id,
            invoice_number=db.get(InvoiceVersion, invoice.current_version_id).invoice_number,
            invoice_date=date(2026, 9, 20), currency="INR",
            subtotal=Decimal("100"), tax=Decimal("18"), total=Decimal("118"),
        )
        assert _plan(db, seeded_tenant, item).action_type == "CHECK_DUPLICATE"
        decision = _interpret(db, seeded_tenant, action)
        assert decision["continue_processing"] is False
        assert decision["exception_created"] is False
        assert _interpret(db, seeded_tenant, validation_action)["continue_processing"] is False


def test_disappearing_duplicate_replans_failed_validation_without_rewriting_history(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        invoice, vendor, item = _seed(db, seeded_tenant)
        duplicate = create_invoice(
            db, organization_id=seeded_tenant.organization_one_id,
            actor_user_id=seeded_tenant.user_one_id, vendor_id=vendor.id,
            invoice_number=db.get(InvoiceVersion, invoice.current_version_id).invoice_number,
            invoice_date=date(2026, 9, 20), currency="INR",
            subtotal=Decimal("100"), tax=Decimal("18"), total=Decimal("118"),
        )
        _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        old_action = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        old_validation = db.get(
            InvoiceValidation, UUID(old_action.output_data["validation_id"])
        )
        old_failed_checks = list(old_validation.failed_checks)
        source_id = invoice.current_version_id
        assert old_action.output_data["is_valid"] is False
        assert [check["code"] for check in old_failed_checks] == ["duplicate_invoice"]
        assert current_invoice_action_proof(db, action=old_action)

        _advance_authority(
            db, seeded_tenant, duplicate, "HUMAN_CORRECTION",
            invoice_number=f"moved-{uuid4()}",
        )
        assert invoice.current_version_id == source_id
        assert not current_invoice_action_proof(db, action=old_action)
        decision = _interpret(db, seeded_tenant, old_action)
        assert decision["continue_processing"] is False
        assert decision["exception_created"] is False

        clean_check = _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        assert clean_check.output_data["duplicate_found"] is False
        assert _plan(db, seeded_tenant, item).action_type == "VALIDATE_INVOICE"
        new_action = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        assert new_action.output_data["is_valid"] is True
        assert new_action.output_data["validation_id"] != str(old_validation.id)
        db.refresh(old_validation)
        assert old_validation.source_invoice_version_id == source_id
        assert old_validation.failed_checks == old_failed_checks
        assert db.get(EmployeeAction, old_action.id).output_data["is_valid"] is False


@pytest.mark.parametrize("action_type", ["CHECK_DUPLICATE", "VALIDATE_INVOICE"])
def test_handler_reloads_version_after_start_commit(
    api_context, seeded_tenant, monkeypatch, action_type,
):
    from app.services import employee_actions

    with api_context.session_factory() as db:
        invoice, _, item = _seed(db, seeded_tenant)
        first = invoice.current_version_id
        original_start = employee_actions.start_action

        def move_after_start(*args, **kwargs):
            action = original_start(*args, **kwargs)
            _advance_authority(db, seeded_tenant, invoice, "HUMAN_CORRECTION")
            return action

        monkeypatch.setattr(employee_actions, "start_action", move_after_start)
        action = _execute(db, seeded_tenant, item, action_type)
        assert action.status == ActionStatus.COMPLETED
        assert action.output_data["source_invoice_version_id"] == str(invoice.current_version_id)
        assert action.output_data["source_invoice_version_id"] != str(first)
        if action_type == "VALIDATE_INVOICE":
            validation = db.get(
                InvoiceValidation, UUID(action.output_data["validation_id"])
            )
            assert validation.source_invoice_version_id == invoice.current_version_id


def test_cross_tenant_validation_reference_cannot_prove_work(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        _, _, item = _seed(db, seeded_tenant)
        _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        action = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        other_vendor = Vendor(
            organization_id=seeded_tenant.organization_two_id,
            name=f"Other tenant vendor {uuid4()}",
        )
        db.add(other_vendor)
        db.flush()
        other_invoice = create_invoice(
            db, organization_id=seeded_tenant.organization_two_id,
            actor_user_id=seeded_tenant.user_two_id, vendor_id=other_vendor.id,
            invoice_number=str(uuid4()), invoice_date=date(2026, 9, 20),
            currency="INR", subtotal=Decimal("100"), tax=Decimal("18"),
            total=Decimal("118"),
        )
        other_validation = InvoiceValidation(
            organization_id=seeded_tenant.organization_two_id,
            invoice_id=other_invoice.id,
            source_invoice_version_id=other_invoice.current_version_id,
            passed_checks=[], failed_checks=[], warnings=[],
        )
        db.add(other_validation)
        db.commit()
        action.output_data = {
            **action.output_data, "validation_id": str(other_validation.id)
        }
        db.commit()
        assert not current_invoice_action_proof(db, action=action)
        assert _interpret(db, seeded_tenant, action)["continue_processing"] is False


def test_same_invoice_validation_bound_to_old_version_cannot_prove_work(
    api_context, seeded_tenant,
):
    with api_context.session_factory() as db:
        invoice, _, item = _seed(db, seeded_tenant)
        old_validation = InvoiceValidation(
            organization_id=seeded_tenant.organization_one_id,
            invoice_id=invoice.id,
            source_invoice_version_id=invoice.current_version_id,
            passed_checks=[], failed_checks=[], warnings=[],
        )
        db.add(old_validation)
        db.commit()
        _advance_authority(db, seeded_tenant, invoice, "HUMAN_CORRECTION")
        _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        action = _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        action.output_data = {
            **action.output_data, "validation_id": str(old_validation.id)
        }
        db.commit()
        assert not current_invoice_action_proof(db, action=action)
        assert _plan(db, seeded_tenant, item).action_type == "VALIDATE_INVOICE"
        assert _interpret(db, seeded_tenant, action)["continue_processing"] is False


def test_unrelated_completed_action_behavior_is_unchanged(api_context, seeded_tenant):
    with api_context.session_factory() as db:
        _, _, item = _seed(db, seeded_tenant)
        _execute(db, seeded_tenant, item, "CHECK_DUPLICATE")
        _execute(db, seeded_tenant, item, "VALIDATE_INVOICE")
        item.status = WorkItemStatus.NEW
        db.commit()
        assert _plan(db, seeded_tenant, item).action_type == "INITIAL_INVOICE_PROCESSING"
        _execute(db, seeded_tenant, item, "INITIAL_INVOICE_PROCESSING")
        # The existing planner still offers this action while the item is NEW.
        assert _plan(db, seeded_tenant, item).action_type == "INITIAL_INVOICE_PROCESSING"
