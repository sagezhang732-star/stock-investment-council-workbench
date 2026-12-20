# 定时任务跟踪器

DSH Dock 插件。持续读取股票投资工作台的 Windows 计划任务、流水线状态、运行日志和最新交易快照。

- 有异常任务时，在 Dock 图标右上角显示红色粗体数字。
- 打开面板可查看任务结果、下次触发、流水线进度、快照新鲜度和失败堆栈。
- “继续执行”通过 Windows Task Scheduler 立即重新触发该任务。
- 自动按错误特征给出定位结论和修复建议，非交易日正常跳过不计入异常。

本机安装：

```powershell
$env:DSH_HOME = 'D:\DSH\.dsh'
& 'D:\DeepSeekHarness\resources\runtime\cli\bin\dsh.cmd' plugin --profile desktop add 'link:C:/Users/sagezhang/Documents/ChatGPT/工作台-股票投资天团/integrations/dsh-task-tracker'
```
