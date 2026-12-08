"""Builder² 口播工作台（网页）：studio.cmd 打开，浏览器里点着用。
1 形象和声音：照片自动裁好；工作形象独立保存服装与背景；岗位保存要讲的资料；录音做成你的声音。
2 出片：竖屏口播 / 横屏课程 / 产品介绍 / 只出数字人，稿子自己写或按资料写，看一遍再生成。
只在本机打开（127.0.0.1），别人连不进来。
"""
import os
import shutil
import subprocess
import sys
import time

import gradio as gr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import studio  # noqa: E402
import studio_dress  # noqa: E402

ROOT = studio.ROOT
PORT = int(os.environ.get('STUDIO_PORT', '8290'))
TEMPLATES = {'竖屏口播': 'short', '横屏课程': 'lesson', '产品介绍': 'product', '只出数字人': 'avatar'}
NOTE = '大模型写的稿子可能会编细节或加资料里没有的评价，生成前请对照资料看一遍。'


def role_dir(role):
    try:
        return studio.scenario_dir(role)
    except ValueError as exc:
        raise gr.Error(str(exc)) from exc


# ---------------------------------------------------------------- step 1
def do_photo(role, photo):
    if not photo:
        raise gr.Error('先选一张照片')
    d = role_dir(role)
    ok, msg = studio.crop_face(photo, os.path.join(d, 'face.png'))
    if not ok:
        raise gr.Error(msg)
    for f, txt in (('role.txt', f'现在你是「{role}」。'), ('kb.md', f'# {role} 的资料\n\n（把这个岗位要讲的内容写在这里）\n')):
        if not os.path.exists(os.path.join(d, f)):
            open(os.path.join(d, f), 'w', encoding='utf-8').write(txt)
    return os.path.join(d, 'face.png'), msg, gr.update(choices=studio.roles(), value=role.strip())


def load_material(role):
    d = role_dir(role)
    read = lambda f: open(os.path.join(d, f), encoding='utf-8-sig').read() if os.path.exists(os.path.join(d, f)) else ''  # noqa: E731
    face = os.path.join(d, 'face.png')
    return read('role.txt'), read('kb.md'), face if os.path.exists(face) else None


def save_material(role, role_txt, kb):
    d = role_dir(role)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, 'role.txt'), 'w', encoding='utf-8').write(role_txt.strip() + '\n')
    open(os.path.join(d, 'kb.md'), 'w', encoding='utf-8').write(kb.strip() + '\n')
    return f'已保存（{len(kb.strip())} 字资料）', gr.update(choices=studio.roles(), value=role.strip())


def look_choices(records):
    return [('沿用岗位照片', '')] + [(r['name'], r['id']) for r in records]


def refresh_looks(selected=''):
    records = studio.LOOKS.all()
    ids = [r['id'] for r in records]
    selected = selected if selected in ids else ''
    update = gr.update(choices=look_choices(records), value=selected)
    return [(r['image'], r['name']) for r in records], ids, update, dict(update)


def save_look(name, photo):
    if not photo:
        raise gr.Error('先上传一张照片，再保存工作形象')
    try:
        record, message = studio.LOOKS.save(name, photo, studio.crop_face)
    except (ValueError, OSError) as exc:
        raise gr.Error(str(exc)) from exc
    return (*refresh_looks(record['id']), f'已保存「{record["name"]}」。{message}。出片时已选中这个形象。')


def do_dress(photo, preset, custom, name, progress=gr.Progress()):
    if not photo:
        raise gr.Error('先在上面上传一张照片（正脸、胸口以上），再换装')
    try:
        record, message = studio.dress_look(photo, preset, custom, name, progress)
    except (ValueError, RuntimeError, OSError) as exc:
        raise gr.Error(str(exc)) from exc
    return (*refresh_looks(record['id']), f'换好了，存成「{record["name"]}」。{message}。出片时已选中这个形象。')


