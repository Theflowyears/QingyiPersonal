# QQ 跨平台桌面控制模组

同一套控制逻辑使用 Windows UI Automation 或 Linux AT-SPI。运行代码使用 Python 标准库、Windows 系统程序集和 Linux 桌面运行库。Windows 助手由系统 .NET Framework 编译器编译到临时目录。GTK 3 只用于 Linux 测试窗口。

## 验收

在仓库根目录运行 [统一验收脚本](../../verify_qq_native.py)。

```powershell
.\venv\Scripts\python.exe -B verify_qq_native.py
```

```sh
python3 -B verify_qq_native.py
```

脚本先运行回归，再启动独立的原生测试窗口，验证输入、提交、读回、收件游标、重名拦截，以及重复提交相同操作 ID 的行为。Windows 需要交互桌面。Linux 需要 AT-SPI 和 GTK 3，已有图形会话时可直接运行。使用发行版的虚拟显示组件时，可再启动一个隔离的会话。

```sh
dbus-run-session -- xvfb-run -a env GTK_A11Y=1 NO_AT_BRIDGE=0 python3 -B verify_qq_native.py
```

对可创建独立挂载命名空间的 Ubuntu 测试节点，使用 `python3 -B verify_qq_native.py --linux-lab`。脚本将发行版桌面组件解包到临时目录，启动私有显示和 D-Bus，验证完成后清理目录。

Ubuntu x86_64 节点要同时验收官方 QQ 登录页，可以添加 `--official-qq`。脚本通过腾讯官网的下载流程获取客户端，按官方要求启用客户端沙箱，在隔离桌面和临时用户目录下启动。 `official_login` 仅验证登录界面的可访问性。已登录功能使用下文的真机计划验收。

需要复验同一版本或 CDN 暂不可用时，使用 `--official-qq --official-package <官方DEB> --official-sha256 <SHA-256>`。缓存模式限于已通过官方下载并记录指纹的版本，脚本先核对哈希再解包启动。

`--live-pid` 追加一次真实进程探测。为已打开的目标页面提供一份或多份 `--plan`，可检验其实际控件。写入验收需显式指定 `--apply --state <账本路径>`。`--require-live` 要求每次读取成功，且每个写入计划都在本轮实际提交并读到新结果。已有目标值和历史回执仍会报告其证据类型。退出码 0 表示请求的验收阶段通过，1 表示本地测试失败，2 表示真机验收条件未满足、明确未提交或提交结果不明。JSON 报告记录 `unit`、`native` 和 `live`，真机报告省略对话内容。

## 查看控件

```text
python -B -m desktop.qq_native probe --pid <pid>
python -B -m desktop.qq_native catalog --pid <pid> --out <本地文件.json>
```

`probe` 输出控件和模式的数量。 `catalog` 另存控件名和稳定 ID，文件可能涉及聊天或联系人，应留在本地。运行进程需要和目标应用处于同一用户桌面。Windows 的精确定位由系统按控件属性搜索。Linux 的操作在扫描不完整、同名或结果不可读时停止。

## 工作流

工作流从已打开的目标页面开始。每个计划都指定两个独立、可读回的控件证明账号和目标。选择器可写为 `id:<稳定ID>` 或 `name:<准确名称>`，省略前缀时按准确名称匹配。

当前通用配方支持 `chat.read`、`chat.private`、`chat.group`、`chat.forward`、`profile.signature`、`profile.avatar`、`space.read`、`space.publish`、`space.comment`、`space.like` 和 `space.visibility`。具体 QQ 版本的每个配方需要实际界面提供准备字段、提交控件和可读回结果。测试窗口验证配方逻辑，真机覆盖按实际计划的结果记录。

下面的计划使用自建测试窗口的控件名，展示签名类配方的格式。

```json
{
  "version": 1,
  "feature": "profile.signature",
  "operation_id": "signature-test-1",
  "account": {"control": "Account", "equals": "test-account"},
  "target": {"control": "Target", "equals": "test-target"},
  "fields": {"Input": "可验证的签名"},
  "submit": "Apply",
  "receipt": "Result",
  "expected": "可验证的签名"
}
```

读取配方保留 `version`、`feature`、`account`、`target` 和 `receipt`。资料状态类动作将结果与目标值作完整比较。聊天发送、转发和空间发布等事件类动作需要从提交前的可见记录识别出一条完整的新记录。结果应选带明确发送者或验收标记的记录。读回证据的范围是当前账号界面。

```text
python -B -m desktop.qq_native run --pid <pid> --plan <plan.json>
python -B verify_qq_native.py --live-pid <pid> --plan <plan.json> --apply --state <journal.sqlite3> --require-live
```

使用同一个账本保存同一套操作。账本记录准备阶段，再在原生提交前持久化提交阶段。提交前在原生请求中再次核对账号、目标、填充值和原结果。`not_submitted` 表示准备失败或驱动明确在调用前拒绝，恢复后可以用原计划和原 ID 继续。`unknown` 表示提交结果不明，使用原 ID 只复查，不重发。同一账本中的账号与目标组合有未确认提交时，会暂停这个组合的新操作，直至原 ID 取得读回证据。已有回执的 ID 直接返回历史证据。旧账本中标记为已验证的回执保留，未验证且缺少提交阶段的记录保持不明确。账本只保存操作 ID、指纹、阶段和基线摘要。

核对客户端后仍无法取得回执，可以用 `python -B -m desktop.qq_native retire --plan <原计划.json> --state <journal.sqlite3>` 解除该目标的暂停。原操作 ID 会保留为结果不明，之后仍不会再次提交。

`poll --pid <pid> --plan <read-plan.json>` 第一次建立可见历史游标。之后传入上次的 `--cursor` 可读新增行。默认读取完整快照，包括末尾无换行的最后一行。能明确以 CR、LF 或 CRLF 结束每条记录的历史视图，可在读取计划中加 `"line_mode": "terminated"`。此时未换行的末尾片段保持待处理，结束后才产生事件。消费成功后再保存返回的游标，同一游标回读会获得一致的事件 ID。窗口裁剪、重排或已确认历史改写会报 `gap`，需要重新建立游标并记录覆盖缺口。
