-- Apply the calling role's run policies even to readers going through the views.
ALTER VIEW score.visible_document SET (security_invoker = true);
ALTER VIEW score.visible_chart SET (security_invoker = true);
ALTER VIEW score.visible_field SET (security_invoker = true);
