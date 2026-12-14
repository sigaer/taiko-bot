CREATE TABLE archive.web_user_accounts (
 run_id uuid,partition_key text,ordinal bigint,
 id text,
 email_verified bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_user_accounts TO da2_archive_loader;
CREATE TABLE archive.bind (
 run_id uuid,partition_key text,ordinal bigint,
 row_id bigint,
 qq text,
 id text,
 visible bigint,
 slot_index bigint,
 is_current bigint,
 source text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.bind TO da2_archive_loader;
CREATE TABLE archive.bind_restore (
 run_id uuid,partition_key text,ordinal bigint,
 qq text,
 id text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.bind_restore TO da2_archive_loader;
CREATE TABLE archive.web_taiko_bindings (
 run_id uuid,partition_key text,ordinal bigint,
 id text,
 user_id text,
 taiko_id text,
 source text,
 manual_account_id text,
 is_current bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_taiko_bindings TO da2_archive_loader;
CREATE TABLE archive.web_user_qq_bindings (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 user_id text,
 qq_number text,
 status text,
 verified_at text,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_user_qq_bindings TO da2_archive_loader;
CREATE TABLE archive.web_taiko_binding_confirmations (
 run_id uuid,partition_key text,ordinal bigint,
 operation_id text,
 user_id text,
 binding_id text,
 taiko_id text,
 source text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_taiko_binding_confirmations TO da2_archive_loader;
CREATE TABLE archive.web_taiko_binding_revocations (
 run_id uuid,partition_key text,ordinal bigint,
 operation_id text,
 user_id text,
 binding_id text,
 taiko_id text,
 source text,
 remaining_count bigint,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_taiko_binding_revocations TO da2_archive_loader;
CREATE TABLE archive.taiko_manual_accounts (
 run_id uuid,partition_key text,ordinal bigint,
 taiko_id text,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.taiko_manual_accounts TO da2_archive_loader;
CREATE TABLE archive.web_data_sync_logs (
 run_id uuid,partition_key text,ordinal bigint,
 id text,
 user_id text,
 taiko_id text,
 status text,
 original_bytes bigint,
 compressed_bytes bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_data_sync_logs TO da2_archive_loader;
CREATE TABLE archive.web_data_sync_receipts (
 run_id uuid,partition_key text,ordinal bigint,
 request_id text,
 user_id text,
 taiko_id text,
 log_id text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_data_sync_receipts TO da2_archive_loader;
CREATE TABLE archive.web_growth_measurements (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 user_id text,
 binding_id text,
 score_revision text,
 measurement_version bigint,
 algorithm_version text,
 model_revision text,
 rating text,
 focus text,
 sample_count bigint,
 availability_state text,
 captured_at text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_growth_measurements TO da2_archive_loader;
CREATE TABLE archive.web_player_goals (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 user_id text,
 binding_id text,
 song_id bigint,
 difficulty_type bigint,
 goal_type text,
 source text,
 source_mode text,
 source_rank bigint,
 source_revision text,
 source_generated_at text,
 status text,
 baseline_version bigint,
 created_at text,
 updated_at text,
 cancelled_at text,
 completed_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_player_goals TO da2_archive_loader;
CREATE TABLE archive.forum_sections (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 slug text,
 sort_order bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.forum_sections TO da2_archive_loader;
CREATE TABLE archive.forum_threads (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 section_id bigint,
 author_user_id text,
 thread_type text,
 status text,
 is_pinned bigint,
 is_featured bigint,
 is_locked bigint,
 view_count bigint,
 like_count bigint,
 reply_count bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.forum_threads TO da2_archive_loader;
CREATE TABLE archive.forum_posts (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 thread_id bigint,
 author_user_id text,
 parent_post_id bigint,
 root_post_id bigint,
 floor_no bigint,
 status text,
 like_count bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.forum_posts TO da2_archive_loader;
CREATE TABLE archive.forum_thread_history (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 thread_id bigint,
 user_id text,
 viewed_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.forum_thread_history TO da2_archive_loader;
CREATE TABLE archive.forum_user_profiles (
 run_id uuid,partition_key text,ordinal bigint,
 user_id text,
 role text,
 reputation bigint,
 record_history_enabled bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.forum_user_profiles TO da2_archive_loader;
CREATE TABLE archive.forum_feedback (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 user_id text,
 platform text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.forum_feedback TO da2_archive_loader;
CREATE TABLE archive.ugc_charts (
 run_id uuid,partition_key text,ordinal bigint,
 chart_id bigint,
 song_id bigint,
 difficulty_code bigint,
 catalog_revision text,
 status text,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.ugc_charts TO da2_archive_loader;
CREATE TABLE archive.ugc_tags (
 run_id uuid,partition_key text,ordinal bigint,
 tag_id bigint,
 slug text,
 status text,
 sort_order bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.ugc_tags TO da2_archive_loader;
CREATE TABLE archive.chart_difficulty_votes (
 run_id uuid,partition_key text,ordinal bigint,
 chart_id bigint,
 user_id text,
 value bigint,
 verified_play bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.chart_difficulty_votes TO da2_archive_loader;
CREATE TABLE archive.chart_tag_votes (
 run_id uuid,partition_key text,ordinal bigint,
 chart_id bigint,
 tag_id bigint,
 user_id text,
 verified_play bigint,
 created_at text,
 updated_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.chart_tag_votes TO da2_archive_loader;
CREATE TABLE archive.chart_tips (
 run_id uuid,partition_key text,ordinal bigint,
 tip_id bigint,
 chart_id bigint,
 author_user_id text,
 status text,
 verified_play bigint,
 created_at text,
 updated_at text,
 deleted_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.chart_tips TO da2_archive_loader;
CREATE TABLE archive.chart_tip_helpful (
 run_id uuid,partition_key text,ordinal bigint,
 tip_id bigint,
 user_id text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.chart_tip_helpful TO da2_archive_loader;
CREATE TABLE archive.web_beta_participants (
 run_id uuid,partition_key text,ordinal bigint,
 id text,
 user_id text,
 invite_id text,
 cohort text,
 hint_level bigint,
 created_at text,
 analysis_excluded bigint,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_beta_participants TO da2_archive_loader;
CREATE TABLE archive.web_beta_events (
 run_id uuid,partition_key text,ordinal bigint,
 event_id text,
 participant_id text,
 user_id text,
 invite_id text,
 session_id text,
 event_name text,
 occurred_at text,
 algorithm_version text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_beta_events TO da2_archive_loader;
CREATE TABLE archive.web_beta_feedback (
 run_id uuid,partition_key text,ordinal bigint,
 id text,
 participant_id text,
 user_id text,
 kind text,
 category text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_beta_feedback TO da2_archive_loader;
CREATE TABLE archive.web_admin_action_logs (
 run_id uuid,partition_key text,ordinal bigint,
 id bigint,
 actor_type text,
 actor_id text,
 source text,
 target_type text,
 target_key text,
 action text,
 created_at text,
 PRIMARY KEY(run_id,partition_key,ordinal),
 FOREIGN KEY(run_id,partition_key) REFERENCES archive.partition
);
GRANT SELECT,INSERT ON archive.web_admin_action_logs TO da2_archive_loader;
