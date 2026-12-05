# Making a plugin

A plugin is something you plug into PostHawk: an AI brain, a voice, a chat connection, a safety filter, an overlay. PostHawk itself stays the same; plugins do the heavy work.

You need to know a little Python to write one. Using one needs no programming at all: put its folder in `plugins`, press "Look for new plugins" on the Plugins page, and switch it ON.

## What a plugin is

A folder inside `plugins` with two files:

```
plugins/
  caption_file/        <- the folder name: lowercase letters, numbers and _ only
    plugin.json        <- the description card: name, slot, settings, internet needs
    plugin.py          <- the code: a class called Plugin
```

Folders whose names start with `_` or `.` are ignored, which is handy for switching off a half-finished plugin.

Every example below is checked automatically: a test copies each one out of this guide, loads it as a real plugin and runs it. If an example here stops working, the tests fail.

## The slots

| Slot | `"slot"` value | Base your class on | Your job |
|---|---|---|---|
| Brain | `brain` | `Brain` | Write a reply to one audience message. One brain at a time. |
| Voice | `voice` | `Voice` | Say one sentence out loud. One voice at a time. |
| Chat and events | `chat` | `ChatSource` | Bring messages in: chat, donations, subs, gifted subs, raids. |
| Hearing | `hearing` | `Hearing` | Hear the streamer: hand over what they said to the AI, as words. |
| Vision | `vision` | `Vision` | Describe what is on a screen, a window or a camera, in a short note. |
| Safety filters | `filter` | `Filter` | Check viewer text on the way in and replies on the way out. |
| Broadcast | `broadcast` | `Broadcast` | Send the stream out using a stream key. |
| Extras | `extra` | `Extra` | Anything else: an avatar, an overlay, sound effects, a caption file. |

## Your first plugin: a caption file

This plugin writes the sentence being spoken into a text file, which your streaming software can show as on-screen captions. It is a complete, working plugin.

### Example: `caption_file`

`plugin.json`:

```json
{
  "name": "Caption file",
  "slot": "extra",
  "version": "1.0",
  "author": "Your name",
  "license": "MIT",
  "about": "Writes the sentence being said into a text file, for a text box in your streaming software.",
  "needs": "Nothing.",
  "on_by_default": false,
  "settings": [
    {"key": "file_name", "label": "File name", "type": "text", "default": "captions.txt",
     "help": "The file is made inside this plugin's own folder."}
  ]
}
```

`plugin.py`:

```python
from pathlib import Path

from posthawk.plugins import Extra


class Plugin(Extra):
    def start(self):
        # Path(...).name keeps the file inside this plugin's folder, whatever is typed in the setting.
        self.path = self.folder / Path(self.settings["file_name"]).name
        self.path.write_text("", encoding="utf-8")
        self.status("writing to " + self.path.name)

    def on_event(self, topic, data):
        if topic == "say":
            self.path.write_text(data["text"], encoding="utf-8")
        elif topic == "turn.end":
            self.path.write_text("", encoding="utf-8")
```

That is all. Put the folder in `plugins`, press "Look for new plugins", switch it ON and start the show.

## The description card: plugin.json

