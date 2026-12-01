# Moonbridge QQ（月桥）

同一套控制逻辑使用 Windows UI Automation 或 Linux AT-SPI。运行代码使用 Python 标准库、Windows 系统程序集和 Linux 桌面运行库。Windows 助手由系统 .NET Framework 编译器编译到临时目录。GTK 3 只用于 Linux 测试窗口。

组件可独立使用，也内置于 QingyiPersonal。运行 `python -m desktop.qq_native --help` 查看可用操作，运行 `python -m desktop.qq_native check-config --config config.json` 可离线检查配置形状和范围，无需连接 QQ。实机操作仍要求官方客户端有可观测控件，并通过同一账户和目标校验。

## 从零开始

| 环境 | 需要准备 | 实机前先验证 |
|---|---|---|
| Windows x64 | Python 3.10 或更新版本、Windows .NET Framework，以及同一用户桌面中的官方 QQ | 运行内置合成窗体验收，确认 UI Automation 可读取控件 |
| Linux 桌面 | Python 3.10 或更新版本、AT-SPI 与可访问的 D-Bus 会话，以及同一用户的官方 QQ | 运行隔离测试或本会话验收，确认账号控件可独立读回 |
| Linux 云服务器 | 私有图形会话、受限的普通用户及同一会话中的 QQ。无图形桌面的节点可使用下文的隔离服务 | 先核对会话隔离与官方客户端登录，再检查真实控件与会话编号 |

1. 解压组件或克隆公开仓库。从仓库顶层打开终端。Windows 用 `py -3`，Linux 用 `python3`。
2. 运行 `python -m desktop.qq_native smoke`，确认本机运行环境和合成窗口可用。Windows 上使用普通登录用户开启终端。真实 QQ 使用与适配器相同的用户和桌面。
3. 手动打开官方 QQ 并完成登录。对目标进程先用 `probe --pid PID` 读取控件统计，必要时再用 `catalog` 保存本机清单。清单可能包含真实控件文字，应放在受限目录。
4. 参考下文样例编写配置。先将 `allow_send` 留为 `false`。用 `check-config --config config.json` 做离线校验，再通过平台配置或独立工作流核对真实会话。
5. 需要启用发送时，从自己控制的私聊或测试群验证一条消息。核对当前账号、目标、局部回执和接收端实际收到的内容，再扩大范围。

组件无需社区 QQ 网关或第三方 Python 包。实际渲染与登录仍由官方客户端承担。Windows 和 Linux 对相同控件的可访问性可能不同，换 QQ 版本后应重新定位。仓库只提供合成配置样例，账号资料、登录二维码、会话清单及消息账本保存在部署侧。

## 选择部署方式

- 本机运行时，先打开 QQ 或通过网页私聊单独运行 QingyiPersonal。重启后要重新核对当前 QQ 进程及账号。
- 单台 Linux 云机使用同机的原生桌面会话，也可以选独立的 OneBot 服务。原生桌面探针只描述本机观察结果。
- 两台云机请使用一主一备。备机可以先验证导入配置与会话，接管前通过运维手段隔离旧主。登录状态应在每台机器分别验证。
- 三台云机可以增加独立的观察仲裁。QingyiPersonal 的拓扑导出先采用演练模式。原生 QQ 是否能自动恢复需单独实测。

