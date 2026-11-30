"""Load one plugin on its own, the way PostHawk does, with just enough of PostHawk around it."""
import importlib.util
import itertools
import sys
import threading
from pathlib import Path

from .helpers import ROOT
from posthawk.plugins import coerce, read_manifest

FAKE_AI = Path(__file__).resolve().parent / "fake_ai"     # stand-ins for llama-cpp-python and kokoro-onnx
_numbers = itertools.count(1)


class FakeHost:
    """What a plugin reaches through self._host: its stop switch, the log, status notes and messages."""

    def __init__(self, logs):
        self.stop_flag = threading.Event()
        self.lines = []                         # (level, text) written to the Log page
        self.notes = []                         # status notes
        self.sent = []                          # (topic, data) messages to other plugins
        self.posted = []                        # (kind, details) audience messages a chat plugin brought in
        self.kept = {}                          # what plugins remember(), as data/secrets.json would keep it
        host = self

        class Log:
            def write(self, text, level="info"):
                host.lines.append((level, text))

        class Bus:
            def publish(self, topic, data=None):
                host.sent.append((topic, data))

        class Secrets:
            def get(self, plugin_id):
                return dict(host.kept.get(plugin_id, {}))

            def set(self, plugin_id, key, value):
                box = host.kept.setdefault(plugin_id, {})
                if value:
                    box[key] = value
                else:
                    box.pop(key, None)

        class Paths:
            pass

        class Manager:
            funnel = None                       # a test that needs the internet funnel puts a real one here

            def submit(self, kind, **details):
                host.posted.append((kind, details))

        self.manager = Manager()
        self.manager.log, self.manager.bus, self.manager.paths = Log(), Bus(), Paths()
        self.manager.secrets = Secrets()
        self.manager.paths.logs = Path(logs)

    def set_message(self, text):
        self.notes.append(text)

    def logged(self, part):
        return any(part in text for _, text in self.lines)

    def of(self, topic):
        return [data for t, data in list(self.sent) if t == topic]


def load_plugin(plugin_id, logs, **settings):
    """(module, plugin) for plugins/<plugin_id>, with its default settings changed by `settings`."""
    folder = ROOT / "plugins" / plugin_id
    info = read_manifest(folder)
    assert not info.problem, info.problem
    spec = importlib.util.spec_from_file_location(f"bench_{plugin_id}_{next(_numbers)}", folder / "plugin.py")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(folder))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(folder))
    plugin = module.Plugin()
    plugin.id, plugin.name, plugin.folder = plugin_id, info.name, folder
    values = {f["key"]: coerce(f, f["default"]) for f in info.fields}
    values.update(settings)
    plugin.settings = values
    plugin._host = FakeHost(logs)
    return module, plugin
