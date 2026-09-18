"""add ai employee foundation

Revision ID: 0006_employee_foundation
Revises: 0005_recon_unique
Create Date: 2026-09-15
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0006_employee_foundation"
down_revision: Union[str, None] = "0005_recon_unique"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "employees",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("employee_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column(
            "configuration",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_employees_organization_id",
        "employees",
        ["organization_id"],
    )
    op.create_index(
        "ix_employees_organization_type",
        "employees",
        ["organization_id", "employee_type"],
    )

    op.create_table(
        "ap_work_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=True),
        sa.Column("work_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=100), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=100), nullable=True),
        sa.Column("source_reference", sa.String(length=512), nullable=True),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "waiting_since",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "next_action_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"],
            ["employees.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_ap_work_items_organization_id",
        "ap_work_items",
        ["organization_id"],
    )
    op.create_index(
        "ix_ap_work_items_employee_id",
        "ap_work_items",
        ["employee_id"],
    )
    op.create_index(
        "ix_ap_work_items_invoice_id",
        "ap_work_items",
        ["invoice_id"],
    )
    op.create_index(
        "ix_ap_work_items_org_status_priority",
        "ap_work_items",
        ["organization_id", "status", "priority"],
    )
    op.create_index(
        "ix_ap_work_items_employee_status",
        "ap_work_items",
        ["employee_id", "status"],
    )

    op.create_table(
        "ap_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("task_type", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("description", sa.String(length=2000), nullable=True),
        sa.Column(
            "input_data",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "result_data",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column("assigned_to_user_id", sa.Uuid(), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["ap_work_items.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"],
            ["employees.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_ap_tasks_organization_id",
        "ap_tasks",
        ["organization_id"],
    )
    op.create_index(
        "ix_ap_tasks_work_item_id",
        "ap_tasks",
        ["work_item_id"],
    )
    op.create_index(
        "ix_ap_tasks_employee_id",
        "ap_tasks",
        ["employee_id"],
    )
    op.create_index(
        "ix_ap_tasks_assigned_to_user_id",
        "ap_tasks",
        ["assigned_to_user_id"],
    )

    op.create_table(
        "employee_actions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("action_type", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column(
            "input_data",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "output_data",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "policy_evaluation",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "permission_evaluation",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "error_message",
            sa.String(length=2000),
            nullable=True,
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"],
            ["employees.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["ap_work_items.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["ap_tasks.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_employee_actions_organization_id",
        "employee_actions",
        ["organization_id"],
    )
    op.create_index(
        "ix_employee_actions_employee_id",
        "employee_actions",
        ["employee_id"],
    )
    op.create_index(
        "ix_employee_actions_work_item_id",
        "employee_actions",
        ["work_item_id"],
    )
    op.create_index(
        "ix_employee_actions_task_id",
        "employee_actions",
        ["task_id"],
    )

    op.create_table(
        "ap_exceptions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=True),
        sa.Column("exception_type", sa.String(length=50), nullable=False),
        sa.Column("severity", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("detected_by", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=4000), nullable=False),
        sa.Column(
            "evidence",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "recommended_action",
            sa.String(length=4000),
            nullable=True,
        ),
        sa.Column("assigned_to_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "opened_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "resolved_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("resolution", sa.String(length=4000), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["ap_work_items.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["invoices.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_ap_exceptions_organization_id",
        "ap_exceptions",
        ["organization_id"],
    )
    op.create_index(
        "ix_ap_exceptions_work_item_id",
        "ap_exceptions",
        ["work_item_id"],
    )
    op.create_index(
        "ix_ap_exceptions_invoice_id",
        "ap_exceptions",
        ["invoice_id"],
    )
    op.create_index(
        "ix_ap_exceptions_assigned_to_user_id",
        "ap_exceptions",
        ["assigned_to_user_id"],
    )

    op.create_table(
        "policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("policy_type", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column(
            "rules",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_policies_organization_id",
        "policies",
        ["organization_id"],
    )
    op.create_index(
        "ix_policies_organization_type_status",
        "policies",
        ["organization_id", "policy_type", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_policies_organization_type_status",
        table_name="policies",
    )
    op.drop_index(
        "ix_policies_organization_id",
        table_name="policies",
    )
    op.drop_table("policies")

    op.drop_index(
        "ix_ap_exceptions_assigned_to_user_id",
        table_name="ap_exceptions",
    )
    op.drop_index(
        "ix_ap_exceptions_invoice_id",
        table_name="ap_exceptions",
    )
    op.drop_index(
        "ix_ap_exceptions_work_item_id",
        table_name="ap_exceptions",
    )
    op.drop_index(
        "ix_ap_exceptions_organization_id",
        table_name="ap_exceptions",
    )
    op.drop_table("ap_exceptions")

    op.drop_index(
        "ix_employee_actions_task_id",
        table_name="employee_actions",
    )
    op.drop_index(
        "ix_employee_actions_work_item_id",
        table_name="employee_actions",
    )
    op.drop_index(
        "ix_employee_actions_employee_id",
        table_name="employee_actions",
    )
    op.drop_index(
        "ix_employee_actions_organization_id",
        table_name="employee_actions",
    )
    op.drop_table("employee_actions")

    op.drop_index(
        "ix_ap_tasks_assigned_to_user_id",
        table_name="ap_tasks",
    )
    op.drop_index(
        "ix_ap_tasks_employee_id",
        table_name="ap_tasks",
    )
    op.drop_index(
        "ix_ap_tasks_work_item_id",
        table_name="ap_tasks",
    )
    op.drop_index(
        "ix_ap_tasks_organization_id",
        table_name="ap_tasks",
    )
    op.drop_table("ap_tasks")

    op.drop_index(
        "ix_ap_work_items_employee_status",
        table_name="ap_work_items",
    )
    op.drop_index(
        "ix_ap_work_items_org_status_priority",
        table_name="ap_work_items",
    )
    op.drop_index(
        "ix_ap_work_items_invoice_id",
        table_name="ap_work_items",
    )
    op.drop_index(
        "ix_ap_work_items_employee_id",
        table_name="ap_work_items",
    )
    op.drop_index(
        "ix_ap_work_items_organization_id",
        table_name="ap_work_items",
    )
    op.drop_table("ap_work_items")

    op.drop_index(
        "ix_employees_organization_type",
        table_name="employees",
    )
    op.drop_index(
        "ix_employees_organization_id",
        table_name="employees",
    )
    op.drop_table("employees")