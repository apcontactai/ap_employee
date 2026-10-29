-- Slice 5 schema; independent acceptance pending. No role creation, primary operations or fabricated history.


CREATE TABLE email_intake_routes (
	id UUID NOT NULL,
	organization_id UUID NOT NULL,
	processor_service_identity_id UUID NOT NULL,
	provider VARCHAR(80) NOT NULL,
	adapter VARCHAR(20) NOT NULL,
	mailbox_identity VARCHAR(255) NOT NULL,
	inbound_address VARCHAR(320) NOT NULL,
	status VARCHAR(16) NOT NULL,
	discovery_epoch VARCHAR(64),
	discovery_cursor BIGINT NOT NULL,
	reconciliation_required BOOLEAN NOT NULL,
	source_retention_confirmed BOOLEAN NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_email_route_tenant UNIQUE (id, organization_id),
	FOREIGN KEY(processor_service_identity_id, organization_id) REFERENCES service_identities (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_email_route_status CHECK (status IN ('ACTIVE','DRAINING','INACTIVE')),
	CONSTRAINT ck_email_route_identity CHECK (adapter='IMAP' AND length(trim(provider))>0 AND length(trim(mailbox_identity))>0 AND length(trim(inbound_address))>0 AND discovery_cursor BETWEEN 0 AND 4294967295),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE RESTRICT,
	UNIQUE (mailbox_identity),
	UNIQUE (inbound_address)
)

;


CREATE TABLE inbound_messages (
	id UUID NOT NULL,
	organization_id UUID NOT NULL,
	route_id UUID NOT NULL,
	transport_epoch VARCHAR(64) NOT NULL,
	provider_message_id VARCHAR(64) NOT NULL,
	correlation_id UUID NOT NULL,
	received_service_identity_id UUID NOT NULL,
	provider_received_at TIMESTAMP WITH TIME ZONE,
	received_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	source_reference VARCHAR(255) NOT NULL,
	context JSON,
	plan_sha256 VARCHAR(64),
	parsed_at TIMESTAMP WITH TIME ZONE,
	initial_job_id UUID NOT NULL,
	current_job_id UUID NOT NULL,
	recovery_generation INTEGER NOT NULL,
	outcome_code VARCHAR(48),
	PRIMARY KEY (id),
	CONSTRAINT uq_inbound_message_tenant UNIQUE (id, organization_id),
	CONSTRAINT uq_email_transport UNIQUE (route_id, transport_epoch, provider_message_id),
	FOREIGN KEY(route_id, organization_id) REFERENCES email_intake_routes (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(received_service_identity_id, organization_id) REFERENCES service_identities (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(initial_job_id, organization_id) REFERENCES background_jobs (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(current_job_id, organization_id) REFERENCES background_jobs (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_inbound_identity CHECK (recovery_generation BETWEEN 0 AND 100 AND length(transport_epoch) BETWEEN 1 AND 64 AND length(provider_message_id) BETWEEN 1 AND 64),
	CONSTRAINT ck_inbound_plan CHECK ((parsed_at IS NULL AND plan_sha256 IS NULL AND context IS NULL) OR (parsed_at IS NOT NULL AND length(plan_sha256)=64 AND context IS NOT NULL)),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE RESTRICT
)

;

CREATE INDEX ix_inbound_recent ON inbound_messages (organization_id, received_at, id);


CREATE TABLE inbound_message_parts (
	id UUID NOT NULL,
	organization_id UUID NOT NULL,
	inbound_message_id UUID NOT NULL,
	part_path VARCHAR(128) NOT NULL,
	part_order INTEGER NOT NULL,
	filename VARCHAR(255) NOT NULL,
	claimed_content_type VARCHAR(100) NOT NULL,
	content_disposition VARCHAR(40),
	content_id VARCHAR(255),
	provider_part_id VARCHAR(128),
	size_bytes INTEGER NOT NULL,
	disposition VARCHAR(48) NOT NULL,
	candidate_ordinal INTEGER,
	intake_attachment_id UUID,
	PRIMARY KEY (id),
	CONSTRAINT uq_inbound_part_path UNIQUE (inbound_message_id, part_path),
	CONSTRAINT uq_inbound_part_order UNIQUE (inbound_message_id, part_order),
	FOREIGN KEY(inbound_message_id, organization_id) REFERENCES inbound_messages (id, organization_id) ON DELETE RESTRICT,
	FOREIGN KEY(intake_attachment_id, organization_id) REFERENCES intake_attachments (id, organization_id) ON DELETE RESTRICT,
	CONSTRAINT ck_inbound_part_bounds CHECK (part_order BETWEEN 1 AND 100 AND size_bytes BETWEEN 0 AND 75497472 AND length(part_path) BETWEEN 1 AND 128),
	CONSTRAINT ck_inbound_candidate CHECK (candidate_ordinal IS NULL OR candidate_ordinal BETWEEN 1 AND 10),
	FOREIGN KEY(organization_id) REFERENCES organizations (id) ON DELETE RESTRICT,
	UNIQUE (intake_attachment_id)
)

;