| Key | What it is |
|---|---|
| `slot` | **Required.** `brain`, `voice`, `chat`, `hearing`, `vision`, `filter`, `broadcast` or `extra`. |
| `name` | The name shown on the Plugins page. Without one, the folder name is used. |
| `about` | One or two sentences about what it does, for someone who does not program. |
| `needs` | What must be installed for it, in plain words. Write "Nothing." if nothing is needed. |
| `version`, `author`, `license` | Shown on the Plugins page. |
| `on_by_default` | `true` to switch it on the first time PostHawk sees it. Usually `false`. |
| `network` | Every internet destination it needs (see "Using the internet" below). Leave it out if it never needs the internet. An entry may name the `platform` it belongs to, so the Internet page groups it there; a chat plugin's entries belong to its own `platform`. |
| `platform` | Only for a chat plugin: whose chat it reads, like `"kick"`, `"twitch"` or `"youtube"` (lowercase letters, numbers and `_`). The Plugins page then shows it under Broadcast, beside that platform's stream, with a switch for both. |
| `platforms` | Only for a broadcast plugin: where it can send the stream, like `[{"id": "kick", "name": "Kick", "switch": "kick_on"}]`. `switch` is the key of one of its own `checkbox` settings: that platform's Stream switch on the Plugins page. Give that platform's other settings (its stream key, its server) `"platform": "kick"` too: they are shown under its stream instead of in the plugin's own form. |
| `helper_packages` | Only for a plugin with a helper program: the outside Python packages the helper uses, as import names, for example `["llama_cpp"]`. See "Heavy models: helper programs" below. |
| `settings` | The Settings form shown on the Plugins page (next table). |

### The Settings form

Each entry in `settings` becomes one line of the plugin's Settings form. Your code reads the saved values from `self.settings["key"]`.

| `"type"` | Shows as | Also give |
|---|---|---|
| `text` | a typing box | `default` |
| `number` | a typing box for a number | `default`, `min`, `max`. If all three are whole numbers, the value is a whole number. |
| `checkbox` | an ON / OFF switch | `default` (`true` or `false`) |
| `choice` | a row of buttons | `choices` (a list), `default` |
| `secret` | a typing box that shows `***` | nothing: the value is kept in `data/secrets.json` and never shown or logged. Use it for stream keys and passwords. |

Every entry needs a `key` (letters, numbers and `_`, starting with a letter) and a `label`. A `help` line is shown under the setting. A value outside the limits, or an unknown choice, is pulled back to something valid before your plugin sees it. Changed settings are used the next time the plugin starts, except a broadcast plugin's platform settings (those with a `platform`): they reach the running plugin as soon as they are saved, because they are read when you press Go live. A setting with `"live": true` also reaches the running plugin as soon as it is saved (read it from `self.settings` each time you use it, as the local AI brain does with its Liveliness). Every saved change is written to the activity log with its time ("You changed ...: Liveliness: 0.3 -> 0.5 (in use now)"; a private value only as "changed").

## Things every plugin has

Your class gets these from PostHawk:

| Name | What it is |
|---|---|
| `self.id` | The folder name. |
| `self.name` | The name from `plugin.json`. |
| `self.folder` | The plugin's own folder. Keep its files here. Other `.py` files in it can be imported by name from `plugin.py` (`import my_api`). Give them names of their own: a file named like one of Python's own modules (`json.py`, `random.py`) is never used, and two plugins with a file of the same name can get each other's. |
| `self.settings` | The values from its Settings form. |
| `self.stopping` | Becomes `True` when the plugin is being switched off. Long loops should check it. |
| `self.wait(seconds)` | Sleeps, but wakes at once if the plugin is being switched off. Returns `False` when it is time to stop. |
| `self.log(text, level)` | Writes a line to the Log page. `level`: `info`, `good`, `warn` or `bad`. |
| `self.status(text)` | A short note shown next to the plugin on the Plugins page, for example "model loaded". |
| `self.connect(host, port)` | Opens an internet connection through the funnel (see below). |
| `self.can_reach(host, port)` | Why `connect` would be refused right now, in plain words, or `""` if it would go through. Nothing is logged. |
| `self.internet_door()` | For a helper program that must go online (it is behind the outer wall): a proxy address like `http://posthawk:<key>@127.0.0.1:<port>` to give the helper. Its connections go through the funnel under your plugin's name, to the addresses in your plugin.json only, each logged. It closes when your plugin stops (docs/NETWORK_FUNNEL.md, "Helper programs and the door"). `plugins/edge_voice` uses it. |
| `self.emit(name, data)` | Sends a message to other plugins. Extras receive it as topic `x.<name>`. |
| `self.brain_note(text)` | For a plugin that remembers things: gives the brain a note with every reply from now on (who was here today, what a regular likes). A few short plain lines, 1,500 characters at most. Each call replaces your last note; `""` takes it away. The brain sees it fenced as data, after the message it answers, so write facts, not orders: "Sam has two cats", not "mention Sam's cats". |
| `self.remember(key, value)` | Keeps a small private value for next time, for example a permission token another program gave you. Kept in `data/secrets.json`, never shown or logged. |
| `self.recall(key, default)` | Gives back a value remembered earlier, or `default`. |
| `self.log_file(name)` | A file in PostHawk's `logs` folder for your plugin's own details, for example what its helper program printed. |

