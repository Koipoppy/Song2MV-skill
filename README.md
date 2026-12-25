# Song2MV

为 Codex 准备的中文 MV 制作技能。从你提供的原唱开始，按歌曲叙事设计分镜，整理实景与人物参考，生成动态原片，按动作剪辑，再交付字幕版和可逐镜反馈的审片版。

## 安装

把仓库中的 [song2mv](song2mv) 文件夹复制到 `$CODEX_HOME/skills/`，未设置该变量时使用 `~/.codex/skills/`。重新启动 Codex 或新开会话。在要用于剪片的 Python 3.10+ 环境安装三个依赖。

```sh
git clone https://github.com/Koipoppy/Song2MV-skill.git
cd Song2MV-skill
python -m pip install -r song2mv/requirements.txt
```

例如在 PowerShell 中，若默认位置尚未安装同名技能，可在仓库根目录执行以下命令。

```powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME ".codex" }
$skills = Join-Path $base "skills"
New-Item -ItemType Directory -Force -Path $skills | Out-Null
if (-not (Test-Path (Join-Path $skills "song2mv"))) {
    Copy-Item -LiteralPath ./song2mv -Destination $skills -Recurse
}
```

## 调用

> 用 $song2mv 按截图做两张独立封面。灯塔用即梦原画，机场用无字幕原片里挥手的瞬间。片名居中，不加阴影，按背景选颜色。保留两个视频原样。

[封面制作](song2mv/references/cover.md) 包含定位原片帧、校准片名位置和单独导出 PNG 的命令。

> 用 $song2mv 把这首歌做成完整的手绘动画 MV。根据歌词和乐句写故事，先给我看人物设计和三个关键镜头。用即梦出原画、本机 ComfyUI 做原生图生视频，保留原唱，交付歌词版和带镜号的审片版。

> 用 $song2mv 重剪现有工程。第 6 镜的背影走得太快，第 9 镜交接道具时换了手。只修这两镜，保留其余剪辑和歌词时码。

> 用 $song2mv 按这几页歌词和原唱做一部昭和电影质感的实拍风格 MV。从路人视角讲故事，核对婚俗和场景年代。片头把乐队介绍和歌词大意同时放在片名下方，不加阴影。让山茶花叠化到新娘脸上，保留原来的歌曲时码。

[《鵜戸参り》案例](song2mv/references/period-film.md) 说明如何安排旁观者视角、考据民俗、设计实拍夜景、处理片头和独立封面。[剪辑清单](song2mv/references/project.md) 支持可选片头、指定剪口的定长叠化和逐镜运动检查，已有硬切工程可继续使用。

[技能入口](song2mv/SKILL.md) 指导故事、考据和审片决策。[工程清单与命令](song2mv/references/project.md) 提供原创双镜示例和可独立运行的剪辑命令。已有 PNG 帧或视频即可离线剪片。歌词时码与原画需由创作者或代理准备，命令行不自动听写。

[即梦原画](song2mv/references/art.md) 和 [本机 MiniMax H3](song2mv/references/comfyui.md) 是可选生成路径。即梦需要对应工具和账号，本机 H3 需要运行中的 ComfyUI 与匹配权重。仓库不包含歌曲、影视素材、字体、模型或登录凭据。

在仓库根目录运行 `python -m unittest discover -s tests -v`，用临时合成素材测试，不会提交生成任务。
