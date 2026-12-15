# 一步一步怎么做

## 0. 准备

- 一条你想拆的参考片（自己拍的、有授权的，或者只自己看着学的）。
- 拆解：装 [rea-video](https://github.com/JuneYaooo/rea-video)，按它的说明装好。
- 生成：两个 ComfyUI，装好 MiniMax H3-Image 和 H3 的模型（H3 全家桶的下载地址、放哪个文件夹，见本仓库的 [h3-mv](../../h3-mv/README.md)）。出首帧用一个（我们用 :8190），出视频用另一个（:8188）。
- 剪辑：ffmpeg。
- 参考图：每个主要人物一张脸的参考图，放进 ComfyUI 的 input 文件夹。

## 1. 拆解

用 rea-video 的 `decompose` 拆参考片，得到 `breakdown.json` 和分镜图。要用到的字段：

- 每个镜头的起止时间（`shots[i].start`、`end`）。
- `aspects.framing / camera / lighting / grade` 里的 `result`：景别、运镜（推、拉、摇、固定）、光线方向和明暗比、饱和度和对比度。

**注意：有的镜头这几项的结论是空的**（我们那条预告片 42 个镜头里有 7 个）。有的镜头工具还会给出错的判断，比如把一个人在说话的镜头判成「静态图 + 推拉」。数字只当参考，每个镜头都要自己对着原片看一眼。

## 2. 写语义表

见 [templates/shot_semantics.template.md](../templates/shot_semantics.template.md)。一个镜头一行：人物、动作、道具、情绪、白天夜里、有没有下雨。

## 3. 写 plan.json

复制 `scripts/plan.example.json`，每个镜头写：

- `dur`：时长（秒），照参考片的镜头时长。
- `cast`：谁出现，对应 `refs` 里的参考图。
- `image`：首帧的文字：景别、人物位置、环境、光线、情绪，来自 JSON 和语义表。
- `motion`：动作的文字：镜头怎么动，人物做什么。

写提示词只写想要的东西，不写人名和片名。`python scripts/plan.py plan.json` 会打印每个镜头的首帧提示词和帧数。

## 4. 出首帧、出视频

```
python scripts/h3_image.py plan.json frames 1       # 每个镜头一张首帧，种子 1
python scripts/h3_video.py plan.json frames clips 1  # 首帧做成 3 到 5 秒的视频
```

第一次用，先只跑一个镜头：在命令最后加镜头号，比如 `... frames 1 1`。不满意的镜头换一个种子重做，`assemble.py` 的 `picks` 里写用哪个种子。

## 5. 拼接和调色

```
python scripts/assemble.py plan.json clips cards remake_raw.mp4
CARDS=1,2 python scripts/tone_match.py breakdown.json reference.mp4 remake_raw.mp4 grade.json
GRADE_JSON=grade.json python scripts/assemble.py plan.json clips cards remake.mp4
```

调色只压暗：AI 的画面比电影亮很多，提亮会让皮肤发荧光。

## 6. 配乐（可选）

让一个能听音频的模型描述参考配乐（乐器、拍号、速度、调式、段落），照着写 `music/ace_step_spec.example.json` 那样的参数，用 ACE-Step 做纯器乐，再用 `scripts/shape_music.py` 把响度对到参考配乐的曲线上。做出来的是**同样气质的新音乐**，不是原曲的旋律。

## 7. 检查

- 对着参考片一个镜头一个镜头对：人物在做的事、情绪、白天夜里、天气。
- 说话的镜头，成片没有声音就会像对着镜头讲话。换成不说话的镜头，或者配声音。
- 同一个角色在不同镜头里脸会变。每个镜头都用同一张脸参考图，并且再检查。
