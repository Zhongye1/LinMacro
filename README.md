<div align="center">

<img src="src/macrotool/icon.png" width="110" alt="LinMacro logo">

# LinMacro

**Linux 下的宏与连点器自动化工具**
**Macro & auto-clicker automation for Linux**

录制并回放鼠标与键盘宏，运行自动连点器，用全局触发键启动它们。
Linux 优先——同时支持 X11 与 Wayland，包括 KDE Plasma 与 GNOME。

Record and replay mouse and keyboard macros, run an auto clicker, and fire
either one from global triggers. Built for Linux first — X11 and Wayland,
including KDE Plasma and GNOME under Wayland's input restrictions.

[English](#english) · [中文](#中文)

> **Derived from [Macro Tool](https://github.com/YatoVoid/Macro-Tool) by
> YatoVoid (MIT).** The input backends, playback engine, recorder, point
> picker and base UI come from Macro Tool 2.0.0. This fork keeps that
> foundation and adds per-macro triggers, a macro library, control-flow
> steps, variables and clicker profiles.
> **基于 Macro Tool 2.0.0（MIT）派生**：输入后端、回放引擎、录制器、取点器
> 与基础界面来自上游；本分支在此之上加入每宏触发器、宏库、控制流步骤、
> 变量与连点方案。

</div>

---

## English

### Screenshots

| Macro editor | Macro triggers | Auto clicker |
|---|---|---|
| <img src="docs/screenshot-editor.png" width="280"> | <img src="docs/screenshot-triggers.png" width="280"> | <img src="docs/screenshot-clicker.png" width="280"> |

*The interface ships in English and Chinese; pick one under Options > Language.*

### Why LinMacro

- **Wayland works.** Most macro tools stop at X11. LinMacro talks to the
  kernel directly: a virtual keyboard and pointer via `/dev/uinput` send the
  input, and hotkeys are read straight from `/dev/input` — the same approach
  as Steam Input. One `usermod` and it runs on KDE Plasma, GNOME and
  compositors that never expose a global-hotkey API.
- **Triggers, not just hotkeys.** Every macro and clicker profile can bind a
  key, shortcut or mouse button and decide what the key means: press, release,
  toggle or hold. F9 arms them all, F10 stops everything.
- **A real macro language.** Loops, conditionals, variables and macro calls —
  not a flat list of recorded events. Recordings stay editable because typing
  becomes one step and pointer paths become gliding moves.
- **Built for long runs.** Playback is measured against the clock, so a
  100 ms loop stays at 10 per second after an hour. Anything still held when
  playback stops is released, and the screen is kept awake.

### Features

- **Macro library.** Any number of macros in one list, each with its own
  trigger, playback options and steps; saved automatically as you edit.
- **Triggers.** Bind a macro to a key, shortcut or mouse button; choose press,
  release, toggle or hold. Optional pass count, daily time window and
  stop-immediately.
- **Record once, replay forever.** Clicks, typing, shortcuts, scrolling and
  pointer movement are recorded with their timing.
- **Steps for real work.** Click, move, scroll, key, text and wait, plus
  control flow: `Loop`, `If / Else`, `Set variable`, `Run macro`.
- **Clicker profiles.** Several saved auto-clicker setups with independent
  triggers; switch at any time.
- **Pick points on screen.** Frozen screen, crosshair, magnifier; drag
  existing points to move them.
- **Global hotkeys.** F9 arms triggers, F10 stops them all, F8 records —
  even when another app has focus.
- **中文 / English UI.** Switch under **Options > Language** (or set
  `QUICKINPUT_MACRO_LANG=en`).
- **Theme and tray icon.** Follow system / Light / Dark; the tray icon
  carries a state badge (idle, playing, recording, counting down).

### Install from source

Needs Python 3.10+ and PySide6.

```
git clone <this repository>
cd LinMacro
python -m venv .venv
.venv/bin/pip install -e . pytest
.venv/bin/linmacro
```

With [uv](https://docs.astral.sh/uv/): `uv run linmacro`.

#### Wayland setup

Wayland doesn't let one app send input to another or read the keyboard
globally. Like Steam Input, LinMacro creates a virtual keyboard and pointer
through the kernel (`/dev/uinput`) and reads hotkeys from your input devices
(`/dev/input`). Grant access once:

```
sudo usermod -aG input $USER
```

Then log out and back in. Some systems also need the uinput module at boot:

```
echo uinput | sudo tee /etc/modules-load.d/uinput.conf
sudo modprobe uinput
```

X11 uses pynput and needs none of this. To force a backend, set
`MACRO_TOOL_BACKEND=pynput` or `uinput`.

### Using it

The window has three tabs:

| Tab | What's there |
|---|---|
| **Auto clicker** | Named clicker profiles: interval, button, hold, point, count, trigger |
| **Macro triggers** | The macro library on the left, the selected macro's trigger settings on the right |
| **Macro editor** | The selected macro's steps and playback options |

| Action | How |
|---|---|
| New macro | `New` under the library, or the File menu |
| Rename, duplicate, remove | Double-click a name; right-click for the rest |
| Trigger key | Select the macro, click the **Key or shortcut** field in the trigger tab, press the key; **Capture** also records a mouse button |
| Enable or disable a macro | Tick its **Enabled** box |
| Record | Press **F8**, do the task once, press F8 again |
| Play the selected macro now | `Run this macro` in the Macro editor tab |
| Import / export | File menu; files are plain JSON |

#### Trigger modes

| Mode | Behaviour |
|---|---|
| Press | Starts on key down. Count 0: releasing stops it. With a count: runs that many passes |
| Release | Starts on key up. Press again while a count-0 run is active to stop it |
| Toggle | Each press starts or stops |
| Hold | Runs while the key is held |

**Run** is the number of passes per trigger (`Until stopped` when 0).
**Time window** (`09:00-17:00`, overnight allowed) gates runs to that part of
the day. **Stop immediately** interrupts the current pass.

Triggers start disarmed: nothing fires until **F9** arms them. **F10**
disarms and stops every run. On Wayland, arming takes over the relative
pointer devices so mouse-button triggers (e.g. "hold left button to
auto-click") work without the target seeing the physical button held down;
movement and other buttons are forwarded through a virtual mouse.

#### Control flow

| Step | Fields |
|---|---|
| Loop / End loop | Repeat count: number or expression, e.g. `3` or `n + 1` |
| If / Else / End if | Condition, e.g. `n > 2 and name == "farm"` |
| Set variable | Name and value expression |
| Run macro | Another macro in the library (depth limit 8) |

Expressions support variables, arithmetic, comparisons, `and/or/not`, string
concatenation and a small function set (`abs`, `int`, `float`, `str`, `len`,
`min`, `max`, `round`, `lower`, `upper`). A loop is capped at 1,000,000
iterations.

#### Command line

`linmacro-cli` plays a saved macro without opening the window:

```
linmacro-cli play farm.json
linmacro-cli play farm.json --repeat 0 --stop-after 3600
linmacro-cli check farm.json
```

`--repeat N` · `--stop-after SECONDS` · `--speed X` · `--delay SECONDS` ·
`--stop-key KEY` · `--screen WxH` (Wayland only). Exit codes: `0` ok, `1`
playback error, `2` bad file, `3` input unavailable.

### Files and settings

Data lives under `~/.config/LinMacro/LinMacro/`:
`library.json` (macro index, triggers, clicker profiles) and
`macros/<id>.json` (one plain-JSON macro per file). Settings use Qt's
`QSettings`; edits are saved automatically.

### Limits

- Linux is the target platform. Windows and macOS packages are built and
  published, but **experimental**: they use the pynput backend inherited from
  upstream (Win32 `SendInput` / macOS CGEvent) and the fork's newer features
  (triggers, macro library, tray) are untested there. Known platform notes:
  Windows needs admin rights to click into admin apps; macOS needs
  Accessibility + Input Monitoring granted on first launch, and its point
  picker can't show live pixels.
- On Wayland, typing uses the US keyboard layout (no accented letters/emoji).
- No window matching, screen capture, image recognition or OCR.
- Triggers are read from evdev without grabbing devices, so a hotkey also
  reaches the focused application.

### Development

Managed with [uv](https://docs.astral.sh/uv/); see the `Makefile`.

```
uv sync          # create .venv
uv run linmacro  # start the app
make check       # ruff lint + format check + tests
make test-x11    # real-input tests (needs Xvfb and xdotool)
```

## License

MIT. The fork keeps the upstream `LICENSE` and attribution; the original
project is [Macro Tool](https://github.com/YatoVoid/Macro-Tool).

---

## 中文

### 截图

| 宏编辑器 | 宏触发 | 自动连点 |
|---|---|---|
| <img src="docs/screenshot-editor-zh.png" width="280"> | <img src="docs/screenshot-triggers-zh.png" width="280"> | <img src="docs/screenshot-clicker-zh.png" width="280"> |

*界面默认中文，可在 选项 > 语言 中切换英文。*

### 为什么选 LinMacro

- **Wayland 真正可用。** 多数宏工具止步于 X11。LinMacro 直接与内核打交道：
  通过 `/dev/uinput` 创建虚拟键盘与指针发送输入，从 `/dev/input` 直接读取
  热键——和 Steam Input 同一套方案。一条 `usermod` 命令，即可在 KDE
  Plasma、GNOME 以及任何不提供全局热键 API 的合成器上运行。
- **是触发器，不只是热键。** 每个宏和连点方案都能绑定按键、组合键或鼠标
  键，并决定按键的含义：按下、松开、切换或按住。F9 一次性布防，F10 全部
  停止。
- **真正的宏语言。** 循环、条件、变量与宏调用——不是一串扁平的录制事件。
  录制结果保持可编辑：打字变成一步，指针轨迹变成平滑移动。
- **为长时间运行而生。** 回放按真实时钟计时，100 ms 循环跑一小时仍是每秒
  10 次。回放结束时任何仍被按住的键和鼠标都会被释放，屏幕保持唤醒。

### 功能

- **宏库。** 一个列表管理任意数量的宏，每个宏有独立的触发键、播放选项和
  步骤；编辑时自动保存。
- **触发器。** 把宏绑定到按键、组合键或鼠标键；可选按下/松开/切换/按住
  四种模式、次数上限、每日时间窗口与立即停止。
- **录一次，回放无数次。** 点击、打字、快捷键、滚动和指针移动连同时间间
  隔一起录制。
- **面向实际工作的步骤。** 点击、移动、滚动、按键、文本、等待，外加控制
  流：`循环`、`如果/否则`、`设置变量`、`运行宏`。
- **连点方案。** 多套自动连点配置，各自带触发键，随时切换。
- **屏幕取点。** 冻结画面 + 十字线 + 放大镜；可拖动已有点位微调。
- **全局热键。** F9 布防触发、F10 全停、F8 录制——即使别的窗口在前台。
- **中英双语。** 在 选项 > 语言 中切换（或设置 `QUICKINPUT_MACRO_LANG=en`）。
- **主题与托盘图标。** 跟随系统/浅色/深色；托盘图标带状态徽标（空闲、
  播放中、录制中、倒计时）。

### 从源码安装

需要 Python 3.10+ 与 PySide6。

```
git clone <本仓库>
cd LinMacro
python -m venv .venv
.venv/bin/pip install -e . pytest
.venv/bin/linmacro
```

装了 [uv](https://docs.astral.sh/uv/) 的话：`uv run linmacro`。

#### Wayland 设置

Wayland 不允许一个应用向另一个应用发送输入，也不允许全局读键盘。和 Steam
Input 一样，LinMacro 通过内核创建虚拟键盘和指针（`/dev/uinput`），并从输入
设备（`/dev/input`）读取热键。只需授权一次：

```
sudo usermod -aG input $USER
```

注销并重新登录。部分系统还需要在启动时加载 uinput 模块：

```
echo uinput | sudo tee /etc/modules-load.d/uinput.conf
sudo modprobe uinput
```

X11 使用 pynput，无需任何设置。要强制指定后端，设置
`MACRO_TOOL_BACKEND=pynput` 或 `uinput`。

### 使用方法

窗口有三个标签页：

| 标签 | 内容 |
|---|---|
| **自动连点** | 具名连点方案：间隔、按键、按住时长、位置、次数、触发键 |
| **宏触发** | 左侧宏列表，右侧当前宏的触发设置 |
| **宏编辑器** | 当前宏的步骤与播放选项 |

| 操作 | 方式 |
|---|---|
| 新建宏 | 列表下方的 `新建`，或文件菜单 |
| 重命名、复制、删除 | 双击名称；其余用右键菜单 |
| 触发键 | 选中宏，在触发页点击 **按键或快捷键** 输入框后按键；**捕获** 还能录制鼠标键 |
| 启用/停用宏 | 勾选 **启用** 一栏 |
| 录制 | 按 **F8**，做一遍任务，再按 F8 结束 |
| 立即播放当前宏 | 宏编辑器页的 `运行此宏` |
| 导入/导出 | 文件菜单；文件是纯 JSON |

#### 触发模式

| 模式 | 行为 |
|---|---|
| 按下 | 键按下时开始。次数为 0 时松开即停；有次数则跑完指定轮数 |
| 松开 | 键松开时开始。次数为 0 的运行中再按一次可停止 |
| 切换 | 每按一次开始/停止 |
| 按住 | 按住期间运行 |

**运行** 是每次触发的轮数（0 表示直到停止）。**时间窗口**（`09:00-17:00`，
支持跨夜）限制运行的时段。**立即停止** 会中断当前一轮。

触发器默认未布防：按 **F9** 之前不会触发任何宏。**F10** 解除布防并停止
全部运行。在 Wayland 上，布防会接管相对指针设备，因此鼠标键触发（例如
“按住左键自动连点”）不会让目标应用看到物理按键一直被按住；移动和其他
按键通过虚拟鼠标转发。

#### 控制流

| 步骤 | 字段 |
|---|---|
| 循环 / 结束循环 | 重复次数：数字或表达式，如 `3` 或 `n + 1` |
| 如果 / 否则 / 结束条件 | 条件，如 `n > 2 and name == "farm"` |
| 设置变量 | 变量名与值表达式 |
| 运行宏 | 库中的另一个宏（深度上限 8） |

表达式支持变量、算术、比较、`and/or/not`、字符串拼接以及一小 组函数
（`abs`、`int`、`float`、`str`、`len`、`min`、`max`、`round`、`lower`、
`upper`）。循环上限 1,000,000 次。

#### 命令行

`linmacro-cli` 不开窗口直接回放已保存的宏：

```
linmacro-cli play farm.json
linmacro-cli play farm.json --repeat 0 --stop-after 3600
linmacro-cli check farm.json
```

`--repeat N`（次数）· `--stop-after SECONDS`（限时）· `--speed X`（倍速）·
`--delay SECONDS`（延迟启动）· `--stop-key KEY`（停止键，默认 F10）·
`--screen WxH`（仅 Wayland）。退出码：`0` 正常结束，`1` 回放出错，`2`
文件或参数错误，`3` 输入不可用。

### 文件与设置

数据在 `~/.config/LinMacro/LinMacro/`：`library.json`（宏索引、触发器、
连点方案）与 `macros/<id>.json`（每宏一个纯 JSON 文件）。设置用 Qt 的
`QSettings`；编辑自动保存。

### 限制

- Linux 是目标平台。Windows 和 macOS 安装包会构建并发布，但属于**实验性**：
  它们使用继承自上游的 pynput 后端（Win32 `SendInput` / macOS CGEvent），
  本分支新增的功能（触发器、宏库、托盘）在那些平台上未经测试。已知平台
  差异：Windows 需要管理员权限才能操作管理员应用；macOS 首次启动需授予
  辅助功能与输入监控权限，且取点器无法显示实时像素。
- Wayland 下打字使用美式键盘布局（不支持重音字母与 emoji）。
- 没有窗口匹配、截屏、图像识别或 OCR。
- 触发键从 evdev 读取且不抢占设备，热键同时会到达焦点应用。

### 开发

环境用 [uv](https://docs.astral.sh/uv/) 管理，常用任务在 `Makefile`：

```
uv sync          # 创建 .venv
uv run linmacro  # 启动应用
make check       # ruff lint + 格式检查 + 测试
make test-x11    # 真实输入测试（需要 Xvfb 和 xdotool）
```

## 许可

MIT。本分支保留上游 `LICENSE` 与署名；原始项目是
[Macro Tool](https://github.com/YatoVoid/Macro-Tool)。
