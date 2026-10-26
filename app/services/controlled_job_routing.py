"""Deny generic API commands for conservatively identified controlled intent.

Worker authority is enforced independently in database functions. This read-only
guard also closes accidental use of older API-side ORM finalization helpers.
"""
from sqlalchemy import text


def reject_generic_controlled_job(db, job_id):
    if db.get_bind().dialect.name != 'postgresql':
        return
    if db.scalar(text("SELECT to_regclass('public.controlled_failure_observations')")) is None:
        return  # Accepted historical migrations retain their generic behavior.
    controlled = db.scalar(text("""
        SELECT EXISTS(SELECT 1 FROM public.background_jobs j WHERE j.id=:job AND (
          j.job_type IN ('DOCUMENT_SECURITY_SCAN','DOCUMENT_UNDERSTANDING') OR j.idempotency_key LIKE 'document-scan:%' OR j.idempotency_key LIKE 'document-understanding:%'
          OR
          j.idempotency_key LIKE 'employee-step:%'
          OR EXISTS(SELECT 1 FROM public.employee_actions a WHERE a.background_job_id=j.id)
          OR EXISTS(SELECT 1 FROM public.work_plan_revisions p WHERE p.correlation_id=j.correlation_id OR p.work_item_id::text=j.payload->>'work_item_id')
          OR EXISTS(SELECT 1 FROM public.ap_tasks t WHERE t.plan_revision_id IS NOT NULL AND t.work_item_id::text=j.payload->>'work_item_id')
          OR EXISTS(SELECT 1 FROM public.controlled_step_executions e JOIN public.background_job_runs r ON r.id=e.run_id WHERE r.job_id=j.id)
          OR EXISTS(SELECT 1 FROM public.controlled_failure_observations o WHERE o.job_id=j.id)))
    """), {'job': job_id})
    if controlled:
        raise RuntimeError('Controlled job requires protected database failure authority.')
