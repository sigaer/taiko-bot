"""Structured internal diagnostics, kept separate from all player-facing DTOs."""
import traceback
from .reason_codes import reason_code


def command_diagnostics(state):
    notice = state['notice']
    return dict(event='makina_command', notice_code=notice.code.value,
        reason_code=notice.reason.value, completed=notice.completed,
        practices=[dict(number=row['id'], chart=row['spec']['chart'], status=row['status'],
                        reason_code=reason_code(row.get('reason')).value,
                        reason=row.get('reason', ''), evidence_grade=row.get('grade', ''))
                   for row in state['missions'] if row.get('reason') or row.get('grade')])


def error_diagnostics(error, code):
    return dict(event='makina_error', reason_code=code.value, error_type=type(error).__name__,
        frames=[dict(file=frame.filename, line=frame.lineno, function=frame.name)
                for frame in traceback.extract_tb(error.__traceback__)])