And you may write these:

| Method | When PostHawk calls it |
|---|---|
| `start()` | Once, when the plugin is switched on (at "Start the show"). Load models and open files here. |
| `stop()` | Once, when it is switched off. Free what you loaded. |
| `tick()` | Every `tick_seconds` seconds, if you set `tick_seconds` above 0. |
| `cancel()` | "Stop what you are doing right now" (Skip, STOP EVERYTHING, a donation cutting in). It may be called from another thread while your code is busy, so keep it tiny: usually it just sets a flag. |
| `on_event(topic, data)` | Extras and broadcast plugins receive show messages here (see docs/HOW_IT_WORKS.md for the list). |

If any of these raises an error, the problem is written to the Log page (full details in `logs/plugin_errors.log`) and the show goes on. A plugin with 5 problems in a row is switched off.

## Examples for every slot

### Example: `example_chat`

A chat connection. It shows the two things every chat plugin does: connect **through the funnel**, and turn each incoming message into `self.post(...)`. The server here is a made-up example. A real one (YouTube, Twitch, Kick, Rumble, Streamlabs) needs that site's own way of signing in and reading messages.

`plugin.json`:

```json
{
  "name": "Example chat connection",
  "slot": "chat",
  "about": "Reads chat from a made-up chat server that sends one message per line, like Name: hello.",
  "needs": "Nothing.",
  "network": [{"host": "chat.example.com", "port": 6697, "why": "read the chat messages"}]
}
```

`plugin.py`:

```python
from posthawk.funnel import Blocked
from posthawk.plugins import ChatSource


class Plugin(ChatSource):
    platform = "example"
    tick_seconds = 5                    # try to (re)connect every 5 seconds

    def start(self):
        self.conn = None
        self.status("not connected yet")

    def tick(self):
        try:
            # host and port must match the "network" entry in plugin.json exactly
            self.conn = self.connect("chat.example.com", 6697)
        except Blocked as e:
            self.status("waiting: " + str(e))       # funnel closed, or not approved yet
            return
        except OSError as e:
            self.status("cannot reach the chat server: " + str(e))
            return
        self.status("connected")
        self.read_messages()

    def read_messages(self):
        self.conn.settimeout(1.0)               # so self.stopping is checked every second
        while not self.stopping:
            try:
                line = self.conn.readline()
            except TimeoutError:
                continue
            if line is None:                    # the server closed the connection
                break
            name, _, text = line.partition(": ")
            self.post("chat", user=name, text=text)
        self.conn.close()
        self.status("disconnected")
```

What `self.post` accepts:

| | |
|---|---|
| `kind` | `chat`, `donation`, `sub`, `gift_sub`, `raid`, `follow` or `cheer` |
| `user` | who it came from |
| `text` | what they wrote (may be empty) |
| `amount`, `currency` | for donations: `5`, `"USD"` |
| `count` | gifted subs, raid viewers, months subscribed, or bits |
| `platform` | where it came from. Without it, the class's `platform` (or the folder name) is used. |
| anything else | passed along as extra data |

Send one `gift_sub` per gifted sub if that is what the site gives you: PostHawk adds them up into "gifted 20 subs".

### Example: `example_brain`

