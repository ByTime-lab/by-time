"""Windows only. Local, bounded phone-video compatibility for a selected clip.

The webview can submit bytes, never a path or URL. There is no HTTP endpoint
and no connection between this converter and the image inference process.
"""
import base64
import binascii
import hashlib
from importlib.util import find_spec
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Event, Lock
from time import monotonic

BINARY = 'ffmpeg-win-x86_64-v9.0.2.exe'
DIGEST = '3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec'
CHUNK = 512 * 1024
LIMIT = 200 * 1024**2
OUTPUT = 64 * 1024**2
KEY = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
ERROR = '无法在本机解码。请改选不超过一分钟的常规视频，或先转为常用编码。'


def executable():
    if getattr(sys, 'frozen', False):
        directory = Path(sys._MEIPASS) / 'transcoder'
    else:
        directory = Path(__file__).resolve().parent.parent/'.cache/desktop-build/media/imageio_ffmpeg/binaries'
        if not (directory / BINARY).is_file():
            package = find_spec('imageio_ffmpeg')
            if not package or not package.origin:
                raise ValueError(ERROR)
            directory = Path(package.origin).parent / 'binaries'
    path = directory / BINARY
    with path.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != DIGEST:
            raise ValueError(ERROR)
    return path.resolve()


def arguments():
    # Short GOPs keep frame stepping in WebView2 fast. Reject (rather than
    # silently trim) oversized outputs and let the UI reject lengths over 60s.
    return ['-nostdin', '-hide_banner', '-loglevel', 'error', '-xerror',
            '-max_alloc', '134217728', '-threads', '2', '-max_pixels', '16777216',
            '-protocol_whitelist', 'file', '-f', 'mov', '-enable_drefs', '0',
            '-use_absolute_path', '0', '-i', 'source.mp4',
            '-map', '0:v:0', '-an', '-sn', '-dn', '-map_metadata', '-1', '-map_chapters', '-1',
            '-vf', "scale='min(960,iw)':'min(960,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,fps=30",
            '-threads', '3', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
            '-pix_fmt', 'yuv420p', '-g', '8', '-bf', '0', '-movflags', '+faststart',
            '-t', '61', '-fs', str(OUTPUT), '-n', 'preview.mp4']


def convert(content, active):
    if not (12 <= len(content) <= LIMIT and content[4:8] == b'ftyp' and active()):
        raise ValueError(ERROR)
    tool = executable()
    with tempfile.TemporaryDirectory(prefix='lift-', ignore_cleanup_errors=True) as folder:
        tmp = Path(folder)
        (tmp/'source.mp4').write_bytes(content)
        deadline = monotonic() + 120
        with subprocess.Popen([str(tool), *arguments()], cwd=tmp, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                              close_fds=True) as process:
            try:
                while process.poll() is None:
                    if not active() or monotonic() > deadline:
                        raise ValueError(ERROR)
                    try:
                        process.wait(timeout=.15)
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            output = tmp/'preview.mp4'
            if (process.returncode or not active() or not output.is_file()
                    or not 128 < output.stat().st_size < OUTPUT-1024*1024):
                raise ValueError(ERROR)
            return output.read_bytes()


class Clip:
    """One in-memory stream per desktop. Stop, owner change and expiry invalidate it."""
    def __init__(self):
        self.lock = Lock()
        self.running = False
        self._reset()

    def _reset(self):
        if getattr(self, 'stop', None):
            self.stop.set()
        self.key = None
        self.raw = self.view = None
        self.expires = self.limit = self.offset = 0

    def close(self):
        with self.lock:
            self._reset()

    def command(self, action, key, data, active):
        invalid = {'error': ERROR}
        if not isinstance(key, str) or not KEY.fullmatch(key):
            return invalid
        with self.lock:
            if not active() or monotonic() > self.expires:
                self._reset()
            if not active():
                return invalid
            if action == 'start':
                if self.running or self.key or type(data) is not int or not 12 <= data <= LIMIT:
                    return invalid
                self.key, self.limit, self.raw, self.stop = key, data, bytearray(), Event()
                self.expires = monotonic()+90
                return {'ok': True}
            if key != self.key:
                return invalid
            if action == 'cancel':
                self._reset()
                return {'ok': True}
            if self.running:
                return invalid
            if action == 'read' and self.view is not None:
                end = self.offset + CHUNK
                part = self.view[self.offset:end]
                self.offset = end
                if end >= len(self.view):
                    self._reset()
                return {'chunk': base64.b64encode(part).decode('ascii')}
            if self.raw is None:
                return invalid
            if action == 'push':
                try:
                    if not isinstance(data, str) or len(data) > (CHUNK+2)//3*4:
                        raise ValueError
                    part = base64.b64decode(data, validate=True)
                    if not part or len(part)>CHUNK or len(self.raw)+len(part)>self.limit:
                        raise ValueError
                except (binascii.Error, ValueError):
                    self._reset()
                    return invalid
                self.raw.extend(part)
                self.expires = monotonic()+90
                return {'ok': True}
            if action != 'encode' or len(self.raw) != self.limit:
                self._reset()
                return invalid
            self.running, stop, raw, self.raw = True, self.stop, self.raw, None
            self.expires = monotonic()+130
        try:
            view = convert(raw, lambda: not stop.is_set() and active())
        except (OSError, ValueError, subprocess.SubprocessError):
            view = None
        finally:
            with self.lock:
                self.running = False
        with self.lock:
            if stop.is_set() or self.key != key:
                return invalid
            if not view or not active():
                self._reset()
                return invalid
            self.view, self.expires = view, monotonic()+90
            return {'bytes': len(view)}