def preview_look(role, look_id):
    if look_id:
        try:
            return studio.LOOKS.resolve(look_id)
        except ValueError as exc:
            raise gr.Error(str(exc)) from exc
    directory = role_dir(role) if role else None
    path = os.path.join(directory, 'face.png') if directory else None
    return path if path and os.path.isfile(path) else None


def select_look(ids, evt: gr.SelectData):
    if not evt.selected:
        return gr.skip(), gr.skip()
    index = evt.index
    if not isinstance(index, int) or not 0 <= index < len(ids):
        raise gr.Error('形象列表已变化，请刷新后重新选择')
    look_id = ids[index]
    try:
        studio.LOOKS.resolve(look_id)
    except ValueError as exc:
        raise gr.Error(str(exc)) from exc
    return gr.update(value=look_id), gr.update(value=look_id)


def restart_tts():
    port = int(studio.settings().get('tts_port', 8283))
    ps = (f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | "
          "ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }")
    subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True)
    env = dict(os.environ, TTS_PORT=str(port))
    subprocess.Popen([os.path.join(ROOT, 'tts', '.venv', 'Scripts', 'python.exe'), 'tts_server.py'],
                     cwd=os.path.join(ROOT, 'tts'), env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    for _ in range(200):
        try:
            import socket
            socket.create_connection(('127.0.0.1', port), 1).close()
            return True
        except OSError:
            time.sleep(3)
    return False


def do_voice(rec, text, progress=gr.Progress()):
    if not rec:
        raise gr.Error('先上传或录一段 10 到 20 秒的录音')
    progress(0.1, '做声音文件（一分钟左右）')
    args = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', os.path.join(ROOT, 'make_voice.ps1'), rec]
    if text and text.strip():
        args.append(text.strip())
    r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        raise gr.Error('没做成：' + (r.stdout + r.stderr)[-400:])
    heard = next((ln.split('：', 1)[1] for ln in r.stdout.splitlines() if ln.startswith('听写结果')), '')
    progress(0.7, '换上新声音，重启声音服务')
    ok = restart_tts()
    sample = os.path.join(ROOT, 'voice', 'voice_say_t1.wav')
    msg = '声音做好了，听一下试听像不像。' + (f'\n录音听写：{heard}（有错字就把正确的话填在上面再做一次）' if heard else '')
    if not ok:
        msg += '\n声音服务还没起来，稍等一下再出片。'
    return sample, msg


# ---------------------------------------------------------------- step 2
def do_write(role, topic, chars):
    if not topic.strip():
        raise gr.Error('写一个题目')
    try:
        return studio.script_from_material(role.strip(), topic.strip(), int(chars)), NOTE
    except Exception as e:  # noqa: BLE001
        raise gr.Error(f'大模型没连上或出错了：{e}')


def do_points(script, kind):
    if not script.strip():
        raise gr.Error('先有稿子')
    title, pts = studio.suggest_points(script, '卖点' if kind == '产品介绍' else '要点')
    return title, '\n'.join(pts)


def do_lesson(script, n):
    if not script.strip():
        raise gr.Error('先有稿子')
    return studio.script_to_lesson(script, int(n))


def do_make(role, kind, script, title, points, lesson, image, quality, look_id='', progress=gr.Progress()):
    try:
        mp4, rep = studio.make(TEMPLATES[kind], (role or '').strip(), script=script, lesson=lesson, title=title,
                               points=points.splitlines(), image=image,
                               quality='pro' if quality.startswith('清楚') else 'lite', progress=progress, look_id=look_id)
    except ValueError as e:
        raise gr.Error(str(e))
    return mp4, [mp4, mp4.replace('.mp4', '.srt')], rep


def refresh_roles(current):
    """roles made after the workbench started must show up when a page is opened or reloaded"""
    names = studio.roles()
    return gr.update(choices=names, value=current if current in names else (names[0] if names else None))


def refresh_batch(role, look):
    """the batch tab's 岗位 and 工作形象 lists: roles and looks made earlier in this session must be there too"""
    records = studio.LOOKS.all()
    ids = [r['id'] for r in records]
    return refresh_roles(role), gr.update(choices=look_choices(records), value=look if look in ids else '')


BATCH_HELP = ('横屏课程：每条贴一节课的讲稿，第一行可以写「# 课名」，分页、标题和要点会自动排好（要用大模型）\n'
              '# 第 1 课：上班和工服\n这一节课要说的话……\n===\n# 第 2 课……\n\n'
              '已经按课件格式（## 页标题 / - 要点 / > 这一页要说的话）写好的，照原样用，不再自动排。\n\n'
              '竖屏口播 / 产品介绍：每条这样写\n# 标题\n- 要点或卖点（最多三个）\n稿子写在这里\n===\n# 下一条……\n\n'
              '只出数字人：每条只要稿子，条与条之间一行 ===')


def do_batch(role, kind, text, image, quality, look_id='', progress=gr.Progress()):
    try:
        outs, rep = studio.batch(TEMPLATES[kind], (role or '').strip(), text, image=image,
                                 quality='pro' if quality.startswith('清楚') else 'lite', progress=progress, look_id=look_id)
    except ValueError as e:
        raise gr.Error(str(e))
    files = []
    for o in outs:
        files += [o, o.replace('.mp4', '.srt')]
    return files, rep


def show_fields(kind):
    """only the boxes the chosen template uses; 只出数字人 needs nothing but the script"""
    return (gr.update(visible=kind in ('竖屏口播', '产品介绍')), gr.update(visible=kind == '横屏课程'),
            gr.update(visible=kind == '产品介绍'), gr.update(visible=kind == '只出数字人'))


with gr.Blocks(title='Builder² 口播工作台', theme=gr.themes.Soft()) as app:
    gr.Markdown('## Builder² 口播工作台\n一张照片、一段录音、一段稿子，在自己电脑上出带字幕的讲解视频。')
    with gr.Tab('1 形象和声音'):
        gr.Markdown('**岗位**保存要讲的资料；**工作形象**保存不同服装和背景的照片。换形象时，岗位资料和声音继续使用。')
        with gr.Row():
            role1 = gr.Textbox(label='岗位名', value=(studio.roles() or ['讲师'])[0])
            load_btn = gr.Button('读取这个岗位')
        with gr.Row():
            with gr.Column():
                photo = gr.Image(label='照片：正脸、胸口以上、光线均匀', type='filepath')
            with gr.Column():
                face = gr.Image(label='自动裁好的照片（脸约占宽度一半）', interactive=False)
                crop_msg = gr.Markdown()
        with gr.Accordion('工作形象（服装和场景）', open=True):
            gr.Markdown('用上面那张照片换衣服和背景：选一个场景，点「AI 换装」，半分钟左右出一张新照片，脸不变，'
                        '自动存成工作形象。第一次用会先安装换装模型（约 31 GB）。'
                        '已经有换好装的照片，也可以上传后直接点「保存工作形象」。')
            with gr.Row():
                dress_preset = gr.Dropdown(label='换成什么场景', choices=list(studio_dress.PRESETS) + [studio_dress.CUSTOM],
                                           value=list(studio_dress.PRESETS)[0])
                dress_custom = gr.Textbox(label='自定义：换什么（衣服、背景、发型、妆容、眼镜都可以）', visible=False, max_lines=2,
                                          placeholder='例如：头发扎成低马尾，换成黑框眼镜，衣服换成白大褂，背景换成明亮的诊室。')
                dress_btn = gr.Button('AI 换装', variant='primary')
            with gr.Row():
                look_name = gr.Textbox(label='形象名称（不填就用场景名）', placeholder='例如：产品展厅、办公室、新人培训',
                                       max_lines=1)
                save_look_btn = gr.Button('保存工作形象')
                refresh_looks_btn = gr.Button('刷新形象库')
            look_msg = gr.Textbox(label='保存结果', interactive=False)
            gallery = gr.Gallery(label='已保存的工作形象（点击选择）', columns=3, height=280,
                                 object_fit='contain', interactive=False, allow_preview=False)
            look_ids = gr.State([])
            with gr.Row():
                look1 = gr.Dropdown(label='工作形象', choices=look_choices(studio.LOOKS.all()), value='')
                look_preview1 = gr.Image(label='选中的工作形象', interactive=False, height=240)
            gr.Markdown('此处选择用于网页出片。实时问答继续使用岗位的默认照片；如需更换，'
                        '填好对应岗位名后，在上方重新上传照片。')
        with gr.Accordion('这个岗位的资料（按资料写稿、实时答疑都用它）', open=False):
            role_txt = gr.Textbox(label='角色：她在这个岗位做什么，资料里没有的问题让人去问谁', lines=2)
            kb = gr.Textbox(label='资料（kb.md）：把观众真会问的问题直接写进去', lines=12)
            save_btn = gr.Button('保存资料')
            save_msg = gr.Markdown()
        gr.Markdown('**你的声音**：10 到 20 秒，一个人说话，没有背景音乐。所有岗位共用一个声音。')
        with gr.Row():
            rec = gr.Audio(label='录音', type='filepath', sources=['upload', 'microphone'])
            with gr.Column():
                rec_text = gr.Textbox(label='录音里说的话（可以不填，会自动听写）')
                voice_btn = gr.Button('做我的声音', variant='primary')
        with gr.Row():
            sample = gr.Audio(label='试听', interactive=False)
            voice_msg = gr.Markdown()
    with gr.Tab('2 出片'):
        with gr.Row():
            role2 = gr.Dropdown(label='岗位', choices=studio.roles(), value=(studio.roles() or [None])[0])
            kind = gr.Radio(list(TEMPLATES), value='竖屏口播', label='模板')
            quality = gr.Radio(['快（Lite）', '清楚（Pro，较慢）'], value='快（Lite）', label='画面')
        with gr.Row():
            look2 = gr.Dropdown(label='工作形象', choices=look_choices(studio.LOOKS.all()), value='')
            look_preview2 = gr.Image(label='本次出片使用的形象', interactive=False, height=220)
        with gr.Row():
            with gr.Column(scale=3):
                script = gr.Textbox(label='稿子（自己写，或者按资料写好后改一改）', lines=8)
                with gr.Row():
                    topic = gr.Textbox(label='题目', scale=3)
                    chars = gr.Slider(80, 400, value=200, step=20, label='大约多少字')
                    write_btn = gr.Button('按资料写稿', scale=1)
                note = gr.Markdown()
            with gr.Column(scale=2):
                with gr.Group() as g_points:
                    title = gr.Textbox(label='标题')
                    points = gr.Textbox(label='要点或卖点（一行一个，最多三个）', lines=3)
                    pts_btn = gr.Button('从稿子提标题和要点')
                with gr.Group(visible=False) as g_lesson:
                    n_slides = gr.Slider(2, 5, value=3, step=1, label='几页')
                    lesson_btn = gr.Button('把稿子排成课件')
                    lesson = gr.Textbox(label='课件：# 课名 / ## 页标题 / - 要点 / > 这一页要说的话', lines=14)
                with gr.Group(visible=False) as g_product:
                    image = gr.Image(label='产品图', type='filepath')
                g_avatar = gr.Markdown('**只出数字人**：只出说话的人（512×512，背景是工作形象原来的背景），'
                                       '不加标题、要点和字幕；字幕单独给一个 .srt 文件。下载后放进剪映、PPT 或自己的模板里排版。'
                                       '放在画面一角或一侧最清楚。', visible=False)
        make_btn = gr.Button('生成视频', variant='primary', size='lg')
        with gr.Row():
            video = gr.Video(label='成片')
            with gr.Column():
                files = gr.File(label='下载：视频和字幕', file_count='multiple')
                report = gr.Textbox(label='用时', lines=3)
    with gr.Tab('3 批量出片') as tab3:
        gr.Markdown('一次做很多条：每条视频之间用单独一行 `===` 隔开，点「批量生成」，一条接一条做完。'
                    '岗位、工作形象、模板和画面对所有条目都一样。')
        with gr.Row():
            role3 = gr.Dropdown(label='岗位', choices=studio.roles(), value=(studio.roles() or [None])[0])
            look3 = gr.Dropdown(label='工作形象', choices=look_choices(studio.LOOKS.all()), value='')
            kind3 = gr.Radio(list(TEMPLATES), value='横屏课程', label='模板')
            quality3 = gr.Radio(['快（Lite）', '清楚（Pro，较慢）'], value='快（Lite）', label='画面')
        with gr.Row():
            with gr.Column(scale=3):
                batch_text = gr.Textbox(label='内容（每条之间一行 ===）', lines=18, placeholder=BATCH_HELP)
            with gr.Column(scale=1):
                image3 = gr.Image(label='产品图（产品介绍模板用，所有条目共用）', type='filepath')
        batch_btn = gr.Button('批量生成', variant='primary', size='lg')
        with gr.Row():
            files3 = gr.File(label='下载：全部视频和字幕', file_count='multiple')
            report3 = gr.Textbox(label='每条用时', lines=8)

    load_btn.click(load_material, role1, [role_txt, kb, face])
    # the photo is cropped as soon as it is uploaded: FlashHead draws a 512 square and needs the face about half its
    # width; there is nothing for the user to decide, so no button (12-07, her review of the v12 draft)
    crop_event = photo.upload(do_photo, [role1, photo], [face, crop_msg, role2])
    save_btn.click(save_material, [role1, role_txt, kb], [save_msg, role2])
    look_outputs = [gallery, look_ids, look1, look2]
    batch_lists = [role3, look3]
    save_look_btn.click(save_look, [look_name, photo], look_outputs + [look_msg]).then(refresh_batch, batch_lists, batch_lists)
    dress_preset.change(lambda p: gr.update(visible=p == studio_dress.CUSTOM), dress_preset, dress_custom)
    dress_btn.click(do_dress, [photo, dress_preset, dress_custom, look_name], look_outputs + [look_msg]).then(
        refresh_batch, batch_lists, batch_lists)
    refresh_looks_btn.click(refresh_looks, look1, look_outputs).then(refresh_batch, batch_lists, batch_lists)
    crop_event.then(refresh_batch, batch_lists, batch_lists)
    tab3.select(refresh_batch, batch_lists, batch_lists)
    gallery.select(select_look, look_ids, [look1, look2])
    look1.input(lambda value: gr.update(value=value), look1, look2)
    look2.input(lambda value: gr.update(value=value), look2, look1)
    look1.change(preview_look, [role1, look1], look_preview1)
    look2.change(preview_look, [role2, look2], look_preview2)
    role1.change(preview_look, [role1, look1], look_preview1)
    role2.change(preview_look, [role2, look2], look_preview2)
    crop_event.then(preview_look, [role1, look1], look_preview1)
    crop_event.then(preview_look, [role2, look2], look_preview2)
    voice_btn.click(do_voice, [rec, rec_text], [sample, voice_msg])
    write_btn.click(do_write, [role2, topic, chars], [script, note])
    pts_btn.click(do_points, [script, kind], [title, points])
    lesson_btn.click(do_lesson, [script, n_slides], lesson)
    kind.change(show_fields, kind, [g_points, g_lesson, g_product, g_avatar])
    make_btn.click(do_make, [role2, kind, script, title, points, lesson, image, quality, look2], [video, files, report])
    app.load(refresh_roles, role2, role2)
    app.load(load_material, role1, [role_txt, kb, face])
    app.load(refresh_looks, look1, look_outputs)
    app.load(refresh_batch, batch_lists, batch_lists)
    batch_btn.click(do_batch, [role3, kind3, batch_text, image3, quality3, look3], [files3, report3])
    app.load(preview_look, [role1, look1], look_preview1)
    app.load(preview_look, [role2, look2], look_preview2)

if __name__ == '__main__':
    app.queue(default_concurrency_limit=1).launch(server_name='127.0.0.1', server_port=PORT, inbrowser='--no-browser' not in sys.argv,
                                                  allowed_paths=[ROOT], show_api=False)
