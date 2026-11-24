# 集成验收

Lead候选分支 `repair/correctness-candidate-20261124`，基线38a47d8。完整九部分报告位于配套Viewer候选 `/var/tmp/taiko-correctness-20261124/integration/docs/correctness-repair-20261124/README.md`。

最终验证：A+B source Core12个unittest方法；跨语言Viewer/adapter/Core/Application27组合；Python76 passed、4项既有真实夹具skip；Core/Application/Bot wheels构建成功。Viewer309/309、完整TJA HTTP、1.19.8构建通过。

生产安装Core0.1.1原包仍无法通过B过滤回归。`core-center-backport.patch`是仅包含本批修改的center增量回补，已在QA scratch复制的真实0.1.1包上应用，通过12个unittest及76项Python回归。没有用0.1.2整文件替换center，也未升级pin、安装、发布或部署。来源hash和运行器保存在Viewer报告目录。后续必须为center补丁制品分配可追溯版本，不能覆盖同版本公开wheel。

Core新增21个手算样例覆盖注释、BPM/DELAY/MEASURE、chart-relative OFFSET、Balloon与数值边界；绝对音频对齐、全量语料语义和动态分支仍未验证。D为只读调查，不包含数据修复。
