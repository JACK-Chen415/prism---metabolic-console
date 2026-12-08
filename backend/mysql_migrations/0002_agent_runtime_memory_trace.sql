ALTER TABLE chat_sessions
	ADD COLUMN rolling_summary TEXT NULL AFTER title,
	ADD COLUMN summary_until_message_id INTEGER NULL AFTER rolling_summary;

CREATE TABLE user_memories (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	category ENUM('PREFERENCE','DISLIKE','HABIT','GOAL','CLINICAL_NOTE') NOT NULL DEFAULT 'PREFERENCE',
	memory_key VARCHAR(120) NOT NULL,
	content TEXT NOT NULL,
	confidence FLOAT NOT NULL DEFAULT 0.9,
	source_session_id INTEGER NULL,
	is_active BOOL NOT NULL DEFAULT true,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	CONSTRAINT uq_user_memories_user_key UNIQUE (user_id, memory_key),
	CONSTRAINT fk_user_memories_user FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	CONSTRAINT fk_user_memories_source_session FOREIGN KEY(source_session_id) REFERENCES chat_sessions (id) ON DELETE SET NULL
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_user_memories_user_id ON user_memories (user_id);

CREATE TABLE agent_pending_actions (
	id VARCHAR(36) NOT NULL,
	user_id INTEGER NOT NULL,
	session_id INTEGER NULL,
	message_id INTEGER NULL,
	tool_name VARCHAR(80) NOT NULL,
	title VARCHAR(200) NOT NULL,
	summary TEXT NOT NULL,
	payload_json JSON NOT NULL,
	status ENUM('PENDING','CONFIRMED','REJECTED','EXPIRED') NOT NULL DEFAULT 'PENDING',
	result_json JSON NULL,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	resolved_at DATETIME(6) NULL,
	PRIMARY KEY (id),
	CONSTRAINT fk_agent_pending_actions_user FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	CONSTRAINT fk_agent_pending_actions_session FOREIGN KEY(session_id) REFERENCES chat_sessions (id) ON DELETE CASCADE,
	CONSTRAINT fk_agent_pending_actions_message FOREIGN KEY(message_id) REFERENCES chat_messages (id) ON DELETE SET NULL
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_agent_pending_actions_user_id ON agent_pending_actions (user_id);

CREATE INDEX ix_agent_pending_actions_session_id ON agent_pending_actions (session_id);

CREATE INDEX ix_agent_pending_actions_status ON agent_pending_actions (status);

CREATE TABLE agent_traces (
	id INTEGER NOT NULL AUTO_INCREMENT,
	request_id VARCHAR(64) NOT NULL,
	user_id INTEGER NOT NULL,
	session_id INTEGER NULL,
	message_id INTEGER NULL,
	model_name VARCHAR(120) NULL,
	steps_json JSON NOT NULL,
	prompt_tokens INTEGER NOT NULL DEFAULT 0,
	completion_tokens INTEGER NOT NULL DEFAULT 0,
	total_tokens INTEGER NOT NULL DEFAULT 0,
	total_ms FLOAT NOT NULL DEFAULT 0,
	guardrail_triggered BOOL NOT NULL DEFAULT false,
	status VARCHAR(40) NOT NULL DEFAULT 'completed',
	error_message TEXT NULL,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	CONSTRAINT fk_agent_traces_user FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	CONSTRAINT fk_agent_traces_session FOREIGN KEY(session_id) REFERENCES chat_sessions (id) ON DELETE SET NULL,
	CONSTRAINT fk_agent_traces_message FOREIGN KEY(message_id) REFERENCES chat_messages (id) ON DELETE SET NULL
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_agent_traces_request_id ON agent_traces (request_id);

CREATE INDEX ix_agent_traces_user_id ON agent_traces (user_id);

CREATE INDEX ix_agent_traces_session_id ON agent_traces (session_id);