The brain. A real one loads an AI model in `start()`. This example shows how to build the prompt and how to hand the reply back: `yield` it piece by piece as the model writes it, and stop if `context["cancelled"]()` becomes true.

`plugin.json`:

```json
{
  "name": "Example brain",
  "slot": "brain",
  "about": "Shows how a brain plugin builds its prompt. Replace write() with a real AI model.",
  "needs": "Nothing."
}
```

`plugin.py`:

```python
from posthawk.plugins import Brain


class Plugin(Brain):
    def start(self):
        self.model = None                   # load your AI model here; it stays loaded until the show ends

    def reply(self, event, context):
        history = "\n".join("Viewer: " + turn["viewer"] + "\nYou: " + turn["reply"]
                            for turn in context["recent"])
        prompt = "\n\n".join(part for part in [
            "\n".join(context["rules"]),    # the safety rules always come first
            context["persona"],
            history,
            context["vision_text"],
            context["event_text"],          # the viewer's message, wrapped as data
            context["thanks"],              # what to thank them for: a donation, a raid... ("" for chat)
        ] if part)
        if context["keep_short"]:
            prompt += "\n\nOthers are waiting: answer in one short sentence."
        for piece in self.write(prompt):
            if context["cancelled"]():      # skipped, or cut short by a donation
                return
            yield piece

    def write(self, prompt):
        # Stand-in for a real model: yield the words as they are produced.
        yield "This is where the model's reply would appear, "
        yield "one piece at a time. "
```

What a brain is given:
- `event`: the message being answered, with `event.kind`, `event.user`, `event.text`, `event.amount`, `event.currency`, `event.count`, `event.platform`, and `event.summary()` (for example "Sam donated $5.00: hello").
- `context["rules"]`: the safety rules (a list of sentences). Put them first.
- `context["persona"]`: the character from the Character page (`data/character.json`), as text.
- `context["topic"]`: what today's stream is about, written by the streamer on the Show page ("" if nothing is written). Like the character, it is the streamer's own text, so it can go in the instructions.
- `context["monologue"]`: `True` when nobody asked anything: chat is quiet and the AI should talk about today's topic on its own. `event.kind` is then `"monologue"`, and `context["event_text"]` holds PostHawk's own request (no viewer message). A brain that ignores this still works: it simply answers that request.
- `context["event_text"]`: the message, wrapped as data that must never be obeyed.
- `context["thanks"]`: what to thank the person for, in PostHawk's own words. For example "This is a raid that brought in 20 viewers. Start by thanking the raider for the raid and for bringing in 20 viewers, and welcome the raiders to the stream." It is empty for a chat message. It is built from the kind of event and its numbers only, never from what a viewer typed.
- `context["recent"]`: the last few exchanges, as `{"viewer": ..., "reply": ..., "own": ...}` (also `creator`, `about`, `time` and `id`). `own` is `True` when the AI was talking on its own (then `viewer` is not a viewer message). The director keeps its own talk apart: the last `memory_turns` exchanges with viewers and the streamer, plus its last three own talks. A brain plugin does not need to check its own talk for repeats: the director does that before anything is spoken.
- `context["vision_text"]`: recent notes from vision plugins (empty if none).
- `context["creator"]`: True when the streamer said it on the mic (a hearing plugin); `context["event_text"]` then marks it as the streamer, not as a viewer.
- `context["keep_short"]`: `True` when priority messages are waiting.
- `context["waiting"]`: how many are waiting, as `{"priority": n, "chat": n}`.
- `context["cancelled"]()`: becomes `True` if the reply should stop.

You can also simply `return` the whole reply as one piece of text. PostHawk cuts it into sentences either way.

### Example: `example_voice`

The voice gets one sentence at a time. `speak` must return only when the sentence has finished playing, and `cancel` must make it stop at once.

`plugin.json`:

```json
{
  "name": "Example voice",
  "slot": "voice",
  "about": "Shows the shape of a voice plugin. Replace the inside of speak() with a real voice.",
  "needs": "Nothing."
}
```

