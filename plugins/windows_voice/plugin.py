"""Windows built-in voice: an example of a "voice" plugin.

A voice plugin has one job: speak(text) says one sentence and returns when the
sound has finished. cancel() must silence it at once (used by Skip and STOP).

How this one works: Windows ships with a speech engine. This plugin starts one
hidden Windows PowerShell helper that owns the engine, sends it each sentence,
and waits for it to answer "done". The sentence is sent in base64 (plain
letters and digits), so nothing a viewer typed can ever be run as a command.
No internet is used.
"""
import base64
import os
import subprocess
import threading

from posthawk.plugins import PluginError, Voice
from posthawk.textutil import for_speech

HELPER = (
    "Add-Type -AssemblyName System.Speech; "
    "$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
    "$voice.Rate = {speed}; $voice.Volume = {volume}; "
    "[Console]::Out.WriteLine('ready'); [Console]::Out.Flush(); "
    "while (($line = [Console]::In.ReadLine()) -ne $null) {{ "
    "if ($line.Length -gt 0) {{ "
    "$voice.Speak([System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String($line))) }}; "
    "[Console]::Out.WriteLine('done'); [Console]::Out.Flush() }}"
)


class Plugin(Voice):
    proc = None                                 # the hidden helper, once it is running

    def start(self):
        if os.name != "nt":
            raise PluginError("This voice only works on Windows.")
        self.lock = threading.Lock()
        self._helper()                          # start it now, so the first sentence is not delayed
        self.status("ready")

    def _helper(self):
        """Start the hidden helper if it is not running. Returns it, or raises PluginError."""
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                return self.proc
            script = HELPER.format(speed=int(self.settings.get("speed", 0)),
                                   volume=int(self.settings.get("volume", 100)))
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=0x08000000)       # no console window
            self.proc = proc
        watchdog = threading.Timer(20, proc.kill)       # never wait forever for the helper to wake up
        watchdog.start()
        try:
            first = proc.stdout.readline().decode("ascii", "ignore").strip()
        finally:
            watchdog.cancel()
        if first != "ready":
            proc.kill()
            raise PluginError("The Windows speech helper did not start.")
        return proc

    def speak(self, text):
        text = for_speech(text)                 # no links, emoji or markdown read aloud
        if not text or self.stopping:
            return
        proc = self._helper()
        try:
            proc.stdin.write(base64.b64encode(text.encode("utf-8")) + b"\n")
            proc.stdin.flush()
            proc.stdout.readline()              # waits here until the helper says "done" (or was stopped)
        except OSError:
            pass                                # the helper was stopped mid-sentence: that is what cancel() does

    def cancel(self):
        proc = self.proc
        if proc is not None and proc.poll() is None:
            proc.kill()                         # silence at once; the helper restarts for the next sentence

    def stop(self):
        self.cancel()
