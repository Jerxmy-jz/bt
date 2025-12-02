import asyncio
import os
import sys
import time
from types import SimpleNamespace

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import MusicPlayer
from pathlib import Path


class DummyCtx:
    def __init__(self):
        self.guild = SimpleNamespace(id=1)
        self.channel = SimpleNamespace(id=1, async_send_called=False)
        async def send(*args, **kwargs):
            self.channel.async_send_called = True
        self.channel.send = send
        self.bot = SimpleNamespace(voice_clients=[])


async def run():
    mp = MusicPlayer(DummyCtx())

    # monkeypatch yt_dlp to simulate progressive file creation
    tmpdir = Path(os.path.join(os.getenv('TMP', '/tmp'), 'bt_music_cache'))
    tmpdir.mkdir(parents=True, exist_ok=True)
    fname = tmpdir / 'track-progressive.mp3'

    def fake_extract_info(url, download=True):
        # simulate creating file gradually
        with open(fname, 'wb') as fh:
            # write small chunks over time
            for i in range(6):
                fh.write(b'a' * 1024 * 64)  # 64 KB
                fh.flush()
                time.sleep(0.1)
        return {'id': 'progressive', 'ext': 'mp3'}

    import yt_dlp
    real_YTDL = yt_dlp.YoutubeDL
    try:
        yt_dlp.YoutubeDL = lambda opts: SimpleNamespace(extract_info=fake_extract_info)

        info = {'url': 'https://example/stream'}
        # threshold 100 KB should return quickly
        p = await mp._progressive_download_to_temp(info, threshold_kb=100, timeout=5)
        print('progressive path:', p)
        assert p is not None and p.exists()
    finally:
        yt_dlp.YoutubeDL = real_YTDL
        try:
            if fname.exists():
                fname.unlink()
        except Exception:
            pass


if __name__ == '__main__':
    asyncio.run(run())