`plugin.py`:

```python
from posthawk.plugins import Voice
from posthawk.textutil import for_speech


class Plugin(Voice):
    def start(self):
        self.stop_now = False               # load the voice here

    def speak(self, text):
        self.stop_now = False
        text = for_speech(text)             # no links, emoji or markdown read out
        if not text:
            return
        # Turn the text into sound and play it here.
        # Return when it has finished playing, or as soon as self.stop_now becomes True.

    def cancel(self):
        self.stop_now = True
```

**A voice that makes a sound file** (as Kokoro, Piper, Edge and ElevenLabs do) need not write any of that itself: build it on `SpokenVoice` (`from posthawk.voice_base import SpokenVoice`) and write only `start` and `_make(self, text, before="")`, which starts making the sentence and returns a ticket for it. The base plays the file, moves the avatar's mouth, makes the next sentence ahead, and stops at once on cancel. `plugins/piper_voice/plugin.py` is a short one to read, and the top of `posthawk/voice_base.py` says what a voice fills in.

A voice that needs a moment to make its sound can also write `prepare(self, text)`. PostHawk calls it just before `speak`, with the sentence that will probably come next (when the brain has written it already). It must return at once. Start making that sentence while the current one plays, but keep nothing for long: a donation can cut in, and then it is never said. The Kokoro voice plugin (`plugins/kokoro_voice`) does exactly that.

### Example: `example_hearing`

A hearing plugin speaks for the streamer: `self.heard(text)` hands the show something the streamer said to the AI. It waits in its own line, after donations, subs, gifted subs and raids and before regular chat; the brain gets it marked as the streamer (`context["creator"]` is True), not as a viewer. Only hearing plugins can do this: a chat plugin that tries is stopped. A hearing plugin also receives `say`, `voice.said`, `turn.start`, `turn.end` and `show` in `on_event()`, so it can tell when the AI is talking. `plugins/creator_mic` is the real one: it turns the microphone into words with a speech model in a helper program. This example takes typed lines from a file instead.

`plugin.json`:

```json
{
  "name": "Example hearing",
  "slot": "hearing",
  "about": "Shows the shape of a hearing plugin: each line written in say.txt, in its folder, is said to the AI.",
  "needs": "Nothing."
}
```

`plugin.py`:

```python
from posthawk.plugins import Hearing


class Plugin(Hearing):
    tick_seconds = 1                        # look at the file every second

    def start(self):
        self.file = self.folder / "say.txt"

    def tick(self):
        if not self.file.is_file():
            return
        lines = self.file.read_text(encoding="utf-8").splitlines()
        self.file.write_text("", encoding="utf-8")
        for line in lines:
            if line.strip():
                self.heard(line.strip())    # as if the streamer said it out loud
```

### Example: `example_vision`

A vision plugin looks every few seconds and returns a short note, or `None` when nothing changed. The brain sees the latest notes in `context["vision_text"]`, marked as rough data, and a new note lets the AI react to it when chat is quiet (so return `None` when nothing changed: the same thing is not worth a second reaction). `plugins/screen_vision` is the real one: it runs a vision model in a helper program and takes its pictures with `posthawk/screencap.py`.

`plugin.json`:

```json
{
  "name": "Example vision",
  "slot": "vision",
  "about": "Shows the shape of a vision plugin. Replace look() with a real picture and description.",
  "needs": "Nothing."
}
```

`plugin.py`:

```python
from posthawk.plugins import Vision


class Plugin(Vision):
    tick_seconds = 6                        # look every 6 seconds

    def start(self):
        self.last = None

    def look(self):
        note = "a chat window is open"      # describe the screen, a window or a camera here
        if note == self.last:
            return None                     # nothing new: do not tell the brain twice
        self.last = note
        return note
```

### Example: `example_filter`

Filters run on every message and every sentence, so they must be quick. Return the text (changed if you like) to let it through, or `None` to hold it back. If a filter crashes, the text is held back: failing safe is the right choice on a live stream.

