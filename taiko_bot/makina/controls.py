"""Contextual command controls; every click goes through normal QQ authentication."""

HOME = (('任务', '真希奈 任务'), ('周计划', '真希奈 周计划'),
        ('推荐歌曲', '推荐歌曲'), ('同步推荐', '真希奈 同步推荐'),
        ('结算', '真希奈 结算'), ('奖励', '真希奈 奖励'),
        ('成长', '真希奈 成长'), ('羁绊', '真希奈 羁绊'))
RECOMMENDATION = (('真希奈任务', '真希奈 任务'), ('同步任务', '真希奈 同步推荐'))


def controls_for(command, state):
    page = command.page_name
    rows = state['missions']
    if page in ('任务', '委托'):
        listed = [row for row in rows if row['status'] != 'replaced' and
                  (page == '任务' or row['spec']['category'] == 'commission')]
        start = (command.page - 1) * 6
        controls = [(f"详情 #{row['id']}", f"真希奈 详情 {row['id']}") for row in listed[start:start + 6]]
        if command.page > 1:
            controls.append(('上一页', f'真希奈 {page} {command.page - 1}'))
        if start + 6 < len(listed):
            controls.append(('下一页', f'真希奈 {page} {command.page + 1}'))
        return tuple(controls) + (('主页', '我的Makina'), ('查看推荐', '推荐歌曲'))
    if page in ('详情', '接受', '放弃'):
        row = next((row for row in rows if row['id'] == command.number), None)
        primary = ((f"接受 #{row['id']}", f"真希奈 接受 {row['id']}"),) if row and row['status'] == 'offered' else (
            ('核验结算', '真希奈 结算'),)
        return primary + (('返回任务', '真希奈 任务'), ('查看推荐', '推荐歌曲'), ('主页', '我的Makina'))
    return HOME
