CREATE TABLE diseases (
	id INTEGER NOT NULL AUTO_INCREMENT,
	disease_code VARCHAR(100) NOT NULL,
	name_zh VARCHAR(100) NOT NULL,
	aliases_json JSON NOT NULL,
	summary TEXT NOT NULL,
	risk_note TEXT,
	seed_version VARCHAR(50) NOT NULL,
	is_enabled BOOL NOT NULL,
	PRIMARY KEY (id)
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE UNIQUE INDEX ix_diseases_disease_code ON diseases (disease_code);

CREATE TABLE food_categories (
	category_code VARCHAR(50) NOT NULL,
	name_zh VARCHAR(100) NOT NULL,
	PRIMARY KEY (category_code)
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE TABLE knowledge_sources (
	id INTEGER NOT NULL AUTO_INCREMENT,
	source_code VARCHAR(120) NOT NULL,
	issuing_body VARCHAR(255) NOT NULL,
	source_title VARCHAR(255) NOT NULL,
	source_year INTEGER NOT NULL,
	source_version VARCHAR(100),
	source_type ENUM('GUIDELINE','CONSENSUS','FAQ','EDUCATION') NOT NULL,
	source_tier ENUM('TIER_1','TIER_2','TIER_3','TIER_4') NOT NULL,
	evidence_level VARCHAR(100),
	localization ENUM('CN','INTL') NOT NULL,
	source_url VARCHAR(500),
	document_no VARCHAR(100),
	applicable_disease_codes_json JSON NOT NULL,
	notes TEXT,
	seed_version VARCHAR(50) NOT NULL,
	is_enabled BOOL NOT NULL,
	PRIMARY KEY (id)
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE UNIQUE INDEX ix_knowledge_sources_source_code ON knowledge_sources (source_code);

CREATE TABLE users (
	id INTEGER NOT NULL AUTO_INCREMENT,
	phone VARCHAR(20) NOT NULL,
	password_hash VARCHAR(128) NOT NULL,
	nickname VARCHAR(50),
	avatar_url VARCHAR(500),
	gender ENUM('MALE','FEMALE'),
	age INTEGER,
	height FLOAT,
	weight FLOAT,
	is_admin BOOL NOT NULL DEFAULT false,
	is_active BOOL NOT NULL,
	is_verified BOOL NOT NULL,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	last_login_at DATETIME(6),
	PRIMARY KEY (id)
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE UNIQUE INDEX ix_users_phone ON users (phone);

CREATE TABLE app_messages (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	message_type ENUM('WARNING','ADVICE','BRIEF') NOT NULL,
	title VARCHAR(100) NOT NULL,
	content TEXT NOT NULL,
	attribution TEXT,
	is_read BOOL NOT NULL,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	read_at DATETIME(6),
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_app_messages_user_id ON app_messages (user_id);

CREATE TABLE chat_sessions (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	title VARCHAR(200) NOT NULL,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_chat_sessions_user_id ON chat_sessions (user_id);

CREATE TABLE food_items (
	id INTEGER NOT NULL AUTO_INCREMENT,
	food_code VARCHAR(100) NOT NULL,
	name_zh VARCHAR(100) NOT NULL,
	aliases_json JSON NOT NULL,
	category VARCHAR(50) NOT NULL,
	nutrition_source VARCHAR(500),
	common_units_json JSON NOT NULL,
	calories_per_100g FLOAT,
	protein_per_100g FLOAT,
	carbs_per_100g FLOAT,
	fat_per_100g FLOAT,
	fiber_per_100g FLOAT,
	sodium_per_100g FLOAT,
	purine_per_100g FLOAT,
	allergen_tags_json JSON NOT NULL,
	risk_tags_json JSON NOT NULL,
	seed_version VARCHAR(50) NOT NULL,
	is_enabled BOOL NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT fk_catalog_food_category FOREIGN KEY(category) REFERENCES food_categories (category_code) ON DELETE RESTRICT
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_food_items_category ON food_items (category);

CREATE UNIQUE INDEX ix_food_items_food_code ON food_items (food_code);

CREATE TABLE health_condition_mappings (
	id INTEGER NOT NULL AUTO_INCREMENT,
	mapping_code VARCHAR(200) NOT NULL,
	source_field ENUM('CONDITION_CODE','TITLE') NOT NULL,
	match_type ENUM('EXACT','NORMALIZED','ALIAS','CONTAINS') NOT NULL,
	match_value VARCHAR(200) NOT NULL,
	normalized_disease_code VARCHAR(100) NOT NULL,
	priority INTEGER NOT NULL,
	seed_version VARCHAR(50) NOT NULL,
	is_enabled BOOL NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(normalized_disease_code) REFERENCES diseases (disease_code) ON DELETE CASCADE
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE UNIQUE INDEX ix_health_condition_mappings_mapping_code ON health_condition_mappings (mapping_code);

CREATE INDEX ix_health_condition_mappings_normalized_disease_code ON health_condition_mappings (normalized_disease_code);

CREATE TABLE health_conditions (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	condition_code VARCHAR(50) NOT NULL,
	title VARCHAR(100) NOT NULL,
	icon VARCHAR(50) NOT NULL,
	condition_type ENUM('CHRONIC','ALLERGY') NOT NULL,
	status ENUM('ACTIVE','MONITORING','STABLE','ALERT') NOT NULL,
	trend ENUM('IMPROVED','WORSENING','STABLE') NOT NULL,
	value VARCHAR(50),
	unit VARCHAR(20),
	dictum TEXT,
	attribution TEXT,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_health_conditions_condition_code ON health_conditions (condition_code);

CREATE INDEX ix_health_conditions_user_id ON health_conditions (user_id);

CREATE TABLE meals (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	client_id VARCHAR(36) NOT NULL,
	name VARCHAR(100) NOT NULL,
	portion VARCHAR(50) NOT NULL,
	calories FLOAT NOT NULL,
	sodium FLOAT NOT NULL,
	purine FLOAT NOT NULL,
	protein FLOAT,
	carbs FLOAT,
	fat FLOAT,
	fiber FLOAT,
	meal_type ENUM('BREAKFAST','LUNCH','DINNER','SNACK') NOT NULL,
	category ENUM('STAPLE','MEAT','VEG','DRINK','SNACK') NOT NULL,
	record_date DATE NOT NULL,
	note TEXT,
	image_url VARCHAR(500),
	ai_recognized BOOL NOT NULL,
	source VARCHAR(20) NOT NULL,
	source_detail VARCHAR(100),
	confidence FLOAT,
	estimated_fields_json JSON NOT NULL,
	rule_warnings_json JSON NOT NULL,
	recognition_meta_json JSON,
	sync_status ENUM('PENDING','SYNCED','CONFLICT') NOT NULL,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	CONSTRAINT uq_meals_user_client_id UNIQUE (user_id, client_id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_meals_client_id ON meals (client_id);

CREATE INDEX ix_meals_record_date ON meals (record_date);

CREATE INDEX ix_meals_user_id ON meals (user_id);

CREATE TABLE chat_messages (
	id INTEGER NOT NULL AUTO_INCREMENT,
	session_id INTEGER NOT NULL,
	`role` ENUM('user','assistant','system') NOT NULL,
	content TEXT NOT NULL,
	attachments JSON,
	model VARCHAR(100),
	tokens_used INTEGER,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	FOREIGN KEY(session_id) REFERENCES chat_sessions (id) ON DELETE CASCADE
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_chat_messages_session_id ON chat_messages (session_id);

CREATE TABLE disease_food_rules (
	id INTEGER NOT NULL AUTO_INCREMENT,
	rule_code VARCHAR(200) NOT NULL,
	disease_code VARCHAR(100) NOT NULL,
	food_code VARCHAR(100) NOT NULL,
	recommendation_level ENUM('RECOMMEND','MODERATE','LIMIT','AVOID','CONDITIONAL','INSUFFICIENT') NOT NULL,
	portion_guidance TEXT,
	frequency_guidance TEXT,
	summary_note TEXT NOT NULL,
	needs_warning BOOL NOT NULL,
	is_enabled BOOL NOT NULL,
	source_confidence ENUM('HIGH','MEDIUM','LOW') NOT NULL,
	conflict_note TEXT,
	caution_note TEXT,
	highest_source_tier ENUM('TIER_1','TIER_2','TIER_3','TIER_4') NOT NULL,
	primary_source_code VARCHAR(120),
	condition_scope ENUM('GENERAL','ACUTE','STABLE','MONITORING','SPECIAL') NOT NULL,
	applicability_note TEXT,
	seed_version VARCHAR(50) NOT NULL,
	source_version_snapshot VARCHAR(100),
	PRIMARY KEY (id),
	CONSTRAINT uq_disease_food_rule_pair UNIQUE (disease_code, food_code),
	FOREIGN KEY(disease_code) REFERENCES diseases (disease_code) ON DELETE CASCADE,
	CONSTRAINT fk_rules_food FOREIGN KEY(food_code) REFERENCES food_items (food_code) ON DELETE RESTRICT,
	FOREIGN KEY(primary_source_code) REFERENCES knowledge_sources (source_code) ON DELETE SET NULL
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_disease_food_rules_disease_code ON disease_food_rules (disease_code);

CREATE INDEX ix_disease_food_rules_food_code ON disease_food_rules (food_code);

CREATE UNIQUE INDEX ix_disease_food_rules_rule_code ON disease_food_rules (rule_code);

CREATE TABLE knowledge_audit_logs (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER,
	route_name VARCHAR(100) NOT NULL,
	chat_session_id INTEGER,
	chat_message_id INTEGER,
	query_excerpt VARCHAR(500),
	origin ENUM('LOCAL_RULE','LOCAL_KNOWLEDGE','CLOUD_SUPPLEMENT','MIXED') NOT NULL,
	fallback_status ENUM('LOCAL_COMPLETE','LOCAL_PARTIAL_ALLOW_CLOUD','LOCAL_BLOCKED_NO_CLOUD','NO_LOCAL_MATCH_ALLOW_CLOUD') NOT NULL,
	matched_disease_codes_json JSON NOT NULL,
	matched_food_codes_json JSON NOT NULL,
	unmapped_conditions_json JSON NOT NULL,
	local_decision_level ENUM('RECOMMEND','MODERATE','LIMIT','AVOID','CONDITIONAL','INSUFFICIENT'),
	called_cloud BOOL NOT NULL,
	cloud_call_reason TEXT,
	cloud_blocked_reason TEXT,
	created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL,
	FOREIGN KEY(chat_session_id) REFERENCES chat_sessions (id) ON DELETE SET NULL,
	FOREIGN KEY(chat_message_id) REFERENCES chat_messages (id) ON DELETE SET NULL
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_knowledge_audit_logs_route_name ON knowledge_audit_logs (route_name);

CREATE INDEX ix_knowledge_audit_logs_user_id ON knowledge_audit_logs (user_id);

CREATE TABLE rule_source_maps (
	id INTEGER NOT NULL AUTO_INCREMENT,
	rule_code VARCHAR(200) NOT NULL,
	source_code VARCHAR(120) NOT NULL,
	citation_rank INTEGER NOT NULL,
	section_ref VARCHAR(255) NOT NULL,
	source_note TEXT,
	is_primary BOOL NOT NULL,
	seed_version VARCHAR(50) NOT NULL,
	is_enabled BOOL NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_rule_source_section UNIQUE (rule_code, source_code, section_ref),
	FOREIGN KEY(rule_code) REFERENCES disease_food_rules (rule_code) ON DELETE CASCADE,
	FOREIGN KEY(source_code) REFERENCES knowledge_sources (source_code) ON DELETE CASCADE
)CHARSET=utf8mb4 ENGINE=InnoDB;

CREATE INDEX ix_rule_source_maps_rule_code ON rule_source_maps (rule_code);

CREATE INDEX ix_rule_source_maps_source_code ON rule_source_maps (source_code);
