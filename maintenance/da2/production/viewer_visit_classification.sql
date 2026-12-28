-- Apply before Viewer 1.29.6. The existing viewer_visits policy restricts
-- both the traffic worker and later login attribution to the authorized run.
GRANT UPDATE(is_suspect) ON admin.web_daily_visitors TO da2_admin_app;
