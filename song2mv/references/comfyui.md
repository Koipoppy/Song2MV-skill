# 从原画到原生视频帧

`scripts/comfy_i2v.py` 适用于本机 ComfyUI 的 MiniMax H3 首帧驱动工作流。用同一套 Python 环境运行 `mv.py` 和本脚本。已有视频或采用其他模型时，直接在 `take` 中指定成品素材，跳过此步骤。

## 准备首图

将 `image` 设为单张 PNG、JPEG 或 WebP，`take` 设为该条原片独占的新目录，如 `takes/03a`。路径相对 `plan.json`。`motion` 是送给模型的完整提示。把角色站位、动作起止、镜头运动、不可变化的道具和背景都写进去。`seed` 可选，默认由镜号稳定推导。

> 固定机位，岸上的人一直看着左侧远处的船尾。握手帕的左手从腰边慢慢举到肩上，轻挥两次，右手一直下垂。船顺着白色尾流向左上方的海面驶远，船身逐渐缩小，没人回头。保留原画用色和线条，不出现文字。

此工作流按 24 fps 生成，宽高均为 32 的倍数。例如超宽幅可直接尝试 1920×800。首图两边都应达到目标尺寸，先按目标比例构图。H3 会把首图拉到画幅内，比例偏差会改变人物和道具形状。先用一镜实测显存与运动。若需减负，优先检视冗余时长和可分开的动作，保留用户约定的输出档位。

## 核对本机配套

本例使用 8 步 Turbo 权重。通过参数传入本机 ComfyUI 下拉菜单中的实际名称，含子目录。脚本不下载权重。

| 参数 | ComfyUI 模型类别 | 默认名称 |
|---|---|---|
| `--unet` | `diffusion_models` | `minimax_h3_fl2va_pruned_int8_convrot.safetensors` |
| `--lora` | `loras` | `minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors` |
| `--clip` | `text_encoders` | `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` |
| `--vae` | `vae` | `minimax_h3_video_vae_int8_convrot.safetensors` |

在技能目录内运行以下命令，替换清单路径和镜号。自定义参数应在预检、提交、续跑时保持一致。

```sh
python scripts/comfy_i2v.py project/plan.json --dry-run --shot 03
python scripts/comfy_i2v.py project/plan.json --check --shot 03
python scripts/comfy_i2v.py project/plan.json --run --shot 03
```

- `--dry-run` 离线计算并写入项目下的 `.song2mv/*.graph.json`，供检查节点和参数。实际上传首图由 `--run` 完成。
- `--check` 只读本机 `/object_info`，检查节点和权重名称。它无法预测显存和实际生成质量。默认服务为 `http://127.0.0.1:8188`，`--url` 仅接受带端口的本机 HTTP 地址。
- `--run` 向本机上传首图，按清单顺序逐镜执行。可重复 `--shot 03 --shot 07`，省略时处理全表。只下载视频 PNG，原唱由剪辑阶段统一装入。脚本不会中断其他任务、清空队列或卸载模型。
- 支持 `BlockSparseAttention` 与 `spark-attn` 时，可在三次命令中都加 `--spark 20` 做对照。该值是精确保留的百分比，默认关闭。检查发丝、手指、窗格等连续帧后再决定是否批跑。

## 计算余量与续跑

用 `mv.py plan` 预查[叠化余量](project.md#定长叠化)。最少生成帧数为 `in_frame + 镜头有效帧数 + post_roll + --handles`。有效帧扣除结尾黑场，叠化前余量已含在入点内，后余量由下一镜的叠化决定。`--handles` 另留 4 帧供微调。脚本取至少 124 帧并向上对齐到 `17k + 5`。例如选取 129 帧、入点 8 帧、额外余量 4 帧，硬切时生成 141 帧，接 16 帧的叠化时需再留 8 帧，向上对齐后生成 158 帧。保持歌曲剪口不动。

脚本在 `take` 同级写入 `.<目录名>.song2mv.json`，保留工作流标识和任务号。超时或下载中断后，用同一命令继续查询和补齐缺帧。`--timeout` 默认每镜等待 3600 秒。队列仍可能在运行，先核对历史。若旧服务丢失提交回执或历史已清，检查 ComfyUI 输出中的 `song2mv/`，确认确实缺失后再换新目录重拍。保留原目录和回执以便回退。

改首图、动作、种子或生成参数时换新 `take`。仅调整剪辑入点时，已有原片足够就直接用 `mv.py check` 复核，避免重生成。