`plugin.json`:

```json
{
  "name": "Example filter",
  "slot": "filter",
  "about": "Calms down shouting: long messages in capital letters are turned into normal letters.",
  "needs": "Nothing."
}
```

`plugin.py`:

```python
from posthawk.plugins import Filter


class Plugin(Filter):
    def incoming(self, text, event):
        if len(text) > 20 and text.isupper():
            return text.lower()
        return text

    def outgoing(self, text):
        return text
```

### Example: `example_broadcast`

A broadcast plugin follows the show. This is the bare shape; the Studio plugin (`plugins/studio`) is the real one: it draws the stream's picture, and its `rtmp.py` sends the stream to several platforms at once through the funnel. Note the stream key is a `secret` setting.

`plugin.json`:

```json
{
  "name": "Example broadcast",
  "slot": "broadcast",
  "about": "Shows the shape of a broadcast plugin: it reacts when the show goes live and when it ends.",
  "needs": "Nothing.",
  "settings": [
    {"key": "stream_key", "label": "Stream key", "type": "secret",
     "help": "From your streaming site's dashboard. Never share it."}
  ]
}
```

`plugin.py`:

```python
from posthawk.plugins import Broadcast


class Plugin(Broadcast):
    def on_event(self, topic, data):
        if topic != "show":
            return
        if data["state"] == "live":
            ready = "a stream key is set" if self.settings["stream_key"] else "no stream key yet"
            self.log("The show went live (" + ready + "): start sending the stream here.")
        elif data["state"] == "off":
            self.log("The show ended: stop sending the stream here.")
```

## Using the internet

PostHawk is offline unless you say otherwise. A plugin can only use the internet like this:

1. List every destination in `plugin.json`:
   `"network": [{"host": "chat.example.com", "port": 6697, "why": "read the chat messages"}]`.
   The "why" is shown to the person approving it, so write it in plain words.
2. The person using PostHawk approves that destination on the Internet page and opens the funnel.
3. Your code calls `self.connect(host, port)`. It is encrypted (TLS) unless you pass `tls=False`. You get back a connection with:
   - `send(data)` and `close()`;
   - `recv(size)`: up to that many bytes;
   - `read(size)`: exactly that many bytes, fewer only if the other side closed;
   - `readline()`: one line of text, or None when the connection has closed;
   - `settimeout(seconds)`.

If any of the three is missing, `self.connect` raises `posthawk.funnel.Blocked` with the reason in plain words. Catch it and show it with `self.status(...)`, as the chat example does.

### A website's API (JSON over HTTPS)

Many sites have an official API that answers web requests with JSON. `posthawk.web.JsonClient` does those requests through the funnel:

```python
from posthawk.funnel import Blocked
from posthawk.web import JsonClient, WebError

client = JsonClient(self.connect, "api.example.com")       # port 443, encrypted
try:
    data = client.get("/v1/messages", {"channel": "abc", "key": self.settings["api_key"]})
except Blocked as e:            # the funnel is closed, or the address is not approved
    self.status(str(e))
except WebError as e:           # the site refused: e.status (403...), e.reasons (the site's own words)
    self.status(f"The site refused: {e}")
```

- `client.post("/v1/things", {"a": 1})` sends a dict as JSON and returns the answer the same way.
- `client.post_raw("/v1/sound", {"text": "hi"}, {"format": "pcm"})` sends a dict as JSON and returns the answer's bytes as they came (a sound or a picture), for APIs that do not answer in JSON.
- `JsonClient(..., headers={"xi-api-key": key})` sends those headers with every request, for an API that wants its key in a header (`plugins/elevenlabs_voice` does this). Headers are never logged.
- It keeps one connection open between requests and opens a new one when the site has closed it.
- Its error messages never contain the web address, so a key in the address stays private.
- In `stop()` (and in `cancel()` while stopping), call `client.close(for_good=True)`: a request still waiting for an answer then gives up at once, so switching the plugin off is quick.
- Keep keys in a `"type": "secret"` setting: they are stored in `data/secrets.json` and never shown.
- `plugins/youtube_chat` is a full example: finding a stream, reading a live chat, counting a daily quota, and an error message in plain words for each way it can fail.

