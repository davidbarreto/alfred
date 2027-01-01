"""Who owns which working-memory keys. A key is `<prefix>:<rest>`."""

FOCUS = "focus"

# "Already done" markers other modules keep in working memory. They mean nothing to a reader, so chat replies skip
# them: a module that adds its own kind of marker adds its prefix here.
REMINDER_MARKER = "reminder"
TASK_SNOOZE_MARKER = "task_escalation_snooze"
CALENDAR_NOTIFICATION_MARKER = "calendar_notif"
BIRTHDAY_NOTIFICATION_MARKER = "birthday_notif"
GOOGLE_AUTH_CHECK_MARKER = "google_auth_check"
MARKER_PREFIXES = (REMINDER_MARKER, TASK_SNOOZE_MARKER, CALENDAR_NOTIFICATION_MARKER, BIRTHDAY_NOTIFICATION_MARKER,
                   GOOGLE_AUTH_CHECK_MARKER)
