import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from cogs.music import MusicPlayer
from pathlib import Path


class DummyCtx:
    def __init__(self):
        self.guild = SimpleNamespace(id=1)
        async def send(*args, **kwargs):
            return None
        self.channel = SimpleNamespace(send=send)
        self.bot = SimpleNamespace(voice_clients=[])


class DummyVoiceClient:
    def __init__(self):
        self._calls = []
        self._call_count = 0

    def is_connected(self):
        return True

    def is_playing(self):
        return False

    def play(self, src, after=None):
        self._call_count += 1
        # simulate first playback attempt failing
        if self._call_count == 1:
            raise Exception('simulated play failure')
        # on subsequent calls, succeed and call after callback
        self._calls.append(src)
        if after:
            try:
                after(None)
            except Exception:
                pass


async def run():
    # ensure streaming-first (no PREBUFFER_ALWAYS) so we exercise stream failure -> prebuffer fallback
    import importlib
    import cogs.music as cm
    cm.PREBUFFER_ALWAYS = False
    mp = MusicPlayer(DummyCtx())
    mp.voice_client = DummyVoiceClient()

    # ensure FFmpeg source classes are stubs so no real ffmpeg runs
    import discord
    class StubSrc:
        def __init__(self, target, **kwargs):
            self.target = target
            self.process = SimpleNamespace(returncode=None, stderr=None)
        def cleanup(self):
            pass

    discord.FFmpegOpusAudio = StubSrc
    discord.FFmpegPCMAudio = StubSrc

    # monkeypatch _download_to_temp to return a real temporary file
    tmpdir = Path(os.path.join(os.getenv('TMP', '/tmp'), 'bt_music_cache'))
    tmpdir.mkdir(parents=True, exist_ok=True)
    tmpfile = tmpdir / 'track-e2e.mp3'
    with open(tmpfile, 'wb') as fh:
        fh.write(b'ID3' + b'x' * 1024)

    async def fake_download(info):
        return tmpfile

    mp._download_to_temp = fake_download

    info = {'url': 'https://example.invalid/stream', 'webpage_url': 'https://example.invalid', 'title': 'test'}

    # run play_url — first streaming will fail (play raises), then prebuffer fallback should be used
    await mp.play_url(info)

    # verify that voice_client recorded a second successful play call (local file)
    assert mp.voice_client._call_count >= 2
    print('e2e stream failure fallback exercised; play calls:', mp.voice_client._call_count)

    try:
        tmpfile.unlink()
    except Exception:
        pass


if __name__ == '__main__':
    asyncio.run(run())
