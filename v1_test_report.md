### 测试报告

#### 覆盖大部分功能测试

##### 主要问题点

- taikotrend无法显示历史曲线，只能看到最近一次更新点数据
- xx进度（星级、定数查询，段位进度正常）显示未找到用户xxxxx的成绩文件
- 使用"u1""u2"切换账号，会返回'请先绑定账号，发送“绑定+你的鼓众广场ID”进行绑定'的提示，但实际账号已切换
- taikob20正常返回、taikob20 精度显示未找到用户xxxxx的成绩文件
- 太鼓查物量功能无反馈，后台显示UnicodeDecodeError: 'gbk' codec can't decode byte 0xaf in position 19: illegal multibyte sequence
- 历史反馈：用户绑定 Hiroba 账号成功后，更新命令仍选择了原 Wahlap 账号，需核查账号来源选择。原报告中的 QQ 号、邮箱、密码和玩家 ID 已脱敏。

##### 其余问题

- README中仍有'按需缓存用户成绩到 `storage/cache/userdata/`'的描述，但现在不应有任何缓存行为，请确认
- 确认一下环境要求，现在README描述看起来像是只能使用python3.11
- 启动bot和获取安装部分建议合并，先让用户快速地跑起来
- 初次同步时间大约15分钟，需要在README说明一下以及资源下载中的反馈。
- 查定数部分正常，但似乎落后/home/sigaer/git/Sakura_bot/taiko一些内容，检查确认一下。

#### 绑定、taikorec、段位进度、查分、我的小咚、tcloud、tinfo、查歌、查配置功能目前正常，未提到的功能没有测试。
