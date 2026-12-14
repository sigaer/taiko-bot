# Include once at server scope before redirects. Missing marker closes the selected routes.
set $taiko_da2_closed 0;
if (!-f /run/taiko-da2-edge.open) { set $taiko_da2_closed 1; }
if ($uri != /api/public-score/by-token) { set $taiko_da2_closed 0; }
if ($taiko_da2_closed) { return 418; }
error_page 418 = @taiko_da2_maintenance;
location @taiko_da2_maintenance {
    default_type application/json;
    add_header Retry-After 900 always;
    add_header Cache-Control "no-store" always;
    return 503 '{"code":"TAIKO_MAINTENANCE"}';
}
