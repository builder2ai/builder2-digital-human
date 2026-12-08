"""Saved, complete avatar looks, independent of a role's script and materials.

Each look has its own UUID directory containing image.png and metadata.json.
Only metadata.json commits a look to the library; unfinished saves stay hidden.
This module uses the standard library and delegates face cropping to its caller.
"""

import json
from pathlib import Path
import re
import shutil
import threading
import unicodedata
import uuid


_LOOK_ID = re.compile(r'[0-9a-f]{32}')
_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
_MAX_NAME = 60


def _name(value):
    if not isinstance(value, str):
        raise ValueError('形象名称必须是文字')
    if any(unicodedata.category(c) in {'Cc', 'Cf', 'Cs'} for c in value):
        raise ValueError('形象名称不能包含控制字符')
    value = value.strip()
    if not value:
        raise ValueError('给这个形象起个名字')
    if len(value) > _MAX_NAME:
        raise ValueError(f'形象名称最多 {_MAX_NAME} 个字符')
    return value


class LookLibrary:
    def __init__(self, directory):
        self.directory = Path(directory).expanduser().resolve()
        self._save_lock = threading.Lock()

    def _folder(self, look_id):
        if not isinstance(look_id, str) or _LOOK_ID.fullmatch(look_id) is None:
            raise ValueError('形象 ID 无效，请重新选择')
        return self.directory / look_id

    @staticmethod
    def _image_path(folder):
        image = folder / 'image.png'
        # Do not follow a saved image or directory into another location.
        if folder.resolve(strict=True) != folder or image.resolve(strict=True) != image:
            raise ValueError('形象文件位置无效')
        if not image.is_file():
            raise ValueError('形象图片不存在')
        with image.open('rb') as stream:
            if stream.read(len(_PNG_SIGNATURE)) != _PNG_SIGNATURE:
                raise ValueError('形象图片不是有效的 PNG 文件')
        return image

    def _record(self, look_id):
        folder = self._folder(look_id)
        try:
            image = self._image_path(folder)
            metadata = folder / 'metadata.json'
            if metadata.resolve(strict=True) != metadata:
                raise ValueError('形象资料位置无效')
            with metadata.open(encoding='utf-8-sig') as stream:
                saved = json.load(stream)
            if not isinstance(saved, dict) or saved.get('id') != look_id:
                raise ValueError('形象资料中的 ID 不一致')
            name = _name(saved.get('name'))
        except (OSError, UnicodeError, ValueError) as exc:
            raise ValueError('这个形象已丢失或损坏，请重新保存') from exc
        # Image paths in metadata are deliberately ignored.
        return {'id': look_id, 'name': name, 'image': str(image)}

    def all(self):
        try:
            folders = list(self.directory.iterdir())
        except (FileNotFoundError, NotADirectoryError):
            return []
        records = []
        for folder in folders:
            try:
                records.append(self._record(folder.name))
            except ValueError:
                continue
        return sorted(records, key=lambda item: (item['name'].casefold(), item['id']))

    def resolve(self, look_id):
        return self._record(look_id)['image']

    def _unused_name(self, name):
        used = {item['name'].casefold() for item in self.all()}
        candidate, number = name, 2
        while candidate.casefold() in used:
            suffix = f' ({number})'
            candidate = name[:_MAX_NAME - len(suffix)].rstrip() + suffix
            number += 1
        return candidate

    def _discard(self, folder):
        # Only remove the new UUID directory created by this save, and verify
        # its absolute target before doing any recursive cleanup on Windows.
        if folder.parent != self.directory or _LOOK_ID.fullmatch(folder.name) is None:
            return
        try:
            if folder.is_symlink():
                folder.unlink()
            elif folder.resolve(strict=True) == folder:
                shutil.rmtree(folder)
        except OSError:
            # A failed cleanup must not hide the original save error. Without
            # metadata.json, remaining partial files are not a visible look.
            pass

    def save(self, name, source, cropper):
        name = _name(name)
        with self._save_lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            while True:
                look_id = uuid.uuid4().hex
                folder = self._folder(look_id)
                try:
                    folder.mkdir()
                    break
                except FileExistsError:
                    continue
            try:
                image = folder / 'image.png'
                ok, message = cropper(source, str(image))
                if not ok:
                    raise ValueError(message or '照片没有保存成功')
                image = self._image_path(folder)
                record = {'id': look_id, 'name': self._unused_name(name), 'image': str(image)}
                pending = folder / '.metadata.json.tmp'
                with pending.open('x', encoding='utf-8') as stream:
                    json.dump({'id': look_id, 'name': record['name']}, stream,
                              ensure_ascii=False, indent=2)
                    stream.write('\n')
                pending.replace(folder / 'metadata.json')
            except Exception:
                self._discard(folder)
                raise
            return record, message