平台的 Web 后台、安装器和部署面板位于 [QingyiPersonal](https://github.com/Theflowyears/QingyiPersonal)。Moonbridge QQ 独立仓库提供驱动、工作流和验收脚本。

## 接入清漪的文本通道

已有独立的桌面通道模式。它在机器人进程内复用 OneBot 消息分发、私聊和群聊处理、投递账本及面板状态。它需要和已登录的 QQ 处于同一个用户图形会话。生产默认继续从 `ONEBOT_WS` 连接。

原生文本通道要求可访问性树提供可复验的账号、会话、消息正文和发送者证据。常规文本视图使用独立的逐行发送者编号。收发界面必须有唯一、稳定、可精确匹配的控件。配置使用 `probe` 和 `catalog` 实测得到的控件标识。下面是合成测试界面的示例，适合作为配置格式参考。真实客户端的字段可见性取决于系统、版本和页面。

```json
{
  "version": 1,
  "pid": 12345,
  "self_id": "80001",
  "allow_send": false,
  "account": {"control": "id:account-number", "equals": "80001"},
  "conversations": [
    {
      "kind": "private",
      "target_id": "80002",
      "target": {"control": "id:conversation-number", "equals": "80002"},
      "history": "id:visible-history",
      "author_history": "id:visible-authors",
      "actors": {"本机": "80001", "对端": "80002"},
      "input": "id:composer",
      "send": "id:send"
    }
  ]
}
```

将配置放在 `DATA_DIR/qq_native/config.json`，或用 `QQ_NATIVE_CONFIG` 指定绝对路径。机器人进程设置 `ONEBOT_ENABLED=1` 和 `ONEBOT_BACKEND_MODE=native`。Linux 持久化服务可以用 `linux_executable` 指定官方客户端的绝对路径，替换固定的 `pid`。客户端重启后，桥接重新核验同用户进程及账号，再用已有游标核验可见会话。群聊使用 `kind: group` 和群号，在 `actors` 中填写有独立证据的成员。每次只检查当前可见的授权会话，切到其他窗口时自动暂停该会话。

- 正文视图每行采用 `显示名: 单行消息`，独立编号视图每行对应一个发送者 QQ 号。两者需要逐行吻合。当前通道覆盖可读的文本消息。
- 初次打开会话只建立历史游标。处理完成的新增消息会确认到 SQLite。可见历史截断或重排时暂停该会话。核对缺口后可改 `history_epoch` 并重启以建立新基线，旧游标留在账本中。
- 常规文本视图的游标同时校验正文和已确认段的发送者编号。旧账本在下次成功核对时补齐发送者凭据。同一本账本由一个桥接会话持有。
- `allow_send` 默认为 `false`。隔离验收时可设为 `true`，此时仅向精确配置且当前可验证的对象发送单行文本。发送回执来自本机可见历史和独立发送者编号。真实端到端验收还需要接收端读回。当前群文本会使用普通消息，QQ 的实际 `@`、引用、媒体和管理类动作需另有驱动实现。
- 面板分别报告账号核验和通道就绪。当前账号已核验，且至少有一个可见会话的身份、逐条发送者和历史游标通过检查时，通道才会显示在线。面板也会报告历史缺口和已暂停的会话数。资料和空间配方的真机覆盖需要单独核验。

### Linux QQ 消息气泡

在 Linux 中，可为会话增加 `qq_title`，值为官方 QQ 窗口中精确显示的会话标题。将 `history` 设为 `class:chat-msg-area__vlist`，将 `target.control` 设为 `class:buddy-profile__header-uid`，并省略 `author_history`、`input` 和 `send`。保持群成员栏可用，`account.control` 需要提供独立、可重复读取的登录账号 QQ 号。

此模式默认只接收。它从已核验的会话资料卡读取 QQ 号或群号，并按气泡位置和方向接收纯文本。群聊只对配置中明确列出的发言者打开该条气泡的头像资料卡，核对 QQ 号后恢复会话资料卡。正文、发言者或会话证据变化时保留游标，状态中的 `awaiting_qq_proof` 会反映正在等待核验的会话数。

隔离发送验收可设置 `allow_send: true`。插件要求会话号码、编辑器和发送按钮位于同一个 QQ 窗口，保留已有草稿，并在提交前再次复核草稿、账号、会话及历史。编辑器可通过 AT-SPI 写入或在私有 X11 会话中粘贴 UTF-8，后一种方式要求空剪贴板和 QQ 窗口焦点。新增的本机出站气泡才会产生本机回执。投递账本为每个回复片段提供稳定操作标识，回执丢失时重新核对已有气泡。贴图、引用及附件仍须单独适配。

## Linux 云服务器会话

云端使用独立非 root 用户、独立图形会话和持久化客户端目录。将已校验的官方 Linux QQ 解包到部署根目录的 `vendor/`，将 Xvfb、AT-SPI 等发行版组件解包到 `runtime/`，将本仓库的原生模块放到 `code/`。官方包附带的 Chrome 沙箱必须保持有效。系统安装和生产 OneBot 通道独立于此图形会话。

在已经准备好组件、非 root 用户和状态目录的节点上，可以安装仓库内的 systemd 单元。服务启动时创建私有挂载命名空间，以同一个 Linux 用户重用 `/var/lib/qingyi-native-qq-lab` 内的 QQ 登录资料。单元会先停掉使用同一资料目录的旧测试服务。

```sh
sudo install -m 0644 deploy/qingyi-native-qq-desktop.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now qingyi-native-qq-desktop.service
systemctl show qingyi-native-qq-desktop.service -p ActiveState -p MainPID -p NRestarts
```

Xvfb 只接受使用会话凭据的本机连接。读取登录二维码时用 SSH 读取图形会话的指定区域。D-Bus 地址写在状态目录的 `run/desktop-dbus`，原生桥接进程须以同一 Linux 用户加入此会话。Linux 默认枚举最多 1536 个控件，正文与发送者控件通过同一次范围校验读取，减少每次收件的重复枚举。超出范围时保留游标并暂停操作。

登录态观察可以使用 `python3 -B -m desktop.qq_native.session_health --help`。观测器每轮跟随 systemd 主进程和最新桌面总线，以专用桌面用户只读检查官方客户端的界面。它按同一 QQ 进程连续可观测的时段统计，分别保存重新登录界面、离线提示、进程更换与观察缺口。`signed_in_surface` 只证明可访问性树显示登录后界面。消息端到端联通性根据真实回执单独计量。

原生通道暂时无法核验账号时，会退避检查。默认相邻检查间隔从 1 秒增至最多 8 秒，恢复后回到常规间隔并继续使用持久化的消息游标。登录凭据失效时保留状态，等官方客户端重新登录。

官方 QQ 提示重新扫码时，可使用原状态目录恢复登录。从会话标题打开的资料卡可以核对 QQ 号或群号。部分入站文本气泡在正文容器使用 `container--others` 标记方向。群消息的单条发言者可以通过该消息头像打开的资料卡核对 QQ 号。真机验收分别记录设备上的发送读回、接收端是否收到，以及新消息能否在云端被读取。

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

## 采样与回放

在自己的测试桥接进程设置 `QQ_ONEBOT_TRACE=1` 可记录消息段形态、字段是否存在、动作回包状态和耗时。文件位于 `DATA_DIR/qq_transport_shapes.ndjson`，保留当前和上一段，各最多 2 MiB。文件里没有正文、QQ 号、附件地址或认证信息。

```text
python -B verify_qq_native.py --replay-trace <采样文件.ndjson>
python -B tests/run_all.py test_native_qq_bridge test_onebot_media_and_pwa_voice
```

回放用合成内容检查现有的段规范化。主验收脚本还运行私聊和群聊的原生测试窗，核对收件、出站读回及重复提交。真实 QQ 验收单独记录客户端版本、系统和对端回执。

## 查看控件

```text
python -B -m desktop.qq_native probe --pid <pid>
python -B -m desktop.qq_native catalog --pid <pid> --out <本地文件.json>
```

`probe` 输出控件和模式的数量。 `catalog` 另存控件名和稳定 ID，文件可能涉及聊天或联系人，应留在本地。运行进程需要和目标应用处于同一用户桌面。Windows 的精确定位由系统按控件属性搜索。Linux 的操作在扫描不完整、同名或结果不可读时停止。

Windows 可在 `probe` 或 `catalog` 后加 `--raw`，读取同一 QQ 进程主窗口的原始无障碍视图。这个模式用于查找稳定的读取与提交控件，输出 `complete` 表示本次枚举是否完整。

选择器也支持 `class:<精确类名>`。在 Linux 上类名来自 AT-SPI 的公开控件属性，在 Windows 上来自 UI Automation。类名仍须唯一，并通过账号、目标和读回等工作流核验。

## 工作流

工作流从已打开的目标页面开始。每个计划都指定两个独立、可读回的控件证明账号和目标。选择器可写为 `id:<稳定ID>` 或 `name:<准确名称>`，省略前缀时按准确名称匹配。

当前通用配方支持 `chat.read`、`chat.private`、`chat.group`、`chat.forward`、`profile.signature`、`profile.avatar`、`profile.nickname`、`profile.description`、`space.read`、`space.publish`、`space.edit`、`space.comment`、`space.like` 和 `space.visibility`。具体 QQ 版本的每个配方需要实际界面提供准备字段、提交控件和可读回结果。测试窗口验证配方逻辑，真机覆盖按实际计划的结果记录。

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

私密发布和编辑都需要显式的 `audience`，它指向编辑器中显示**已选**可见范围的控件。打开的菜单若只是列出一个「仅自己可见」选项，该选项不能用作凭据。发布时 `account` 和 `target` 分别读回当前登录号和空间所有者号，两者必须一致。编辑时 `owner` 读回空间所有者号，`target` 是那条动态的稳定编号。所有校验控件必须来自同一窗口。

Linux 官方 QQ 的「空间」入口会交给桌面的默认浏览器。在隔离桌面上通过 Firefox 验收时，权限下拉菜单通过悬停展开，选中后由编辑器旁的按钮显示「仅自己可见」。发布的真机证据来自刷新后的「我的说说」。在同一条动态中同时核对正文和「仅自己可见」标记。

若实际客户端提供显式的「可见范围」按钮，可在 `audience` 加 `"pick": "可见范围"`。插件会打开该选择器，选择精确匹配 `equals` 的私密项，随后从编辑器的已选范围读回。已有草稿会在更改范围前被发现并保留。

私密动态的 `expected` 采用 `仅自己可见\t正文` 的单条记录格式。`receipt` 要从同一动态读取可见性与正文。当前页面是最新动态在前时，在发布计划中加 `"receipt_order": "newest_first"`。准备和提交时都会复核选中的可见性。如果已有草稿、可见性变动或回执缺失，账本会保留结果供核对。运行隔离 Linux 验收时，还会检查跨窗口借用凭据、公开选项拦截及回执丢失后的防重。

```sh
python3 -B verify_qq_native.py --linux-lab --space-rounds 48
```

旧版发布计划可以用 `retire` 保留结果不明的记录并解除暂停。实际提交需要提供新版计划和选中可见性凭据。

进程内通道可在本地配置的 `workflows` 对象中登记逐项授权的配方，键名用作 `operation_id`。`get_native_workflows` 列出已登记的操作，`run_native_workflow` 仅接受 `{"id": "已登记的标识"}`。正文、对象与控件都在本地配置中确定。真实 QQ 验收由已打开的官方界面及其读回决定。

```text
python -B -m desktop.qq_native run --pid <pid> --plan <plan.json>
python -B verify_qq_native.py --live-pid <pid> --plan <plan.json> --apply --state <journal.sqlite3> --require-live
```

使用同一个账本保存同一套操作。账本记录准备阶段，再在原生提交前持久化提交阶段。提交前在原生请求中再次核对账号、目标、填充值和原结果。`not_submitted` 表示准备失败或驱动明确在调用前拒绝，恢复后可以用原计划和原 ID 继续。`unknown` 表示提交结果不明，使用原 ID 只复查，不重发。同一账本中的账号与目标组合有未确认提交时，会暂停这个组合的新操作，直至原 ID 取得读回证据。已有回执的 ID 直接返回历史证据。旧账本中标记为已验证的回执保留，未验证且缺少提交阶段的记录保持不明确。账本只保存操作 ID、指纹、阶段和基线摘要。

核对客户端后仍无法取得回执，可以用 `python -B -m desktop.qq_native retire --plan <原计划.json> --state <journal.sqlite3>` 解除该目标的暂停。原操作 ID 会保留为结果不明，之后仍不会再次提交。

`poll --pid <pid> --plan <read-plan.json>` 第一次建立可见历史游标。之后传入上次的 `--cursor` 可读新增行。默认读取完整快照，包括末尾无换行的最后一行。能明确以 CR、LF 或 CRLF 结束每条记录的历史视图，可在读取计划中加 `"line_mode": "terminated"`。此时未换行的末尾片段保持待处理，结束后才产生事件。消费成功后再保存返回的游标，同一游标回读会获得一致的事件 ID。窗口裁剪、重排或已确认历史改写会报 `gap`，需要重新建立游标并记录覆盖缺口。
