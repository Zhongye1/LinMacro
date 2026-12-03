# LinMacro v2.1.0

**Macro & auto-clicker automation for Linux** — record and replay mouse and
keyboard macros, run an auto clicker, and fire either one from global
triggers. Works on X11 **and Wayland** (KDE Plasma, GNOME, …) via the same
kernel approach as Steam Input.

**Linux 下的宏与连点器自动化工具** —— 录制并回放鼠标与键盘宏，运行自动连点
器，并用全局触发键启动它们。通过和 Steam Input 相同的内核方案，同时支持
X11 与 Wayland（KDE Plasma、GNOME 等）。

## Highlights / 本版亮点

- **Per-macro triggers.** Bind a key, shortcut or mouse button to any macro
  or clicker profile; press / release / toggle / hold modes, pass counts,
  daily time windows. F9 arms everything, F10 stops it all.
  **每宏触发器**：为任意宏或连点方案绑定按键、组合键或鼠标键，支持按下 /
  松开 / 切换 / 按住四种模式、次数上限与每日时间窗口。F9 布防，F10 全停。
- **Three-tab UI (English / 中文).** Auto clicker, Macro triggers, Macro
  editor — follow system / light / dark themes, tray badge.
  **三页界面（中英双语）**：自动连点、宏触发、宏编辑器；跟随系统/浅色/深色
  主题与托盘状态徽标。
- **A real macro language.** Loops, conditionals, variables, `Run macro` —
  and recordings stay editable.
  **真正的宏语言**：循环、条件、变量、宏调用；录制结果保持可编辑。
- **Mouse-button triggers with device grab on Wayland.** "Hold left button
  to auto-click" works even under strict compositors.
  **Wayland 下的鼠标键触发**：即使合成器严格限制输入，"按住左键自动连点"
  也能工作。
- **CLI.** `linmacro-cli play farm.json --repeat 0` replays without a GUI.
  **命令行**：不开窗口直接回放。

## Downloads / 下载

| File | Platform |
|---|---|
| `linmacro_2.1.0_amd64.deb` | Debian/Ubuntu (verified on the build runner) |
| `linmacro-2.1.0-1.x86_64.rpm` | Fedora/openSUSE (install-verified) |
| `LinMacro-x86_64.AppImage` | Any distro, portable |
| `linmacro-linux-x86_64.tar.gz` | Portable tarball |
| `LinMacro-Setup.exe` · `LinMacro-portable.exe` | **Windows (experimental)** |
| `LinMacro-macos-arm64.dmg` · `LinMacro-macos-x86_64.dmg` | **macOS (experimental)** |

## Platform support notes / 平台支持说明

**Linux is the target platform.** The Windows and macOS artifacts are
**experimental**: they use the pynput backend inherited from upstream Macro
Tool (Win32 `SendInput` / macOS CGEvent), and this fork's newer features —
triggers, the macro library, the tray — are untested on those platforms.
Basic recording and replay should work; please report issues with the
platform in the title.

**Linux 是目标平台。** Windows 与 macOS 产物为**实验性**：它们使用继承自
上游 Macro Tool 的 pynput 后端（Win32 `SendInput` / macOS CGEvent），本分支
新增的功能——触发器、宏库、托盘——未在这些平台上测试。基本的录制回放应当
可用；反馈问题时请在标题注明平台。

Known platform notes / 已知平台差异:
- **Windows**: needs admin rights to click into admin apps / 需要管理员权限才能操作管理员应用
- **macOS**: grant Accessibility + Input Monitoring on first launch; the point picker can't show live pixels / 首次启动需授予辅助功能与输入监控权限；取点器无法显示实时像素

## Linux install / Linux 安装

Deb/RPM/AppImage need the `input` group for Wayland hotkeys:

```
sudo usermod -aG input $USER   # then log out and back in
```

From source:

```
git clone https://github.com/Zhongye1/LinMacro
cd LinMacro && pip install -e .
linmacro
```

Full docs: [README](https://github.com/Zhongye1/LinMacro#readme) (English & 中文).

**MIT** — derived from [Macro Tool](https://github.com/YatoVoid/Macro-Tool) by YatoVoid.
