import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import MusicPlayer
import yt_dlp
from pathlib import Path


class DummyCtx:
    def __init__(self):
        self.guild = SimpleNamespace(id=1234)
        self.channel = SimpleNamespace(id=5678)
        self.bot = SimpleNamespace(voice_clients=[])


async def run():
    mp = MusicPlayer(DummyCtx())

    # monkeypatch yt_dlp.YoutubeDL.extract_info to create a fake file
    tmpdir = Path(os.path.join(os.getenv('TMP', '/tmp'), 'bt_music_cache'))
    tmpdir.mkdir(parents=True, exist_ok=True)

    def fake_extract_info(url, download=True):
        # create a small dummy file for the method to return
        fid = 'testfile'
        filename = tmpdir / f'track-{fid}.mp3'
        with open(filename, 'wb') as f:
            f.write(b'ID3')
        # return dict mimicking yt-dlp download result
        return {'id': fid, 'ext': 'mp3'}

    real_YTDL = yt_dlp.YoutubeDL
    try:
        yt_dlp.YoutubeDL = lambda opts: SimpleNamespace(extract_info=fake_extract_info)

        info = {'url': 'https://example.com/test.mp3'}
        p = await mp._download_to_temp(info)
        print('downloaded temp path:', p)
        assert p is not None and p.exists()
        # cleanup
        try:
            p.unlink()
        except Exception:
            pass
    finally:
        yt_dlp.YoutubeDL = real_YTDL


if __name__ == '__main__':
    asyncio.run(run())