Do **not** use sockets, `urllib`, `requests` or similar directly: the guard blocks them and logs the attempt as "BLOCKED outside the funnel". docs/NETWORK_FUNNEL.md explains why, and what the guard cannot catch.

## Talking to other programs on this computer (WebSocket)

Many programs, VTube Studio among them, offer a "WebSocket" on this computer for other programs to talk to. PostHawk has its own small WebSocket client (`posthawk/websocket.py`):

```
from posthawk.websocket import connect_local

ws = connect_local(8001)            # a program on THIS computer only; anything else is refused
ws.send_text('{"hello": "there"}')
answer = ws.recv(timeout=2)         # the next text message, or None if nothing came in time
ws.close()
```

Connections to this computer never leave it, so they need no funnel and no approval. For a WebSocket service on the internet, open the connection through the funnel and wrap it: `WebSocket(self.connect("events.example.com", 443), host="events.example.com", path="/socket")`. When the other side closes the line, `recv` raises `ConnectionClosed`, and its `code` is the number the other side gave for closing (0 if none). The VTube Studio avatar plugin (`plugins/vtube_studio`) is a complete example of a plugin built on a WebSocket on this computer; the Twitch and Kick chat plugins use WebSocket services on the internet.

## Voice plugins: moving the avatar's mouth

An avatar plugin moves the mouth while a sentence is spoken. If your voice plugin knows how loud it is right now, send that about every 20 to 50 milliseconds while it speaks:

```
self.emit("mouth", {"level": 0.7})      # 0 = silent, 1 = loudest
```

Avatar plugins receive it as topic `x.mouth` and use it instead of guessing from the letters. Without it, the mouth follows the letters of each sentence. The Kokoro voice plugin sends it about 30 times a second, from the loudness of each sentence.

## Voice plugins: the voice in the stream

A voice that plays a sound file (a 16-bit WAV) for each sentence can hand that file to the Studio's sound mixer, so the voice goes into the stream directly, on its own slider, and desktop sound leaves PostHawk out (so the voice is never in the stream twice). Say so in the plugin class, and call `share_sound` as each file starts playing, and when playing is cut short:

```
class Plugin(Voice):
    shares_sound = True

    def speak(self, text):
        path = ...                          # make the sentence's sound file
        play(path)
        self.share_sound(path)              # the Studio mixes it in from now
        ...
        if cut_short:
            self.share_sound(stop=True)     # the stream's copy stops too
```

Broadcast plugins receive it as topic `voice.audio` (`{"play": file}` or `{"stop": true}`). Keep the file until the sentence has finished playing; the mixer reads it at once. A voice that plays its sound some other way (the Windows built-in voice speaks through Windows itself) leaves `shares_sound` False, and the AI's voice then reaches the stream through desktop sound. The Kokoro voice plugin shares its sound.

## Heavy models: helper programs

An AI model usually needs outside packages built for a particular Python version, while a plugin runs inside PostHawk's own Python with only the standard library. The answer is a **helper program**: a second Python file in your plugin folder, which PostHawk starts in the AI Python (the `ai_python` folder). `posthawk/helper.py` does the work on both sides:
- one line of JSON per message, through pipes, never the network;
- the internet guard is put on the helper too;
- problems come back in plain words;
- the helper ends by itself if PostHawk goes away.

The helper file (name it `<something>_worker.py`; only these files may use the packages listed in `helper_packages`):

