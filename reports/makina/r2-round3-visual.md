# MY MAKINA R2 第三轮 · 手机图文与角色复审

[完整图文版](/home/sigaer/taiko-makina-r2-final-review/index.html)适合核对本文各图。可下载[包含全部画面的 ZIP](/home/sigaer/taiko-makina-r2-final-review.zip)。[仓内版](r2-round3-review.html)保留三张图和所有操作与文字。[复跑指南](r2-round3-review.md)列出生成命令、文件校验值和十条路线。

## 实际查看范围

- 以当时的 724 张不同画面为第一批。先生成原生 1,040 像素宽的图片，按绘图内容去重，在 Chromium 中缩至 330 像素宽。四组各看 181 张，保留对应的场景、原命令、路线和原高。放大复核曲名、文字密集页、多位数、价格、长信和分享卡。
- 修正后整包重画，逐张查看有变化的 104 张，分数换行及谱面难度调整又分别复看 12、10 张。最终一次重建只少了一条已完成曲目的上移操作，未引入新画面。逐一按原始 PNG 摘要对应文件核对，最终 723 张不同画面全部落在已查看的集合。目录中的 WebP 为便于分发的副本。
- 10 个账号的 140 步中，136 步有图。连同分支共有 1,263 条回复、1,221 次图像呈现。[渲染脚本](../../tests/makina/experience_r2c_capture.py)同时检查画布、图中文字、敏感字段和操作上限。另行执行整组文字命令，逐条核对图文版与轻量版，均与重放相同。浏览器每版每种视口点过 1,178 个操作，另有 170 处在线说明。没有空白跳转、图片加载失败、页面异常或外部请求。

## 改完后再看的页面

