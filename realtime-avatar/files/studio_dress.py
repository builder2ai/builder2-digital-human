"""AI 换装 for the 口播工作台: one photo in, the same person in other clothes and another background out, saved as a
work look. Qwen-Image-Edit-2511 (Apache-2.0, fp8mixed weights + the 4-step Lightning LoRA) runs in a ComfyUI that
lives in the install folder and is started in the background on first use.

The first 换装 sets everything up (like the first Pro video downloads Pro): ComfyUI code at a tested commit, its own
Python environment, and about 31 GB of models. Someone who already runs ComfyUI (e.g. from our earlier episode) sets
"comfyui_url" in settings.json instead: nothing is installed, the photo goes in and the result comes back over its HTTP
API, and the four model files are checked by name (any subfolder of the right models folder). Tested 11-30 / 12-05 on an RTX 4090 Laptop (16 GB): about 26 s per photo,
peak about 15 GB of GPU memory, so the avatar model is unloaded first.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

ROOT = os.path.dirname(os.path.abspath(__file__))
COMFY = os.path.join(ROOT, 'ComfyUI')
COMFY_URL = 'https://github.com/comfyanonymous/ComfyUI.git'
COMFY_COMMIT = 'a277b5bf213e8a44fa34817b7770b54f86ef4cea'     # tested 11-30 on the laptop
TORCH = ['torch==2.8.0', 'torchvision==0.23.0', 'torchaudio==2.8.0']
TORCH_INDEX = 'https://download.pytorch.org/whl/cu128'
# pins that pass Windows Smart App Control (newer builds of these were blocked on the test laptop;
# av 18.1.1 passed on 11-30 and was blocked on 12-05, 17.0.1 passes)
CONSTRAINTS = TORCH + ['regex==2025.11.3', 'numpy==1.26.4', 'av==17.0.1']
ENV_MARK = 'builder2_env.txt'     # the pins the environment was last installed with
MODELS = [   # (repo, file, models subfolder): the files ComfyUI's own 2511 template uses
    ('Comfy-Org/Qwen-Image_ComfyUI', 'split_files/vae/qwen_image_vae.safetensors', 'vae'),
    ('lightx2v/Qwen-Image-Edit-2511-Lightning', 'Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors', 'loras'),
    ('Comfy-Org/Qwen-Image_ComfyUI', 'split_files/text_encoders/qwen_2.5_vl_7b_fp8_scaled.safetensors', 'text_encoders'),
    ('Comfy-Org/Qwen-Image-Edit_ComfyUI', 'split_files/diffusion_models/qwen_image_edit_2511_fp8mixed.safetensors',
     'diffusion_models'),
]

KEEP = ('图1中这个人的脸、五官、肤色、发型、表情、头部角度都保持和图1完全一样，戴眼镜的话眼镜也不变；'
        '镜头位置、取景和构图不变，还是正面看着镜头，胸口以上。')
# 自定义 may change hair, makeup or glasses too (like HeyGen's 外观: 发型、妆容、眼镜): only the face itself is locked
KEEP_FACE = ('图1中这个人的脸型、五官、肤色和表情保持和图1完全一样，一看就是同一个人；'
             '镜头位置、取景和构图不变，还是正面看着镜头，胸口以上。要求里没提到的地方都不变。')
TAIL = '柔和均匀的正面光，脸上的光和图1一样。真实的人像照片，皮肤质感真实。画面里只有这一个人，没有任何文字和标志。'
PRESETS = {
    '产品展厅（深蓝西装）': '把身上的衣服换成一件合身的藏青色西装外套，里面是白色衬衫，领口整齐。'
                     '背景换成明亮干净的产品展厅，后面是虚化的白色展示台和几台小家电，浅景深。',
    '培训室（浅灰外套）': '把身上的衣服换成一件合身的浅灰色西装外套，里面是白色衬衫，领口整齐。'
                    '背景换成明亮的公司培训室，后面是虚化的白板和会议桌，浅景深。',
    '办公室（白衬衫）': '把身上的衣服换成一件干净合身的白色衬衫。背景换成明亮的现代办公室，后面是虚化的工位和绿植，浅景深。',
    '直播间（针织上衣）': '把身上的衣服换成一件浅米色的针织上衣。背景换成温暖的直播间，后面是虚化的灯串和绿植，浅景深。',
}
CUSTOM = '自定义'


def short_name(preset):
    return preset.split('（')[0]


def prompt_for(preset, custom=''):
    if preset == CUSTOM:
        text = (custom or '').strip()
        if not text:
            raise ValueError('选了“自定义”，请写清楚要换什么（衣服、背景、发型、妆容、眼镜都可以）')
        return KEEP_FACE + text + TAIL
    if preset not in PRESETS:
        raise ValueError('请选一个换装场景')
    return KEEP + PRESETS[preset] + TAIL


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', file=sys.__stdout__, flush=True)


def _settings():
    p = os.path.join(ROOT, 'settings.json')
    return json.load(open(p, encoding='utf-8-sig')) if os.path.exists(p) else {}


def port():
    return int(_settings().get('dress_port', 8195))


def external_url():
    """settings.json "comfyui_url": a ComfyUI the user already runs (e.g. http://127.0.0.1:8188 for the portable build,
    :8000 for the desktop app). Then nothing is installed or started here; only its models are checked."""
    u = str(_settings().get('comfyui_url') or '').strip().rstrip('/')
    if u and not u.startswith(('http://', 'https://')):
        u = 'http://' + u
    return u


def base_url():
    return external_url() or f'http://127.0.0.1:{port()}'


def _py():
    return os.path.join(COMFY, '.venv', 'Scripts', 'python.exe')


def _run(args, what):
    log(what)
    r = subprocess.run(args, cwd=ROOT)
    if r.returncode != 0:
        raise RuntimeError(f'{what}失败（退出码 {r.returncode}），看 studio.cmd 窗口里的信息；再点一次会接着装')


def _env_ok():
    p = os.path.join(COMFY, ENV_MARK)
    return os.path.exists(_py()) and os.path.exists(p) and open(p, encoding='ascii').read().split() == CONSTRAINTS


def installed():
    return _env_ok() and all(os.path.exists(os.path.join(COMFY, 'models', sub, os.path.basename(f)))
                             for _, f, sub in MODELS)


def setup(progress=None):
    """first use: ComfyUI code, its environment, the four model files. Done steps are skipped."""
    def step(f, desc):
        if progress is not None:
            progress(f, desc)
    git = shutil.which('git')
    uv = shutil.which('uv')
    if not git or not uv:
        raise RuntimeError('换装需要 git 和 uv（安装说明第 1 步的命令）')
    if not os.path.isdir(os.path.join(COMFY, '.git')):
        step(0.02, '第一次用换装：下载 ComfyUI')
        _run([git, '-c', 'core.autocrlf=false', 'clone', '--filter=blob:none', '--no-checkout', COMFY_URL, COMFY],
             '第一次用换装：下载 ComfyUI 代码')
    _run([git, '-C', COMFY, '-c', 'core.autocrlf=false', 'checkout', '-q', COMFY_COMMIT], '固定到测过的版本')
    if not os.path.exists(_py()):
        step(0.06, '第一次用换装：安装运行环境')
        # the same signed Python the workbench itself runs on (Smart App Control blocks unsigned ones)
        base = os.path.join(sys.base_prefix, 'python.exe')
        _run([uv, 'venv', os.path.join(COMFY, '.venv'), '--python', base], '建换装的运行环境')
    if not _env_ok():
        cons = os.path.join(COMFY, 'constraints_builder2.txt')
        with open(cons, 'w', encoding='ascii') as f:
            f.write('\n'.join(CONSTRAINTS) + '\n')
        _run([uv, 'pip', 'install', '--python', _py()] + TORCH + ['--index-url', TORCH_INDEX], '安装 PyTorch（和工作台同一版）')
        _run([uv, 'pip', 'install', '--python', _py(), '-r', os.path.join(COMFY, 'requirements.txt'), '-c', cons,
              '--index-strategy', 'unsafe-best-match', '--extra-index-url', TORCH_INDEX], '安装 ComfyUI 需要的包')
        # check that Windows lets every compiled part load before going on (Smart App Control)
        r = subprocess.run([_py(), '-c', 'import torch, av, PIL, numpy, safetensors, kornia, spandrel; print("ok")'],
                           cwd=COMFY, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError('换装的运行环境装好了但用不了（可能被 Windows 智能应用控制拦下）：' + r.stderr[-300:])
        with open(os.path.join(COMFY, ENV_MARK), 'w', encoding='ascii') as f:
            f.write('\n'.join(CONSTRAINTS) + '\n')
    from huggingface_hub import hf_hub_download
    for k, (repo, f, sub) in enumerate(MODELS):
        dst_dir = os.path.join(COMFY, 'models', sub)
        dst = os.path.join(dst_dir, os.path.basename(f))
        if os.path.exists(dst):
            continue
        step(0.1 + 0.15 * k, f'第一次用换装：下载模型 {os.path.basename(f)}')
        log(f'下载 {repo}/{f}')
        t0 = time.time()
        tmp = os.path.join(COMFY, 'models', '_download')
        p = hf_hub_download(repo, f, local_dir=tmp)
        os.makedirs(dst_dir, exist_ok=True)
        shutil.move(p, dst)
        log(f'  {dst}  {os.path.getsize(dst) / 1e9:.2f} GB  {time.time() - t0:.0f} 秒')
    shutil.rmtree(os.path.join(COMFY, 'models', '_download'), ignore_errors=True)


def _api(path, data=None, timeout=60):
    req = urllib.request.Request(base_url() + path,
                                 data=json.dumps(data).encode('utf-8') if data is not None else None,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        return json.loads(body) if body else {}


def _up():
    try:
        socket.create_connection(('127.0.0.1', port()), 1).close()
        return True
    except OSError:
        return False


def start():
    """ComfyUI in the background, only on this computer (127.0.0.1); its log is ComfyUI\\builder2.log"""
    if _up():
        return
    log(f'打开换装后台（ComfyUI，端口 {port()}）')
    logp = os.path.join(COMFY, 'builder2.log')
    logf = open(logp, 'a', encoding='utf-8')
    proc = subprocess.Popen([_py(), 'main.py', '--listen', '127.0.0.1', '--port', str(port()), '--disable-auto-launch'],
                            cwd=COMFY, stdout=logf, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    for _ in range(180):
        if proc.poll() is not None:
            logf.close()
            last = open(logp, encoding='utf-8', errors='replace').read().strip().splitlines()[-1:]
            raise RuntimeError('换装后台启动失败：' + (last[0][-300:] if last else '') + '（详细见 ComfyUI\\builder2.log）')
        if _up():
            try:
                _api('/system_stats', timeout=5)
                return
            except OSError:
                pass
        time.sleep(1)
    raise RuntimeError('换装后台 3 分钟没起来，看 ComfyUI\\builder2.log')


def external_models():
    """the four files in the user's own ComfyUI: {file name: name as that ComfyUI lists it (may sit in a subfolder)}"""
    names, missing = {}, []
    for repo, f, sub in MODELS:
        want = os.path.basename(f)
        try:
            have = _api(f'/models/{sub}', timeout=15)
        except (OSError, ValueError):
            have = []
        hit = next((h for h in have if str(h).replace('\\', '/').split('/')[-1] == want), None)
        if hit:
            names[want] = hit
        else:
            missing.append(f'models\\{sub}\\{want}（Hugging Face：{repo}）')
    if missing:
        raise RuntimeError('你的 ComfyUI 里还缺换装要用的模型，放进去、重启 ComfyUI 以后再点：' + '；'.join(missing)
                           + '。也可以删掉 settings.json 里的 comfyui_url，让工作台自己装一套。')
    return names


