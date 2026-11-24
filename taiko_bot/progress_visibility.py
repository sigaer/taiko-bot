"""Progress reads Authority; retired-ID overrides cannot overrule Wahlap."""
from taiko_bot.catalog.reader import row_policy

def is_progress_song_available(song):
    return row_policy(song, 'cn_current_playable')
