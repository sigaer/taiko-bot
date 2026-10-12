"""Optional data for a generic host; no bot registration or production paths."""
HELP_MENU_ROWS = [[{'id': 'help_center_taiko', 'label': 'taiko帮助', 'command': 'taiko帮助'}], [{'id': 'help_center_viewer', 'label': 'Taiko Viewer首页', 'url': 'https://viewer.sakura-bot.cn/', 'unsupport_tips': '当前客户端暂不支持跳转按钮，请发送“Taiko Viewer首页”获取链接。'}]]

def process_labels(runtime_root):
    return {str(runtime_root): "太鼓"}