| 直达完整图文 | 核验重点与结论 |
|---|---|
| [首页与自主练习](/home/sigaer/taiko-makina-r2-final-review/index.html#solo/1) · [适用目标](/home/sigaer/taiko-makina-r2-final-review/index.html#mixed/15) | 没有送达过推荐也能从自己的练习开始。普通差 410 分和金合格差 40,410 分分别标注。已入清单时直接查看清单。卡关时不把适用列表当作今天必须练的曲目。 |
| [清单](/home/sigaer/taiko-makina-r2-final-review/index.html#mixed/21) · [周计划](/home/sigaer/taiko-makina-r2-final-review/index.html#shop/4) | 区分候选、已加入、已完成及暂不可用。推荐升金和自主练习分别显示。满 12 张时基础成长 100，目标奖励和四项加成分开，明确继续记录成就和回忆。 |
| [回信](/home/sigaer/taiko-makina-r2-final-review/index.html#mixed/1) · [月报](/home/sigaer/taiko-makina-r2-final-review/index.html#mixed/1-8) | 最长的中英混排曲名和括号可换行。分数与「分」保持在一起，难度、星数和右括号不拆开。另组合 4 种标题样式与 84 种长度，336 组检查通过。 |
| [个人回忆](/home/sigaer/taiko-makina-r2-final-review/index.html#solo/9) · [共同经历](/home/sigaer/taiko-makina-r2-final-review/index.html#mixed/14-2) | 空相册指向自主练习。旧分与新分明确，有多项变化时只描述核实的事实。半年前也练过同谱不再被写成半年没来。 |
| [羁绊](/home/sigaer/taiko-makina-r2-final-review/index.html#mixed/20-7) · [故事](/home/sigaer/taiko-makina-r2-final-review/index.html#solo/1-3) · [礼物](/home/sigaer/taiko-makina-r2-final-review/index.html#shop/11) | 统一成长等级和羁绊等级的叫法。首页与礼物总数标出范围，故事与装扮区分「可以翻开」和「收到」。 |
| [试穿](/home/sigaer/taiko-makina-r2-final-review/index.html#shop/17) · [核价](/home/sigaer/taiko-makina-r2-final-review/index.html#shop/13-1-1) · [衣橱](/home/sigaer/taiko-makina-r2-final-review/index.html#shop/22) | 试穿、核价、确认兑换各自写明当前阶段。445 星砂换 180 后余 265。装备、卸下不重复扣款。衣橱说明包含礼物和主题，修正称号指令。 |
| [主题](/home/sigaer/taiko-makina-r2-final-review/index.html#slow/8-4) · [档案商店](/home/sigaer/taiko-makina-r2-final-review/index.html#max/7) | 核对当季和往季、已拥有和还差多少、收藏目标与单件价格。满级仍可兑换往季商品。 |
| [季度](/home/sigaer/taiko-makina-r2-final-review/index.html#year/6) · [周年](/home/sigaer/taiko-makina-r2-final-review/index.html#year/2) · [分享](/home/sigaer/taiko-makina-r2-final-review/index.html#solo/16-1) | 周年长图高 3,404 像素，跨年 13 个自然月的刻度、三首长短曲名、成长对照和落款完整。预览、确认、取消各 41 条。共享图去掉称呼、昵称和访问习惯，保留预览中允许的日期与成绩。 |

## 角色与剩余限制

[文案报告](r2-round3-voice.md)给出短句、38 篇长内容、羁绊和长期访问模拟。复跑 59 类场景，固定替换后的 857 句无完全重复。近似句仍有两对，一对分别用于金色三重奏已经完成和还差一张，一对区分周回顾与月回顾。选择模拟没有相邻短句重复。不同离线分支从同一份早期记录分别开始，可能都触发第一封信。连续访问用同一账号的送达历史另测。

周计划底部规则、命令帮助和周年信的文字密度最高。浏览器可放大，也能切换文字。330 像素缩图核对无法代替 QQ 压缩、长图预览和客户端字号实测。实机要先看这些页面，见[上线检查](../../docs/makina/r2-round3-runbook.md)。分享中的曲目和成绩仍有可能被熟人认出。

[人物与背景](../../taiko_bot/makina/presentation/art.py)沿用现有 `assets/makina.png`，本地绘制表情、服饰和场景。正式素材按 `MANIFEST` 的名称与尺寸放在 `taiko_bot/makina/presentation/assets/wardrobe/`，背景为 1,040 × 520，透明人物为 640 × 1,040，空位名为 `base`。加入首批正式资源时须同步在 [pyproject.toml](../../pyproject.toml) 的对应包数据中登记 `assets/wardrobe/*.png`，再用[实际构建器](../../maintenance/da2/production/build_artifact.py)验包。当前没有该目录下的正式图，构建器会拒绝没有匹配文件的资源声明。

## 清单订正后的反馈

另用[订正与重选用例](../../tests/makina/test_r2c_list_recovery.py)的两个成绩来源生成清单暂不可用、自主练习页、重选成功画面，再加原推荐目标暂时不可用的保护提示。7 次实际渲染共 5 张不同画面，在 330 像素宽度逐张复看。失效项隐藏原成绩，有重选入口。重新选择仍为编号 1，新的清单练习从该次选择开始。国服样本有可用日期，Hiroba 区间样本只写已证明的最佳变化。保护提示说明如何主动移出原目标。各页含 5、7 或 8 个操作。

## 核价、重复兑换和礼物的手机预览

`68614bd` 更新了[装扮页](../../taiko_bot/makina/presentation/wardrobe.py)。在原生绘图后将每张缩到 330 像素，分批复看了 12 张核价与重复操作、16 张已购和不足等不同状态、14 件礼物和两个未开季商品。另将完整回放中实际改变的两张画面逐页与上版核对。未改动角色造型、价格、库存和解锁阈值。

- 同一商品购买后再点确认，原来头像旁、结果栏与余额栏重复解释不扣款。现在只显示一次结果和余额。装备中的同款保留「使用中」，报价、已拥有、补齐套装和差额不足各有相应入口。
- 14 件装扮礼物直接标明实际要求。例如薄荷练习本写「成长 3 级礼物」，清晨的鼓声写「羁绊 4 级礼物」。未解锁时图内和按钮均可查看「成长礼物」。已获得礼物不出现重复扣款的说法。
- 五季所有套装和单品从商品目录取季号。未开季时显示「查看主题」，没有提前兑换入口。[手机回归](../../tests/makina/test_r2c_mobile.py)已核对全部礼物和主题跳转。[兑换回归](../../tests/makina/test_r2b_wardrobe.py)复核已有部分商品时的报价。[高频账号第 13 步](r2-round3-review.html#shop/13)可点「看看整套」，第 23 步可以换上配色礼物。
