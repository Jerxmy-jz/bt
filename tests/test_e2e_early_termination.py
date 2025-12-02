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
        async def send(*args, **kwargs):
            return None
        self.channel = SimpleNamespace(send=send)
        self.bot = SimpleNamespace(voice_clients=[])


class FailingProcess:
    def __init__(self):
        self.returncode = None
        self.stderr = b'error'


class DummySrc:
    def __init__(self, target, **kwargs):
        # create a process object that will die after a short time
        self.process = FailingProcess()

    def cleanup(self):
        pass


class DummyVoiceClient:
    def __init__(self):
        self._call_count = 0
        self._playing = False

    def is_connected(self):
        return True

    def is_playing(self):
        return self._playing

    def play(self, src, after=None):
        self._call_count += 1
        self._playing = True

        # after 1 second, simulate ffmpeg process crash by setting returncode
        async def crash_later():
            await asyncio.sleep(1.0)
            try:
                src.process.returncode = 1
            except Exception:
                pass
            # mark not playing and invoke after
            self._playing = False
            if after:
                try:
                    after(Exception('simulated ffmpeg crash'))
                except Exception:
                    pass

        asyncio.get_event_loop().create_task(crash_later())


async def run():
    # ensure streaming-first for this test
    import cogs.music as cm
    cm.PREBUFFER_ALWAYS = False

    mp = MusicPlayer(DummyCtx())
    mp.voice_client = DummyVoiceClient()

    import discord
    discord.FFmpegOpusAudio = DummySrc
    discord.FFmpegPCMAudio = DummySrc

    # monkeypatch _download_to_temp to return a valid file if used
    tmpdir = Path(os.path.join(os.getenv('TMP', '/tmp'), 'bt_music_cache'))
    tmpdir.mkdir(parents=True, exist_ok=True)
    tmpfile = tmpdir / 'track-early.mp3'
    with open(tmpfile, 'wb') as fh:
        fh.write(b'ID3' + b'x' * 2048)

    async def fake_download(info):
        # return file instantly
        return tmpfile

    mp._download_to_temp = fake_download

    info = {'url': 'https://example.invalid/early', 'webpage_url': 'https://example.invalid/early', 'title': 'test early'}

    # run play_url — streaming will start but crash after 1 second; prebuffer fallback should be used
    await mp.play_url(info)

    print('play calls:', mp.voice_client._call_count)
    assert mp.voice_client._call_count >= 2

    try:
        tmpfile.unlink()
    except Exception:
        pass


if __name__ == '__main__':
    asyncio.run(run())