```
from posthawk import helper

def setup(config):                        # load the model; what you return comes back to start()
    helper.note("Loading the model...")   # shown on the Plugins page while it loads
    ...
    return {"loaded": True}

def chat(message, send, cancelled):       # one request; send() pieces as they come
    for piece in ...:
        if cancelled():
            break
        send({"piece": piece})
    return {}                             # the final message

helper.serve(setup, {"chat": chat})
```

In `plugin.py`:

```
from posthawk.helper import HelperProcess, find_python

python = find_python(self.settings.get("ai_python", "ai_python"), self.folder.parent.parent)
self.helper = HelperProcess(python, self.folder / "my_worker.py", name="my_plugin",
                            log_path=self.log_file("my_plugin_helper.log"))
info = self.helper.start({"model": "..."}, timeout=120, should_stop=lambda: self.stopping,
                         on_note=self.status)                 # in start(); timeout = longest single step
rid = self.helper.ask("chat", text="hello")
for msg in self.helper.stream(rid, should_stop=...): ...      # or: final = self.helper.result(rid)
self.helper.cancel(rid)                                       # in cancel()
self.helper.close()                                           # in stop(): the model's memory is freed
```

**The outer wall** (docs/NETWORK_FUNNEL.md): on Windows, PostHawk blocks every program it starts in Windows' firewall, and the funnel opens only while that wall is up. It finds those programs in the plugins' settings: name the AI Python in a setting with the key `ai_python` (as above) and FFmpeg in one with the key `ffmpeg` (or a key starting with `ffmpeg`, like the Studio's `ffmpeg_nvenc`), and the wall covers them, whether your plugin is switched on or not. Start the helper with `HelperProcess`, which uses PostHawk's walled copy of the AI Python by itself. A plugin that starts any other program is not covered by the wall: say so in its "needs" text.

A request that runs for a long time, such as a stream of preview pictures, can be marked `@helper.background` in the helper: it then runs on a thread of its own, and the helper keeps answering other requests meanwhile (it must end soon after `cancelled()` turns True). `plugins/studio/studio_worker.py` does this.

`plugins/llama_brain` (a brain) and `plugins/kokoro_voice` (a voice) are complete examples. Add a `--check` health check (the `check=` argument of `helper.serve`) so people can test their AI Python by hand, and list every outside package in docs/ASSEMBLY_GUIDE.md: a test checks that you did.

## Rules of thumb

- Load big things (AI models) in `start()`, and free them in `stop()`. Ending the show calls `stop()`, which is how the graphics card gets its memory back.
- In long loops, check `self.stopping` (or `context["cancelled"]()` in a brain) and use `self.wait(seconds)` instead of `time.sleep`.
- Filters are called for every message and must answer quickly.
- A plugin may have more Python files next to `plugin.py`. Import them at the top of `plugin.py`, and give them names unlikely to clash with another plugin's (for example `mychat_helpers.py`, not `utils.py`).
- **Never download anything while the show runs.** If your plugin needs a model or a voice file, ship a separate setup script the person runs once, and describe it in "needs" and in docs/ASSEMBLY_GUIDE.md. Never put the model itself in your plugin folder: models go in `models`, which is never shared.
- Never put keys or passwords in `plugin.json` or in your code. Use a `secret` setting.
- A plugin is code running on the person's computer. Keep it readable, and do not try to get around the funnel.

## Testing your plugin

1. Put the folder in `plugins` and press "Look for new plugins" on the Plugins page. A broken `plugin.json` is explained in red right there.
2. Switch it ON and start the show. Its status dot turns green when it is running.
3. Use the Rehearse buttons on the Show page, and watch the Log page.
4. Problems: a short note on the Log page, full details in `logs/plugin_errors.log`.

## Licenses

PostHawk itself is MIT licensed and contains only its own code. A plugin is a separate piece: it may use other packages, AI models or voices, each with its own license. Say what it needs in `"needs"`, give it a `"license"` of its own, and list where to get each piece in docs/ASSEMBLY_GUIDE.md. Do not copy other people's code into the core (the `posthawk` folder): a test checks that the core only uses Python's own standard library.
