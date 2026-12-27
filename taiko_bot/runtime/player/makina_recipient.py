"""Check the audience before extracting a command's plain text."""
from .center.qq_address import is_onebot_v11_event, is_qq_official_event


def addressed_to_bot(bot, event):
    if is_onebot_v11_event(event):
        # The authenticated transport must match the envelope. The optional
        # sender record cannot override the account on the event itself.
        sender = getattr(getattr(event, 'sender', None), 'user_id', None)
        own = str(bot.self_id)
        if str(event.self_id) != own or sender is not None and sender != event.user_id:
            return False
        # Extracting just the text or dropping empty targets loses malformed
        # mentions. Only explicit mentions of this bot are unambiguous.
        return all(str((seg.data or {}).get('qq', '')) == own
                   for seg in event.get_message() if seg.type == 'at')
    from nonebot.adapters.qq.event import InteractionCreateEvent
    if isinstance(event, InteractionCreateEvent) or not is_qq_official_event(event):
        return False

    # The QQ adapter removes both forms of @everyone from ordinary text.
    content = (getattr(event, 'content', None) or '').casefold()
    if ('@everyone' in content or '<qqbot-at-everyone' in content
            or getattr(event, 'mention_everyone', False)):
        return False
    try:
        own = {str(bot.self_info.id)}
    except (AttributeError, RuntimeError):
        own = set()
    for user in getattr(event, 'mentions', None) or ():
        if getattr(user, 'scope', None) == 'all':
            return False
        identifier = str(getattr(user, 'id', '') or '')
        # A QQ group mention carries its own identity hint. Guild
        # mentions use the bot's authenticated guild user id instead.
        if not identifier or not getattr(user, 'is_you', identifier in own):
            return False
        own.add(identifier)
    for segment in event.get_message():
        if segment.type in ('mention_everyone', 'mention_role'):
            return False
        if segment.type == 'mention_user' and str(segment.data.get('user_id')) not in own:
            return False
    return True