def _upload(photo, name):
    """the photo into the user's ComfyUI input\\builder2_dress, over HTTP (its folder may be anywhere)"""
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.open(photo).convert('RGB').save(buf, 'PNG')
    b = uuid.uuid4().hex
    body = b''.join([
        f'--{b}\r\nContent-Disposition: form-data; name="subfolder"\r\n\r\nbuilder2_dress\r\n'.encode(),
        f'--{b}\r\nContent-Disposition: form-data; name="type"\r\n\r\ninput\r\n'.encode(),
        f'--{b}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n'.encode()
        + buf.getvalue() + b'\r\n',
        f'--{b}--\r\n'.encode()])
    req = urllib.request.Request(base_url() + '/upload/image', data=body,
                                 headers={'Content-Type': f'multipart/form-data; boundary={b}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        j = json.loads(r.read())
    return (j['subfolder'] + '/' if j.get('subfolder') else '') + j['name']


def _download(im):
    """the result from the user's ComfyUI into the install folder (dress_out)"""
    import urllib.parse
    q = urllib.parse.urlencode({'filename': im['filename'], 'subfolder': im.get('subfolder', ''),
                                'type': im.get('type', 'output')})
    d = os.path.join(ROOT, 'dress_out')
    os.makedirs(d, exist_ok=True)
    dst = os.path.join(d, im['filename'])
    with urllib.request.urlopen(base_url() + '/view?' + q, timeout=120) as r, open(dst, 'wb') as f:
        shutil.copyfileobj(r, f)
    return dst


def graph(image_name, prompt, seed, prefix, names=None):
    names = names or {}
    n = lambda f: names.get(f, f)  # noqa: E731
    enc = lambda p: {'class_type': 'TextEncodeQwenImageEditPlus', 'inputs': {  # noqa: E731
        'clip': ['162', 0], 'vae': ['146', 0], 'image1': ['160', 0], 'prompt': p}}
    ref = lambda n: {'class_type': 'FluxKontextMultiReferenceLatentMethod', 'inputs': {  # noqa: E731
        'conditioning': [n, 0], 'reference_latents_method': 'index_timestep_zero'}}
    return {
        '41': {'class_type': 'LoadImage', 'inputs': {'image': image_name}},
        '160': {'class_type': 'FluxKontextImageScale', 'inputs': {'image': ['41', 0]}},
        '161': {'class_type': 'UNETLoader', 'inputs': {'unet_name': n('qwen_image_edit_2511_fp8mixed.safetensors'),
                                                       'weight_dtype': 'default'}},
        '162': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': n('qwen_2.5_vl_7b_fp8_scaled.safetensors'),
                                                       'type': 'qwen_image', 'device': 'default'}},
        '146': {'class_type': 'VAELoader', 'inputs': {'vae_name': n('qwen_image_vae.safetensors')}},
        '151': enc(prompt), '149': enc(''), '148': ref('151'), '147': ref('149'),
        '145': {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['161', 0], 'shift': 3.1}},
        '152': {'class_type': 'CFGNorm', 'inputs': {'model': ['145', 0], 'strength': 1.0}},
        '153': {'class_type': 'LoraLoaderModelOnly', 'inputs': {
            'model': ['152', 0], 'lora_name': n('Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors'),
            'strength_model': 1.0}},
        '156': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['160', 0], 'vae': ['146', 0]}},
        '169': {'class_type': 'KSampler', 'inputs': {
            'model': ['153', 0], 'positive': ['148', 0], 'negative': ['147', 0], 'latent_image': ['156', 0],
            'seed': seed, 'steps': 4, 'cfg': 1.0, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0}},
        '158': {'class_type': 'VAEDecode', 'inputs': {'samples': ['169', 0], 'vae': ['146', 0]}},
        'save': {'class_type': 'SaveImage', 'inputs': {'images': ['158', 0], 'filename_prefix': prefix}},
    }


