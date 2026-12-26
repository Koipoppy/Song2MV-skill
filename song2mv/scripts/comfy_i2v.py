"""用本机 ComfyUI 的 MiniMax H3 从原画生成无损 PNG 序列。"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image

from mv import load_plan


def digest(data):
    return hashlib.sha256(data).hexdigest()


def image_name(path, w, h, label):
    data = path.read_bytes()
    with Image.open(io.BytesIO(data)) as im:
        if im.format not in {"JPEG", "PNG", "WEBP"} or getattr(im, "is_animated", False):
            raise ValueError(f"{label} 需要静态 PNG、JPEG 或 WebP")
        ext = im.format.lower()
        if im.width < w or im.height < h:
            raise ValueError(f"{label} {im.size} 小于目标画幅，请先准备高清原画")
        if abs(im.width * h / (im.height * w) - 1) > .03:
            print(f"{label}与目标比例相差超过 3%，请检查画面拉伸")
        im.verify()
    return "song2mv_" + digest(data) + "." + ext


def graph(plan, shot, args):
    sid, path = shot["id"], shot["image"]
    if not path or not shot["motion"].strip():
        raise ValueError(f"{sid} 缺少首图 image 或动作提示 motion")
    if shot["take"].suffix.lower() in {".mp4", ".mov", ".webm", ".mkv"}:
        raise ValueError(f"{sid} 图生视频的 take 应为新的 PNG 帧目录")
    w, h = plan["width"], plan["height"]
    if plan["fps"] != 24 or w % 32 or h % 32:
        raise ValueError("此 H3 工作流使用 24 fps，宽高均需为 32 的倍数")
    required = shot["in_frame"] + shot.get("source_frames", shot["frames"]) + shot.get("post_roll", 0)
    length = max(124, required + args.handles)
    length += (5 - length) % 17
    if length > 362:
        print(f"{sid} 共 {length} 帧，超过常用训练范围，请评估拆镜或显存")
    seed = shot.get("seed", int(digest(sid.encode())[:12], 16))
    g = {}

    def node(key, kind, **inputs):
        g[key] = dict(class_type=kind, inputs=inputs)
        return [key, 0]

    first = node("1", "LoadImage", image=image_name(path, w, h, f"{sid} 首图"))
    model = node("2", "UNETLoader", weight_dtype="default", unet_name=args.unet)
    model = node("3", "LoraLoaderModelOnly", model=model, strength_model=1.0, lora_name=args.lora)
    if args.spark:
        model = node("4", "BlockSparseAttention", model=model, selection="spark-attn",
                     start_percent=0., end_percent=1., dense_blocks="", min_tokens=12288,
                     extra_tokens=256, sink_conditioning="exact_kv_and_rows", verbose=False,
                     **{"selection.keep_percent": args.spark})
    clip = node("5", "CLIPLoader", type="minimax", device="default", clip_name=args.clip)
    vae = node("6", "VAELoader", vae_name=args.vae)
    cond = node("7", "MiniMaxH3ImageToVideo", clip=clip, vae=vae, first_frame=first,
                prompt=shot["motion"], width=w, height=h, length=length)
    if shot.get("last_image"):
        last = image_name(shot["last_image"], w, h, f"{sid} 尾图")
        g["7"]["inputs"]["last_frame"] = node("15", "LoadImage", image=last)
    noise = node("8", "RandomNoise", noise_seed=seed)
    guide = node("9", "BasicGuider", model=model, conditioning=cond)
    sampler = node("10", "KSamplerSelect", sampler_name="res_multistep")
    sigmas = node("11", "BasicScheduler", model=model, scheduler="simple", steps=8, denoise=1.)
    samples = node("12", "SamplerCustomAdvanced", noise=noise, guider=guide, sampler=sampler,
                   sigmas=sigmas, latent_image=["7", 1])
    video = node("13", "VAEDecode", samples=samples, vae=vae)
    prefix = "song2mv/" + sid + "-" + digest(json.dumps(g, sort_keys=True).encode())[:16]
    node("14", "SaveImage", images=video, filename_prefix=prefix + "/frame")
    return g


class LocalAPI:
    def __init__(self, url):
        m = re.fullmatch(r"http://(?:127\.0\.0\.1|localhost|\[::1\]):([0-9]{1,5})/?", url)
        if not m or not 0 < int(m[1]) < 65536:
            raise ValueError("--url 仅接受带端口的本机 HTTP 地址")
        self.host = "::1" if "[::1]" in url else "127.0.0.1"
        self.port = int(m[1])

    def call(self, path, body=None, mime="application/json", binary=False):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=60)
        try:
            conn.request("GET" if body is None else "POST", "/" + path, body,
                         {"Content-Type": mime} if body is not None else {})
            response = conn.getresponse()
            data = response.read()
            if response.status != 200:
                raise ValueError(f"ComfyUI HTTP {response.status} {data[:500].decode('utf8','replace')}")
            return data if binary else json.loads(data)
        finally:
            conn.close()

    def check(self, g, info=None):
        if info is None:
            info = self.call("object_info")
        missing = sorted({n["class_type"] for n in g.values()} - info.keys())
        if missing:
            raise ValueError("缺少 ComfyUI 节点 " + ", ".join(missing))
        for n in g.values():
            cls = n["class_type"]
            inputs = info[cls]["input"]
            required = inputs["required"]
            if cls == "MiniMaxH3ImageToVideo":
                if "last_frame" in n["inputs"]:
                    spec = required.get("last_frame") or inputs.get("optional", {}).get("last_frame")
                    if not spec or spec[0] != "IMAGE":
                        raise ValueError(f"本机 {cls} 不支持 last_frame 尾图输入")
                elif "last_frame" in required:
                    raise ValueError(f"本机 {cls} 要求尾图，请填写 last_image")
            for key, val in n["inputs"].items():
                if key == "image" or key not in required or not isinstance(val, str):
                    continue
                spec = required[key]
                choices = spec[0] if isinstance(spec[0], list) else (
                    spec[1].get("options") if len(spec) > 1 and spec[0] == "COMBO" else None)
                if spec[0] == "COMFY_DYNAMICCOMBO_V3":
                    choices = [option["key"] for option in spec[1]["options"]]
                if choices is not None and val not in choices:
                    raise ValueError(f"本机 {cls}.{key} 没有选项 {val}")

    def upload(self, path, name):
        data = path.read_bytes()
        if name.split(".")[0] != "song2mv_" + digest(data):
            raise ValueError(f"原画已变化，请重新检查 {path}")
        boundary = uuid.uuid4().hex
        header = (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; '
                  f'filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n')
        body = header.encode() + data + f"\r\n--{boundary}--\r\n".encode()
        result = self.call("upload/image", body, "multipart/form-data; boundary=" + boundary)
        if result["name"] != name or result.get("subfolder"):
            raise RuntimeError(f"原画在 ComfyUI 中发生命名冲突，请检查 {name}")


def wait(api, pid, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        job = api.call(f"history/{pid}").get(pid)
        if job:
            if not job["status"]["completed"]:
                raise RuntimeError(f"{pid} 未成功，请查 ComfyUI 历史。重拍时选择新 take 目录")
            return job["outputs"]["14"]["images"]
        time.sleep(3)
    raise TimeoutError(f"等待超时 {pid}。任务可能仍在运行，重跑相同命令可继续查询")


def run(shot, g, args, api):
    sid, dest = shot["id"], shot["take"]
    params = g["7"]["inputs"]
    key = g["14"]["inputs"]["filename_prefix"]
    receipt = dest.with_name("." + dest.name + ".song2mv.json")
    if receipt.exists():
        state = json.loads(receipt.read_bytes())
        if state["key"] != key or state["server"] != args.url:
            raise ValueError(f"{sid} 生成参数或服务已变化，请指定新的 take 目录")
        pid = str(uuid.UUID(state["pid"]))
    else:
        if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
            raise ValueError(f"{sid} 已有素材，拒绝覆盖 {dest}")
        api.upload(shot["image"], g["1"]["inputs"]["image"])
        if "15" in g and g["15"]["inputs"]["image"] != g["1"]["inputs"]["image"]:
            api.upload(shot["last_image"], g["15"]["inputs"]["image"])
        pid = str(uuid.uuid4())
        dest.parent.mkdir(parents=True, exist_ok=True)
        # 先记录本次唯一请求号。提交时若连接中断，下一次只查历史。
        state = dict(key=key, server=args.url, pid=pid)
        with receipt.open("x", encoding="utf8") as f:
            json.dump(state, f)
        result = api.call("prompt", json.dumps(dict(prompt=g, prompt_id=pid)).encode())
        pid = str(uuid.UUID(result["prompt_id"]))
        if pid != state["pid"]:  # 旧版 ComfyUI 自行分配任务号
            state["pid"] = pid
            receipt.write_text(json.dumps(state), encoding="utf8")
    print(f"{sid} 任务 {pid}", flush=True)
    frames = [dest / f"{i:06d}.png" for i in range(params["length"])]
    dest.mkdir(exist_ok=True)
    if set(dest.glob("*.png")) - set(frames):
        raise ValueError(f"{sid} 存在额外 PNG，请检查 {dest}")
    images = None
    for i, path in enumerate(frames):
        if not path.exists():
            if images is None:
                images = wait(api, pid, args.timeout)
                if len(images) != len(frames):
                    raise RuntimeError(f"{sid} 预计 {len(frames)} 帧，实际 {len(images)} 帧")
            item = images[i]
            query = urlencode(dict(filename=item["filename"], subfolder=item["subfolder"], type="output"))
            data = api.call("view?" + query, binary=True)
        else:
            data = path.read_bytes()
        with Image.open(io.BytesIO(data)) as img:
            if img.format != "PNG" or img.mode != "RGB" or img.size != (params["width"], params["height"]):
                raise ValueError(f"{sid} 第 {i} 帧格式或画幅不符")
            img.verify()
        if not path.exists():
            with path.open("xb") as f:
                f.write(data)
    print(f"{sid} 完成 {len(frames)} 帧 → {dest}", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="只在项目内记录 API 工作流")
    mode.add_argument("--check", action="store_true", help="只检查本机节点、尾图支持和权重名称")
    mode.add_argument("--run", action="store_true", help="逐镜提交并接收帧序列")
    p.add_argument("--shot", action="append", help="镜号，可重复，省略则处理全部")
    p.add_argument("--url", default="http://127.0.0.1:8188")
    p.add_argument("--timeout", type=int, default=3600, help="每镜最长等待秒数")
    p.add_argument("--handles", type=int, default=4, help="出点后预留帧数")
    p.add_argument("--spark", type=float, default=0, help="可选 Spark-Attn 保留百分比")
    p.add_argument("--unet", default="minimax_h3_fl2va_pruned_int8_convrot.safetensors")
    p.add_argument("--lora", default="minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors")
    p.add_argument("--clip", default="qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors")
    p.add_argument("--vae", default="minimax_h3_video_vae_int8_convrot.safetensors")
    args = p.parse_args()
    if args.handles < 0 or args.timeout < 1 or (args.spark and not .5 <= args.spark <= 95):
        p.error("检查 --handles（非负）、--timeout（正数）、--spark（0 关闭，启用为 0.5–95）")
    api = LocalAPI(args.url)
    plan = load_plan(args.plan)
    selected = set(args.shot or ())
    shots = [s for s in plan["shots"] if not selected or s["id"] in selected]
    if selected - {s["id"] for s in shots}:
        p.error("清单内找不到指定镜号")
    if len({s["take"] for s in shots}) != len(shots):
        p.error("每镜应有独立的 take 目录")
    jobs = [(s, graph(plan, s, args)) for s in shots]
    if not args.dry_run:
        info = api.call("object_info")
        for _, g in jobs:
            api.check(g, info)
        print("本机节点及模型名称检查通过")
    if args.check:
        return
    for shot, g in jobs:
        key = g["14"]["inputs"]["filename_prefix"].split("/")[1]
        path = plan["root"] / ".song2mv" / (key + ".graph.json")
        data = json.dumps(g, indent=2, ensure_ascii=False).encode()
        path.parent.mkdir(exist_ok=True)
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f"已有其他工作流 {path}")
        if not path.exists():
            with path.open("xb") as f:
                f.write(data)
        print(shot["id"], g["7"]["inputs"]["length"], path, flush=True)
        if args.run:
            run(shot, g, args, api)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, http.client.HTTPException) as exc:
        raise SystemExit(f"comfy_i2v: {exc}") from exc
