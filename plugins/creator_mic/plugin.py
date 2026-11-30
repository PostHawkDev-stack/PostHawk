"""Hearing you (local): the AI hears what you say on your microphone, and answers you.

The helper program (hearing_worker.py, in the AI Python) listens, finds where you start and stop talking (or
listens while a push-to-talk key is held), and turns each piece into words with a speech model on this
computer. This plugin decides whether those words were meant for the AI (listening.Gate: its name said,
everything, or push-to-talk; never its own voice coming back through the speakers) and hands them to the
show with self.heard(). The show answers you after donations, subs, gifted subs and raids, and before regular
chat. Nothing leaves this computer.
"""
import time
from pathlib import Path

from posthawk import character, gpu
from posthawk.helper import HelperError, HelperProcess, find_python
from posthawk.plugins import Hearing, PluginError

import listening

MODES = {"When you say its name": listening.NAME, "Everything you say": listening.EVERYTHING,
         "While you hold a key": listening.KEY}
GUIDE = "docs/ASSEMBLY_GUIDE.md, \"Hearing you\", says which model to get and where to put it."


def find_model(where, root):
    """The speech model's folder (the one holding model.bin): the folder named in the settings, or the one
    folder inside it that holds a model. Raises PluginError in plain words."""
    root = Path(root)
    path = Path(str(where or "").strip().strip('"') or "models/whisper")
    path = path if path.is_absolute() else root / path
    if (path / "model.bin").is_file():
        return path
    if not path.is_dir():
        raise PluginError(f"The speech model's folder was not found: {path}. {GUIDE}")
    found = sorted(p.parent for p in path.glob("*/model.bin"))
    if not found:
        raise PluginError(f"No speech model was found in {path} (a folder holding model.bin). {GUIDE}")
    if len(found) > 1:
        names = ", ".join(p.name for p in found)
        raise PluginError(f"There are {len(found)} speech models in {path} ({names}): put the one to use in "
                          "this plugin's Settings (Speech model), for example models/whisper/small.en.")
    return found[0]


def names_for(settings, data_folder):
    """The names the AI answers to: its name on the Character page, and any others in the settings."""
    names = []
    if data_folder is not None:
        try:
            names.append(str(character.load(data_folder).get("name") or "").strip())
        except Exception:
            pass
    names += [n.strip() for n in str(settings.get("names") or "").split(",")]
    seen, out = set(), []
    for n in names:
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out


class Plugin(Hearing):
    tick_seconds = 0.3
    helper = None
    gate = None

    def start(self):
        s = self.settings
        root = self.folder.parent.parent
        python = find_python(s.get("ai_python", "ai_python"), root)
        model = find_model(s.get("model"), root)
        self.mode = MODES.get(s.get("answer"), listening.NAME)
        if self.mode == listening.KEY and listening.key_code(s.get("key")) is None:
            raise PluginError(f"The push-to-talk key \"{s.get('key')}\" was not understood. These work: "
                              f"{listening.KEY_NAMES}.")
        data = getattr(getattr(self._host.manager, "paths", None), "data", None) if self._host else None
        self.names = names_for(s, data)
        if self.mode == listening.NAME and not self.names:
            raise PluginError("The AI has no name to listen for: give it one on the Character page, or write "
                              "the names it answers to in this plugin's Settings.")
        on_card = s.get("device") == "Graphics card"
        card = int(s.get("gpu", 1))
        env = {"HF_HUB_OFFLINE": "1"}                               # never look for the model online
        if on_card:
            env.update(CUDA_DEVICE_ORDER="PCI_BUS_ID", CUDA_VISIBLE_DEVICES=str(card))
            if gpu.gpu_info() and gpu.free_mb(card) is None:
                raise PluginError(f"There is no graphics card number {card}. The cards are numbered from 0, like "
                                  "nvidia-smi numbers them: choose another in this plugin's Settings.")
        self.status("Starting the hearing helper program...")
        self.helper = HelperProcess(python, self.folder / "hearing_worker.py", name="hearing",
                                    log_path=self.log_file("creator_mic_helper.log"), env=env)
        ready = self.helper.start({"model": str(model), "device": "cuda" if on_card else "cpu",
                                   "threads": int(s.get("threads", 4)), "beam": int(s.get("beam", 1)),
                                   "language": str(s.get("language") or ""), "mic": str(s.get("mic_name") or ""),
                                   "mode": self.mode, "key": str(s.get("key") or ""),
                                   "pause": float(s.get("pause_seconds", 0.8)), "names": self.names},
                                  timeout=float(s.get("load_seconds", 300)), should_stop=lambda: self.stopping,
                                  on_note=self.status)
        self.gate = listening.Gate(self.mode, self.names, float(s.get("follow_seconds", 20)),
                                   bool(s.get("ignore_while_talking", True)))
        self.who = str(s.get("your_name") or "").strip()
        self.last = ""
        self.said = ""
        how = {listening.NAME: "when you say " + " or ".join(f'"{n}"' for n in self.names[:3]),
               listening.EVERYTHING: "to everything you say",
               listening.KEY: f"while you hold {s.get('key')}"}[self.mode]
        where = f"graphics card {card}" if on_card else "the processor"
        self.log(f"Hearing is on: {model.name} on {where}, microphone \"{ready.get('mic', '?')}\". "
                 f"It answers {how}.", "good")

    def stop(self):
        helper, self.helper = self.helper, None
        if helper is not None:
            helper.close()

    def cancel(self):
        if self.stopping and self.helper is not None:
            self.helper.close(wait=0)

    def on_event(self, topic, data):
        gate = self.gate
        if gate is None or not isinstance(data, dict):
            return
        now = time.monotonic()
        if topic == "say":
            gate.ai_said(data.get("text", ""), now)
        elif topic == "turn.end":
            gate.ai_done(now, answered_you=(data.get("event") or {}).get("kind") == "creator")
        elif topic == "show" and data.get("state") in ("off", "paused"):
            gate.ai_done(now)

    def tick(self):
        helper = self.helper
        if helper is None:
            return
        if not helper.alive and not self.stopping:
            raise PluginError(f"The hearing helper program stopped: {helper.reason or 'no reason given'}")
        try:
            got = helper.result(helper.ask("heard"), timeout=10, should_stop=lambda: self.stopping)
        except HelperError as e:
            if not self.stopping:
                self._say(f"Listening failed: {e}", "warn")
            return
        if not got or got.get("error"):
            if got and not self.stopping:
                self._say(f"Listening failed: {got['error']}", "warn")
            return
        now = time.monotonic()
        for item in got.get("heard") or []:
            text = str(item.get("text") or "").strip()
            end = now - float(item.get("ago", 0))
            start = end - float(item.get("length", 0))
            ok, why = self.gate.decide(text, start, end, now)
            if ok:
                self.heard(text, user=self.who)
                self.last = f"Heard \"{text}\" ({item.get('seconds', '?')} s): answering you."
            else:
                self.last = f"Heard \"{text}\": not answered ({why})."
        words = str(got.get("words") or "")
        self.status(f"{words} {self.last}".strip())
        if not words.startswith(("The microphone stopped", "The speech model had a problem")):
            self.said = ""
        elif words != self.said:
            self.said = words
            self.log(words, "warn")

    def _say(self, words, level):
        self.status(words)
        if words != self.said:
            self.said = words
            self.log(words, level)
