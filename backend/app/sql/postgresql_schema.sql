-- MirrorX PostgreSQL schema (native PostgreSQL SQL)
-- Applied to fresh PostgreSQL databases by app.database.init_db().
-- Tables: sync_tasks, sync_logs, model_assets, registry_images

CREATE TABLE IF NOT EXISTS model_assets (
	id SERIAL NOT NULL, 
	root_id VARCHAR(32) NOT NULL, 
	dir_name VARCHAR(500) NOT NULL, 
	path TEXT NOT NULL, 
	name VARCHAR(500) NOT NULL, 
	kind VARCHAR(32) NOT NULL, 
	kind_label VARCHAR(64), 
	family VARCHAR(100), 
	formats_json TEXT, 
	capabilities_json TEXT, 
	size_bytes BIGINT NOT NULL, 
	file_count INTEGER NOT NULL, 
	modified_at VARCHAR(64), 
	metadata_json TEXT, 
	files_json TEXT, 
	top_dirs_json TEXT, 
	files_truncated INTEGER NOT NULL, 
	manifest_provider VARCHAR(32), 
	manifest_repo VARCHAR(500), 
	manifest_revision VARCHAR(200), 
	manifest_commit VARCHAR(100), 
	manifest_generated_at VARCHAR(64), 
	manifest_file_count INTEGER, 
	manifest_total_bytes BIGINT, 
	manifest_source VARCHAR(32), 
	integrity_status VARCHAR(32), 
	last_checked_at VARCHAR(64), 
	integrity_counts_json TEXT, 
	last_check_json TEXT, 
	indexed_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_model_assets_root_dir UNIQUE (root_id, dir_name)
);

CREATE INDEX IF NOT EXISTS ix_model_assets_id ON model_assets (id);

CREATE TABLE IF NOT EXISTS registry_images (
	id SERIAL NOT NULL, 
	registry VARCHAR(200) NOT NULL, 
	repository VARCHAR(500) NOT NULL, 
	tag VARCHAR(300) NOT NULL, 
	digest VARCHAR(200), 
	platforms_json TEXT, 
	size_bytes BIGINT NOT NULL, 
	updated_at VARCHAR(64), 
	last_seen_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	source VARCHAR(32), 
	PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_registry_images_id ON registry_images (id);
CREATE INDEX IF NOT EXISTS ix_registry_images_registry ON registry_images (registry);

CREATE TABLE IF NOT EXISTS sync_tasks (
	id SERIAL NOT NULL, 
	source_image VARCHAR(500) NOT NULL, 
	target_image VARCHAR(500) NOT NULL, 
	schedule VARCHAR(100), 
	task_type VARCHAR(20) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	src_tls_verify BOOLEAN NOT NULL, 
	dest_tls_verify BOOLEAN NOT NULL, 
	last_run_time TIMESTAMP WITH TIME ZONE, 
	last_status VARCHAR(20), 
	source_repo VARCHAR(500), 
	target_repo VARCHAR(500), 
	repo_scope VARCHAR(20), 
	tag_filter VARCHAR(200), 
	parent_id INTEGER, 
	kind VARCHAR(32) DEFAULT 'image_sync' NOT NULL, 
	spec_json TEXT, 
	phase VARCHAR(32), 
	progress_current INTEGER DEFAULT '0' NOT NULL, 
	progress_total INTEGER DEFAULT '0' NOT NULL, 
	progress_unit VARCHAR(16), 
	speed_bps FLOAT, 
	eta_seconds INTEGER, 
	result_json TEXT, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX IF NOT EXISTS ix_sync_tasks_id ON sync_tasks (id);
CREATE INDEX IF NOT EXISTS ix_sync_tasks_kind ON sync_tasks (kind);
CREATE INDEX IF NOT EXISTS ix_sync_tasks_parent_id ON sync_tasks (parent_id);
CREATE INDEX IF NOT EXISTS ix_sync_tasks_status ON sync_tasks (status);
CREATE INDEX IF NOT EXISTS ix_sync_tasks_task_type ON sync_tasks (task_type);

CREATE TABLE IF NOT EXISTS sync_logs (
	id SERIAL NOT NULL, 
	task_id INTEGER NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	finished_at TIMESTAMP WITH TIME ZONE, 
	status VARCHAR(20) NOT NULL, 
	output TEXT, 
	error TEXT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(task_id) REFERENCES sync_tasks (id)
);

CREATE INDEX IF NOT EXISTS ix_sync_logs_id ON sync_logs (id);
CREATE INDEX IF NOT EXISTS ix_sync_logs_task_id ON sync_logs (task_id);