def dress(photo, prompt, seed=1, progress=None):
    """returns the path of the new photo (own ComfyUI: ComfyUI\\output\\builder2_dress; the user's: dress_out)"""
    ext = external_url()
    name = f'{uuid.uuid4().hex}.png'
    names = None
    if ext:
        if progress is not None:
            progress(0.7, '连接你的 ComfyUI')
        try:
            _api('/system_stats', timeout=5)
        except (OSError, ValueError):
            raise RuntimeError(f'连不上你的 ComfyUI（{ext}）。先把它打开，或者改一下 settings.json 里的 comfyui_url')
        names = external_models()
        image = _upload(photo, name)
    else:
        if not installed():
            setup(progress)
        if progress is not None:
            progress(0.75, '打开换装后台')
        start()
        os.makedirs(os.path.join(COMFY, 'input', 'builder2_dress'), exist_ok=True)
        from PIL import Image
        Image.open(photo).convert('RGB').save(os.path.join(COMFY, 'input', 'builder2_dress', name))
        image = f'builder2_dress/{name}'
    if progress is not None:
        progress(0.8, '换装中（半分钟左右，第一次要先把模型读进来）')
    pid = _api('/prompt', {'prompt': graph(image, prompt, seed, 'builder2_dress/look', names)})['prompt_id']
    t0 = time.time()
    while True:
        time.sleep(1)
        try:
            h = _api(f'/history/{pid}', timeout=10).get(pid)
        except OSError:
            h = None
        if h:
            break
        if time.time() - t0 > 900:
            raise RuntimeError('换装 15 分钟还没完成，' + ('看你的 ComfyUI 窗口' if ext else '看 ComfyUI\\builder2.log'))
    status = h.get('status', {})
    imgs = h.get('outputs', {}).get('save', {}).get('images', [])
    if status.get('status_str') != 'success' or not imgs:
        raise RuntimeError('换装没成功：' + json.dumps(status.get('messages', ''), ensure_ascii=False)[:300])
    im = imgs[0]
    out = _download(im) if ext else os.path.join(COMFY, 'output', im.get('subfolder', ''), im['filename'])
    try:   # give the GPU back to the avatar model
        _api('/free', {'unload_models': True, 'free_memory': True}, timeout=30)
    except OSError:
        pass
    return out
