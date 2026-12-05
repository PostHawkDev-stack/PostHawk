"""Edge voice: Microsoft Edge's natural online voices (through edge-tts), with real lip sync for the avatar.

edge-tts is an outside package, so it runs in a separate helper program, edge_worker.py, inside the AI
Python (posthawk/helper.py explains why). That Python is kept off the internet by the outer wall and the
guard, so this plugin opens a door through the funnel for it (Plugin.internet_door, posthawk/door.py): the
helper's one connection, to Microsoft's speech service, goes through the funnel, only to the address in
plugin.json, only while you have approved it and the funnel is open, and is logged.

Playing the file, moving the avatar's mouth with the real voice, making the next sentence while this one
plays, falling silent at once on cancel() and saying why a sentence was skipped are the same for every voice:
posthawk/voice_base.py.

When the funnel is closed (or Microsoft's service is down) a sentence is skipped and the reason goes on
the Log page once, in plain words; nothing is retried behind your back.
"""
from posthawk.helper import HelperProcess, find_python
from posthawk.plugins import PluginError
from posthawk.screencap import find_ffmpeg
from posthawk.voice_base import SpokenVoice

SERVICE = ("speech.platform.bing.com", 443)


class Plugin(SpokenVoice):
    service = SERVICE

    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        self._begin()
        python = find_python(s.get("ai_python", "ai_python"), root)
        ffmpeg = find_ffmpeg(s.get("ffmpeg", "ffmpeg"), root)
        if not ffmpeg:
            raise PluginError("FFmpeg was not found. Set the FFmpeg setting to the same FFmpeg as the Studio's "
                              "(the ffmpeg folder inside PostHawk, or a full path).")
        door = self.internet_door()
        self._workroom()
        self.status("Loading the Edge voice...")
        self.helper = HelperProcess(python, self.folder / "edge_worker.py", name="edge_voice",
                                    log_path=self.log_file("edge_voice_helper.log"))
        ready = self.helper.start({"door": door, "ffmpeg": ffmpeg, "voice": s.get("voice", ""),
                                   "out_dir": str(self.tmp)},
                                  timeout=120, should_stop=lambda: self.stopping, on_note=self.status)
        self.status(f"ready: {ready.get('voice', '')}")
        self.log(f"The Edge voice is ready ({ready.get('voice', '')}, edge-tts {ready.get('version', '?')}). "
                 "It speaks only while the funnel is open and Microsoft's speech service is approved on the "
                 "Internet page.", "good")
        why = self._unreachable()
        if why:
            self._tell(f"For now it cannot speak: {why}.")

    def _make(self, text, before=""):
        s = self.settings
        return self.helper.ask("say", text=text, speed=float(s.get("speed", 1.0)), pitch=float(s.get("pitch", 0)),
                               volume=float(s.get("volume", 100)) / 100.0)

    def _on_spoken(self, text):
        self.status(f"ready: {self.settings.get('voice', '')}")

    def _close(self):
        self.close_internet_door()
        super()._close()
