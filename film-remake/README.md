# 拆一条电影预告片，再用开源模型照着做一遍

这是视频《用 AI 拆解电影预告片的每个镜头，再用开源模型照着做一遍》里用到的脚本和做法。我们拿一条 2000 年电影的预告片做练习：先把它拆成一个个镜头，量出景别、运镜、光线、色彩，再给每个镜头写一行语义（谁在做什么、什么情绪），然后用开源模型一个镜头一个镜头重做。

**这个仓库里没有任何原片的画面、帧、声音，也没有那部片子的逐镜头描述。** 示例用的是虚构的镜头。你要拆谁的片子，用你自己的片子。

## 流程

```
你的参考片 ──rea-video 拆解──▶ breakdown.json（镜头时间、景别、运镜、光线、色彩）
                                    │
              逐镜头语义表（templates/）  ◀── 每镜抽三帧看，写人物、动作、道具、情绪
                                    │
                         plan.json（每个镜头的首帧提示词、动作提示词）
                                    │
   scripts/h3_image.py  首帧（H3-Image）──▶  scripts/h3_video.py  视频（H3）
                                    │
              scripts/assemble.py  按参考片的镜头顺序和时长拼起来
              scripts/tone_match.py  逐镜头压暗，往参考片的亮度靠
              scripts/shape_music.py  配乐的响度起伏对到参考配乐上
```

## 里面有什么

| 路径 | 作用 |
|---|---|
| `scripts/plan.py`、`scripts/plan.example.json` | 镜头计划的格式和一份虚构的示例（三个镜头） |
| `scripts/h3_image.py` | 用 MiniMax H3-Image 出首帧（ComfyUI API） |
| `scripts/h3_video.py` | 用完整版 MiniMax H3 把首帧做成视频（ComfyUI API） |
| `scripts/assemble.py` | 按顺序和时长拼成整条 |
| `scripts/tone_match.py` | 逐镜头调色，只压暗，不提亮 |
| `scripts/shape_music.py` | 配乐响度对曲线 |
| `music/ace_step_spec.example.json` | ACE-Step 纯器乐配乐的参数示例 |
| `templates/shot_semantics.template.md` | 逐镜头语义表的模板和写法，还有我们踩过的坑 |
| `docs/workflow.md` | 一步一步怎么做 |
| `docs/licenses.md` | 用到的工具和模型的许可，哪些我们核对过、哪些没有 |
| `docs/astra_codex.md` | 可选：让一个能看视频的模型（要付费）也来拆一遍 |

## 和 rea-video 的关系

拆解这一步完全是 [rea-video](https://github.com/JuneYaooo/rea-video)（作者 JuneYaooo，Apache-2.0）做的，没有它，这套做法的第一步就没有。**本仓库没有复制它的代码**，只读它输出的 `breakdown.json`。

它自己也带复刻的流程：据它的文档，生成走云端模型接口（配套的 capsule-cinema 技能，要自己配各家的密钥）。我们另走一条路，所以这个仓库补的是它没有的部分：

| | rea-video | 本仓库 |
|---|---|---|
| 拆解（镜头、景别、运镜、光线、色彩） | 有，这是它的核心 | 直接用它的，不重做 |
| 语义层（人物、动作、道具、情绪、白天夜里） | 预留了字段，给能看视频的模型填 | 一张逐镜头语义表的模板和写法 |
| 生成 | 云端模型 | 开源模型（H3-Image、H3），在自己的机器上 |
| 提示词 | 工具给出建议 | `plan.json`：把数字和语义表写成每个镜头的提示词 |
| 调色、配乐 | 没有 | 逐镜头压暗、配乐响度对曲线 |

## 先说清楚的几件事

- **拆解**用的是别人的开源工具 [rea-video](https://github.com/JuneYaooo/rea-video)（Apache-2.0），主要靠传统图像处理，CPU 就能跑，不用接口密钥。我们在一台 DGX Spark 上拆过一条 4 分 19 秒的片子，用了 4 分 29 秒，没用显卡。在家用电脑上我们没有实测。
- **生成**这一步，我们用的是 Spark 上的完整版 MiniMax H3，内存要 100 GB 以上，**家用电脑跑不了**。想在家用电脑上做，要换成别的视频模型，`h3_video.py` 里的 `graph()` 要自己改。「家用电脑也能做」这句话，只对拆解、语义表、调色这几步成立。
- 这些脚本是我们跑通过的脚本整理出来的。整理时加了 `plan.json` 这一层，`plan.py`、`assemble.py` 在虚构的示例上跑过；`h3_image.py`、`h3_video.py` 改成读 `plan.json` 之后，**我们没有在 ComfyUI 上重新跑过**，第一次用请先只跑一个镜头。
- 复刻别人的电影，是拿来学习镜头语言的练习。不要把原片的画面和声音放进你发布的视频里。

## 许可

本仓库的脚本是 MIT（见上一级的 LICENSE）。用到的模型和工具各有各的许可，见 [docs/licenses.md](docs/licenses.md)，发布成片之前请自己再核对一遍。
