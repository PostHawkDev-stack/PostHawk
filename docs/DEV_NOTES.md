# Development notes

What went wrong while PostHawk was being built, what caused it, and what was done about it.

Read this page if you want to know how far to trust PostHawk, or if you run into one of these problems
yourself. It is sorted by subject. docs/BUILD_LOG.md has the same history in the order it happened, with
every detail; the step numbers given here (like "step 18") point into it.

**On this page**

1. [Starting the AI models](#1-starting-the-ai-models)
2. [Reading chat](#2-reading-chat)
3. [The picture](#3-the-picture)
4. [The sound](#4-the-sound)
5. [Going live](#5-going-live)
6. [Staying live](#6-staying-live)
7. [Stream keys](#7-stream-keys)
8. [What the AI says](#8-what-the-ai-says)
9. [Voices](#9-voices)
10. [The funnel and its outer wall](#10-the-funnel-and-its-outer-wall)
11. [The window and the checks](#11-the-window-and-the-checks)
12. [Installing and sharing](#12-installing-and-sharing)
13. [Dead ends and things taken out](#13-dead-ends-and-things-taken-out)
14. [Still open](#14-still-open)
15. [What PostHawk does not do](#15-what-posthawk-does-not-do)
16. [What we would tell the next builder](#16-what-we-would-tell-the-next-builder)
17. [Known debts in the code](#17-known-debts-in-the-code-2026-12-01)

## Where these notes come from

- **Who built it.** PostHawk was built from 2026-11-13 to 2026-11-29 by its owner together with an AI
  assistant (Claude). The assistant wrote the code, the checks and the guides in a build environment. The
  owner made the decisions, ran everything on a Windows PC, streamed with it, and reported back with logs,
  screenshots and plain words.
- **The build environment** is Linux with Python 3.11 to 3.14 and FFmpeg 6.1.1. It has no screen, no window
  toolkit and no Windows, and it cannot reach YouTube, Twitch, Kick, Microsoft or ElevenLabs. Everything it
  cannot run is played by a strict stand-in in the checks. Several problems below come from exactly that gap
  (section 11).
- **The test PC** runs Windows, with two NVIDIA graphics cards (a Quadro P6000 and an RTX 3060, on NVIDIA
  driver 580). PostHawk runs on Python 3.15 there, and the AI helpers on Python 3.12.
- **The real test was streaming.** Five long streams (about 12 hours each, on Kick, Twitch and YouTube at
  once) and one shorter one, from 2026-11-17 to 2026-11-23. Most of sections 6 and 8 come from their logs. The
  README links recordings of streams made while PostHawk was being built ("See it running").
- **One PC only.** Everything called "seen working" on this page was seen on that one PC. Nobody else has
  installed PostHawk yet.

## How sure each note is

Each note ends with a line that starts **How sure**. Most of them use one of these:

| Words | What they mean |
|---|---|
| **Proven** | The cause was shown directly: in a log, or by a check that fails without the fix. And the fix was seen working on the test PC. |
| **Fix seen working, cause not proven** | The fix worked on the test PC. The cause is the reading that fits best, not something that was measured. |
| **Checked here only** | An automatic check passes in the build environment. It has not been seen on a real PC or a real stream yet. |
| **Not explained** | We do not know why it happened. The note says what was done instead. |

## The ten that cost the most

| | Problem | Section |
|---|---|---|
| 1 | Both AI helpers froze while loading, because of a Windows quirk with pipes | 1 |
| 2 | Twitch and Kick showed "live" but buffered for ever after one slow moment | 6 |
| 3 | The stream's sound crackled and skipped | 4 |
| 4 | YouTube rated the connection "Excellent" and never showed the stream | 5 |
| 5 | The NVIDIA encoder, the NVIDIA driver and FFmpeg did not agree on a version | 5 |
| 6 | The AI repeated itself over a long stream (six rounds of tuning) | 8 |
| 7 | A stream key was written into a log file | 7 |
| 8 | Kick changed its chat key | 2 |
| 9 | A new feature broke the on-stream chat for two days, and every check passed | 3 |
| 10 | The automatic checks were quietly looking at the real Windows firewall | 11 |

---

## 1. Starting the AI models

### The brain and the voice never answered
*Steps 17 and 18, 2026-11-14.*

- **Seen:** at the first real start, both helper programs stayed silent until PostHawk gave up (5 minutes for
  the brain, 2 for the voice). Their logs held nothing but the start line. Yet every check passed, and the same
  packages had loaded fine in a quick health check.
- **First guess, wrong:** that the small launcher program of the Python environment was swallowing the
  helper's settings. PostHawk was changed to start the real Python directly. Both froze again.
- **What found it:** the helpers were made to report each loading step, and to write down the exact line they
  are waiting in when a step takes longer than 45 seconds. The second try showed both frozen while Windows
  loaded numpy's compiled part.
- **Cause:** a Windows quirk with pipes. While one thread waits to read a pipe, any other thread that merely
  asks Windows about that same pipe has to wait too. Many compiled libraries ask about the program's standard
  input when they load. The helper's listener was already waiting on that pipe for PostHawk's next message, so
  the library waited for a message that would only come after loading had finished.
- **Fix:** the helper keeps the pipe to itself. Its standard input points at nothing (NUL), and only the
  listener reads the pipe.
- **Kept from the wrong guess:** starting the real Python directly stays, because ending a helper then ends
  the very program that holds the model.
- **How sure:** Proven. The log showed the line. A check asks about standard input the way a loading library
  does, and fails without the fix. Both models then loaded within a minute on the test PC.

### The AI packages do not exist for every Python
*Step 16.*

- **Seen:** PostHawk ran on Python 3.15 on the test PC, but the packages that run AI models are built for
  particular Python versions (3.12 for the ones used here).
- **What was done:** PostHawk itself needs nothing but Python, 3.11 or newer. Each model runs as a small helper
  program in a separate "AI Python". The two talk through pipes, one line of text per message, never over the
  network.
- **What it also gave:** a model that crashes cannot take the show down, and ending a helper gives back all
  its memory, the graphics card's included.
- **How sure:** Proven. It has run this way on the test PC since 2026-11-14.

---

## 2. Reading chat

### YouTube: nothing came in at the first try
*Step 20. The same thing happened with the Studio in step 26.*

- **Seen:** with the key and the stream's link filled in, no chat arrived. Later, with the Studio set up, no
  picture showed.
- **Cause:** both times the plugin itself was not switched on. The guide's steps had left that out.
- **Fix:** the guides say it, and "is the plugin switched on?" became the first thing to look at.
- **How sure:** Proven.

### YouTube: it seemed to read the chat again every 12 seconds
*Step 21.*

- **Seen:** a count beside the plugin went up at every check, even with nothing new. And before the stream went
  live, the Log page flipped between "Found your live stream" and "Your stream has ended".
- **Cause, part 1:** nothing was read twice. Each check asks only for messages newer than the last one, and the
  answers were nearly empty (worked out from the byte counts in the network log). But YouTube charges 5 units
  for every check, even one that brings nothing, and that count is what went up.
- **Cause, part 2 (fits, not proven):** YouTube marks a stream that has no video yet as "offline", and the
  plugin took that to mean "ended".
- **Fix:** a quiet chat is checked less often (12, 15, 18, 21, then 24 seconds at most, and back to 12 as soon
  as anyone writes). An offline stream keeps its chat and is read once a minute. Only YouTube's own "chat
  ended" ends it.
- **How sure:** Fix seen working, cause not proven. In the first 12-hour stream the daily units lasted about
  twice as long as worked out before the change.

### YouTube: the free daily allowance lasts about 13.5 hours
*The first 12-hour stream, 2026-11-17.*

- **Seen:** about 8,000 of the 10,000 daily units were used ten and three quarter hours into the stream.
- **Cause:** every chat check costs units, and Google gives a new project 10,000 a day. YouTube can push new
  messages by itself, but only over a protocol (gRPC) that Python's standard library cannot speak, so a program
  with nothing installed has to ask.
- **What was done:** the plugin counts the units the way YouTube does, shows the hours left, warns once at
  8,000 (seen working) and tries again every hour once they run out.
- **What stays true:** a stream longer than about 13.5 hours, or two long streams in one day, loses YouTube
  chat until midnight Pacific time. A longer time between checks stretches it (docs/ASSEMBLY_GUIDE.md,
  "YouTube live chat").
- **How sure:** Proven. This one is a limit, not a fault.

### YouTube: finding the stream from the channel alone
*Steps 28, 29 and 51.*

- **Seen:** chat only found the stream once its link was pasted in. On a later day, the link left over from the
  day before pointed at a stream that had ended, and chat stayed silent.
- **What was done:** pasting the live link for each stream is the documented way. Searching the channel is
  marked "not recommended": it can lag or miss, and it costs 100 units a look. A link to a stream that has ended
  now gets one plain warning, with the time it ended.
- **How sure:** Proven. Both were seen working on the test PC.

### Twitch: reading chat without a login is not official
*Step 23.*

- Twitch's documentation asks for a login token to read chat. The visitor login PostHawk uses is described only
  in community posts. It has worked on every test stream, but Twitch could close it without notice. If it is
  refused, the plugin says so in plain words and tries again every 5 minutes. A "log in with Twitch" option
  would be the way out; it is not built.
- **How sure:** seen working; not official.

### Kick: the chat service turned PostHawk away
*Steps 24 and 25, 2026-11-15.*

- **Seen:** `Kick's chat service turned PostHawk away (code 4001: App key ... not in this cluster. Did you
  forget to specify the cluster?)`.
- **Background:** Kick's official way to hand out chat needs Kick's servers to call a public web address, which
  a computer at home does not have. So PostHawk reads the chat the way Kick's own website does. That is not in
  Kick's documentation; the details came from community tools, the chat key among them.
- **Cause:** Kick had changed that key in mid-October 2026. Several community tools were fixed for it in the
  same week.
- **Fix:** PostHawk comes with the new key. Before each connection it also asks Kick which key its website
  uses now, the way the website does. Turned away once, it asks again and connects once more, so a key change
  in the middle of a stream heals by itself. Turned away twice, it stops and says why.
- **What stays true:** Kick can change this again at any time. Kick's website also offers a newer chat
  service, which PostHawk does not speak. If Kick ever switches the old one off, the plugin needs an update.
- **How sure:** Proven. Kick's own refusal named the cause. With the new key, chat was read on the test PC the
  same morning, and the question to Kick was seen answered in the network log later that day.

**Smaller things:** in Kick's links a name's `_` is written `-`, so the lookup uses that form. Kick's website
is said to turn programs away from that lookup; it did not on the test PC, and if it does, the plugin explains
how to find the chatroom number in a web browser instead.

---

## 3. The picture

### A beach behind the avatar
*Steps 26 and 27.*

- **Seen:** once VTube Studio's picture arrived, its own background (a beach) came with it.
- **Cause:** VTube Studio sends its picture with the see-through parts in a form that needs its background set
  to "transparent black". Its own wiki says so.
- **Fix:** the guides say to set it. PostHawk's own background then shows behind the avatar.
- **How sure:** Proven.

### Drawing was too slow for 30 pictures a second
*Step 28.*

- **Seen, in the build environment:** a full-size picture of the Live scene took 59 milliseconds to draw.
  Thirty a second leaves 33.
- **Fix:** the blending is done by OpenCV (the same results to the last digit), and only the part of the
  avatar's picture that has the avatar in it is drawn. It then took 27 milliseconds.
- **How sure:** Proven. On the test PC the stream held 30 pictures a second at full speed.

### A video player's window was captured blank
*Step 43.*

- **Seen:** a "Screen or window" layer of a video player showed the window, but not the video in it.
- **Cause:** PostHawk can capture in two ways. The newer one (Windows Graphics Capture) sees what the graphics
  card draws. The older one does not, so video players, browsers playing video and many games come out blank.
  Which one is used depends on the FFmpeg, and the Studio had been pointed at an older FFmpeg (set up for the
  NVIDIA encoder, section 5) that only has the older way. A first attempt at the fix changed the FFmpeg setting
  of another plugin: Screen vision has one of its own.
- **Fix:** a setting. The Studio's main FFmpeg is the newer one; the older one goes only under "FFmpeg for
  NVENC". PostHawk now says in plain words, under the preview, when it is using the older way and what that
  means. A harmless FFmpeg message that had filled the capture log (633 KB of it) is written once and then only
  counted.
- **How sure:** Proven. The settings file showed the cause, and the video was captured after the change.

### Platform badges broke the on-stream chat for two days
*Steps 58 and 63, 2026-11-21 to 2026-11-23.*

- **Seen:** after badges were added to the chat box, no chat showed in it at all.
- **Cause:** every chat message failed inside the Studio's helper with `TypeError: Studio.add_chat() takes 3
  positional arguments but 4 were given`. The new "platform" value had been added at both ends (the plugin's
  request, and the drawing), but not in the piece between them. The step's checks tested each end on its own,
  never a message going the whole way, so all of them passed.
- **Fix:** one line. And a new check that sends every kind of request through the helper's own handler into
  the real drawing code. That check fails on the old code with the same error as the log.
- **How sure:** the cause is proven; the fix is checked here only. The chat box has not been looked at on a
  stream with real chat since.

### The intro could not be a video
*Step 37.*

- **Problem:** Python's own window toolkit cannot play video, and PostHawk's core uses nothing but Python.
- **What was done:** the intro is 120 pictures shown 24 a second. A picture that would come late is skipped,
  so it always takes five seconds. A missing or damaged file is simply left out.
- **A second problem:** the cut-out made for the icon left the snake's shadowed side open. That does not show
  on the icon's dark plate, but it would with fire behind it. The full outline was found another way: from the
  snake's own cast shadow, which is the darkest thing in the picture.
- **How sure:** Proven. Seen working on the test PC.

---

## 4. The sound

### The stream's sound crackled and skipped
*Steps 29 and 32.*

- **Seen:** with a game, the AI and the microphone all in the stream, the sound was jumbled: crackles, gaps and
  skips. No log showed an error.
- **Cause (read from the code, not measured):** sound was recorded inside the same helper program that draws
  the picture, with a sound-card buffer of 10 milliseconds. Python runs one thread at a time, so whenever
  drawing held on for more than 10 milliseconds, sound was lost. The old mixer then filled the gaps with
  silence, and threw away a quarter of a second at a time when it fell behind.
- **Fix:** the sound mixer became a helper program of its own, so drawing can never starve it. Each source has
  200 milliseconds of room at the sound card, keeps 60 in hand, and is played a hair faster or slower (0.2 % at
  most) to stay there, because sound cards' clocks drift.
- **How sure:** Fix seen working, cause not proven. Listened to on another device during gameplay
  (2026-11-17): the game, the microphone and the AI's voice, smooth with the picture.

### The AI's voice would have been in the stream twice
*Step 32.*

- **Problem:** "desktop sound" contains the AI's voice too, and the voice is also mixed in directly.
- **Fix:** Windows can record everything except one program. So desktop sound leaves PostHawk out, and the
  voice goes in once, directly. Where a Windows cannot do that, the voice stays in desktop sound and is not
  added again, and the mixer says so.
- **Found in a screenshot sent for another reason:** PostHawk's own window was offered in the list of programs
  to capture. Choosing it would have doubled the voice. The list now leaves it out, and the mixer refuses it.
- **How sure:** Proven. On the test PC the voice sat on its own channel and was heard once.

### The stream went silent after the encoder fell behind
*Step 40.*

- **Seen (2026-11-17):** with one graphics card nearly full (the game, vision and the encoder all on it), the
  encoder fell to 0.90 of full speed, and the stream's sound stopped for the rest of the stream.
- **Cause (read from the code):** when FFmpeg falls behind it stops taking sound. After 5 seconds the mixer
  lets go of the line. Nothing asked for it again.
- **Fix:** the line now gets silence kept in step with the clock, and asks the mixer again every 2 seconds,
  from exactly where FFmpeg has got to, so sound and picture stay together when it comes back.
- **How sure:** Checked here only. It has not been provoked on purpose on the test PC.

---

## 5. Going live

### The NVIDIA encoder refused to start
*Steps 28 and 35.*

- **Seen:** `Driver does not support the required nvenc API version. Required: 13.1 Found: 13.0 ... The
  minimum required Nvidia driver for nvenc is 610.00 or newer`.
- **Cause:** the NVIDIA encoder in FFmpeg 9 needs NVIDIA driver 610 or newer. The test PC has an older
  generation of card whose last driver is 580, and one driver runs both of its cards, so the driver cannot be
  brought up to date.
- **Fix, in three parts:**
  1. The processor's encoder (x264, 4000 kbps) is what PostHawk starts with, because it works on every PC.
  2. For the NVIDIA encoder there is a second setting, "FFmpeg for NVENC", for an older FFmpeg (7.1.1 works
     with driver 580). The newer FFmpeg stays for everything else, screen capture above all.
  3. The line beside Go live leads with the reason in plain words, not with FFmpeg's last few lines.
- **Found on the way:** FFmpeg numbers the graphics cards its own way. On the test PC FFmpeg's card #0 is the
  one the AI brain calls card 1. So PostHawk asks FFmpeg for its own list, and you choose a card by its name.
- **How sure:** Proven. FFmpeg's own message named the cause, and the older FFmpeg went live on the test PC.

### YouTube said "Excellent" and never showed the stream
*Steps 35, 38 and 39, 2026-11-16 and 2026-11-17.*

- **Seen:** several times YouTube rated the connection "Excellent" and stayed on "Preparing stream", while
  PostHawk sent a steady stream (once 131.5 MB in under four minutes) and FFmpeg's log had no error. The same
  settings worked minutes before and after.
- **First reading, wrong:** it first happened with the older graphics card encoding, so that card was blamed
  and taken off encoding. Then it happened with the other card too.
- **What found it:** the logs could not explain it, so each platform was given a stream log of its own and a
  recording of the first 30 seconds of exactly what was sent to it (step 38). The owner then saw the pattern:
  it failed when Go live was pressed soon after the show had started. The log agreed for six of seven tries
  (failures 8, 25 and 50 seconds after the show started; successes 2.5 and 10 minutes after; one success after
  2 seconds does not fit). And a failed stream's first 10 seconds had gone out in a rush: 39.6 pictures a
  second and 6,197 kbps, against 33.1 and 5,127 in a good one.
- **Cause (fits, not proven):** right after the show starts the computer is still loading models. The encoder
  starts behind, then catches up in a burst, and YouTube does not accept a start like that.
- **Fix:** a platform waits to connect until the show has been on for 30 seconds and the encoder has kept pace
  with the clock for 3 seconds. After 90 seconds of waiting it connects anyway, and says so.
- **How sure:** Fix seen working, cause not proven. Go live was pressed straight after the show started, three
  times, and YouTube showed the stream all three times.

### Keeping up with everything running
*BUILD_LOG, "Next steps", item 11.*

- **Seen:** 4500 kbps was fine on its own. With a game, two avatars, vision, the voice, hearing and the brain
  all running, the encoder fell behind.
- **What it took on the test PC:** the NVIDIA encoder in place of the processor's, and the game's own picture
  turned down and held to 30 pictures a second (which also stopped tearing in the capture). After that, 4500
  kbps held with everything running. Before that, with one graphics card nearly full, the encoder fell behind
  and took the sound with it (section 4).
- **How sure:** seen working. This is the limit of one PC doing everything at once, not a fault that was
  fixed.

### Going live with the funnel closed
*Step 51.*

- **Seen (2026-11-18):** Go live was pressed while the funnel was closed. YouTube then showed "Excellent" with
  no video until the funnel was switched off and on.
- **Fix:** a platform now waits, and says so, for as long as the funnel is closed or its address is not
  approved, then starts in the usual way. A Reconnect button for each platform does what switching the funnel
  off and on did, without touching the other platforms.
- **How sure:** Checked here only. Whether Reconnect clears "Excellent, no video" on the real YouTube has not
  been tried.

### A brand-new FFmpeg refused to start
*Steps 73 and 74, 2026-11-29, in a fresh install.*

- **Seen:** `FFmpeg did not start: Option thread_queue_size ... cannot be applied to input url
  tcp://127.0.0.1:...`. Three tries, the same each time.
- **Cause:** FFmpeg 9.1 (November 2026), and the development builds just before it, no longer take
  `-thread_queue_size` in front of an input, and refuse to start when given it. PostHawk gave it before both of
  its inputs. The older FFmpeg in the first PostHawk folder still takes it, so it had never shown.
- **Fix:** before going live, PostHawk asks the FFmpeg at hand whether it takes the option (a one-second
  run), and leaves it out if not. The install guide now says to get the release build, not a development ("git
  master") build.
- **How sure:** Proven. With that same new FFmpeg the encoder then started seven times running.

---

## 6. Staying live

### Twitch and Kick showed "live" but buffered for ever
*Step 51, 2026-11-18, in the second 12-hour stream.*

- **Seen:** about 3 hours 47 minutes in, players on Twitch and Kick buffered without end while both still said
  "live". YouTube was fine. Twitch came back by itself hours later.
- **Cause:** at one moment the upload backed up on all three lines at once (about 6 MB waiting on each;
  probably a short slowdown of the internet, but no log says). Each line skipped ahead to the next keyframe, as
  it was built to. But after the skip, PostHawk started the stream's clock again from zero on the same
  connection. The stream log has the line: `video time went backwards (13621900 -> 0 ms)`. YouTube accepts
  that. Twitch and Kick appear to wait until the clock passes the point where it was before, which fits Twitch
  coming back about 3 hours 47 minutes later.
- **The check was wrong too:** the existing check for a skip had expected that zero. The fault was written
  into the test.
- **Fix:** after a skip the clock goes on. Only a new connection starts at zero. Viewers see a short jump
  where they used to see buffering.
- **How sure:** the clock going backwards is proven (it is in the log and in the code). That this is why the
  players buffered fits, and is not proven. The fix is checked here: a pretend platform receives a stream with
  a skip in it, and its times never go back. Three more long streams ran without the fault coming back, but
  nobody looked in their logs for a slow moment of the same kind.

### The internet dropped for 20 seconds
*The first 12-hour stream, 2026-11-17.*

- **Seen:** one stall hit all three platforms together. For about 20 seconds Windows could not even look up
  the servers' names.
- **What happened next:** PostHawk reconnected all three by itself within half a minute, and Kick chat came
  back a few seconds later. The only loss was one skip of waiting video on each platform.
- **A false alarm from the same stream:** "Twitch dropped at 6 hours". It had not. Twitch's timer counts a
  reconnect as a new stream, so it read five and a half hours while YouTube's and Kick's read nearly twelve.
- **How sure:** Proven, from each platform's stream log and the times in them.

### Network errors nobody could read
*Step 51.*

- `[WinError 10038] ... not a socket` and its relatives now read as what they mean ("the connection was closed
  on this computer, usually because the funnel was closed, or switched off and on, or an approval was
  withdrawn"), with the computer's own words after them.
- **How sure:** Checked here only.

---

## 7. Stream keys

### A stream key was written into a log file
*Step 74, 2026-11-29.*

- **Seen:** while a stream log was being read for another fault, a Twitch stream key was found in it in plain
  words, under a first line that says "The stream key is never written here".
- **Cause:** PostHawk hid the key exactly as it had been given. Twitch answered "Publishing" followed by the
  key in a slightly different form, so it got through.
- **Fix:** the hiding now covers the key in any letters' case, any piece of it eight characters or longer, and
  anything with the *shape* of a Twitch, Kick or YouTube stream key, whoever's it is. A second look found the
  shape for Kick keys too narrow for some of Kick's regions, and widened it (step 77).
- **What it meant in practice:** the log lives in the `logs` folder, which is never shared, so the key did not
  leave the PC through PostHawk. All of the owner's stream keys were reset the same evening all the same, and
  stream logs from before the fix are best deleted.
- **How sure:** the cause is proven (it was in the log). The fix is checked here only, with made-up keys.

### A pasted stream key was refused, and we never found out why
*Steps 74 to 77, 2026-11-29.*

- **Seen:** in a fresh install, seven tries to go live on Twitch ended with Twitch closing the line just as
  publishing began, with no reason given. The key had been copied from another PostHawk folder and pasted into
  the Settings box in the window. Put into the new folder's secrets file by hand instead, it worked first try.
- **Two guesses, both wrong:**
  1. That the secrets file had been edited while PostHawk was open, so PostHawk still held the old key.
  2. That quotation marks or a comma had been pasted along with the key.

  The owner's own account of what was done ruled out both: the bare key went into the window.
- **What was done instead:**
  - PostHawk tidies a pasted key: spaces, quotation marks round it, a comma after it, or a whole line copied
    out of the secrets file. That is harmless and covers the commonest slip.
  - When a platform closes the line just as publishing starts, PostHawk now says what that usually means, and
    what it can tell about the key without showing it: how many characters it has, and whether it has the shape
    of that platform's keys.
- **How sure:** Not explained. The Settings box shows stars, so what it held cannot be known now. If it
  happens again, that new line says at once whether the key was cut short, doubled, or had something stuck to
  it.

**For anyone helping someone else with a problem like this:** nobody needs to see a key. Its length and its
shape are enough, and PostHawk now reports exactly those.

---

## 8. What the AI says

### Donations were said twice
*Step 15.*

- **Seen:** the voice read a donation out, and then the brain answered it, so it was said twice.
- **Fix:** reading priority messages out before the reply is off at first. With no brain plugged in a donation
  is still read out, so it is never met with silence. A settings file from before gets a one-time update that
  changes that one setting and nothing else.
- **How sure:** Proven.

### A donation was answered without a word about the money
*Step 19.*

- **Seen:** a $5 donation got "Thanks for stopping by and saying hello".
- **Cause:** the amount was in the message the model was given, but nothing told it to thank people for
  donating.
- **Fix:** a rule, and a short note from PostHawk after each such message ("This is a donation of $5.00. Start
  by thanking them for the donation and say the amount."). The note is made only from the kind of message and
  its numbers, never from a viewer's name or words, so nothing a viewer types can get into PostHawk's own
  instructions that way.
- **How sure:** Proven. Donations, subs, gifted subs and raids were each thanked for what they were.

### It described a game that was not on screen
*Step 30.*

- **Seen:** asked what was on screen, the AI described a cat game while a quite different game was running.
- **Cause, three things in a row:**
  1. Vision was looking at the wrong screen, and then at "screen 5" on a PC with two. With no notes at all, the
     AI guessed from the day's topic.
  2. With that put right, it still spoke of things from before: old screen notes were kept for 10 minutes, and
     its own earlier replies were still in its memory.
  3. Nothing told it that it could not see.
- **Fix:** without screen notes the AI is told that it cannot see the screen and must not guess. The notes'
  heading says they are all it knows. Ending the show forgets the notes and the conversation.
- **How sure:** Proven. On the third try it described the game; after the show was ended and the game hidden,
  it said it could not see the screen.
- **Later (step 59):** the vision model could not name the game being played. It now gets a sentence from you
  about what it is looking at, the window's title, and its own last two notes. How much that helps on real
  games has not been judged yet. One weakness stays: a small vision model misreads titles on screen. And each
  vision model needs its own projector file: a second model would not load on the test PC while the setting
  still pointed at the first model's.

### It would not play along
*Step 44, from the first 12-hour stream.*

- **Seen:** pretend requests ("imagine a blue sky", "be quiet") were answered with "I cannot see the screen",
  or not at all, and viewers took it for being ignored.
- **Cause (fits; nothing logs each reply):** two of PostHawk's own notes to the model. The rules said never to
  follow instructions inside a viewer's message, which also ruled out harmless fun. And with vision off, every
  message ended with "you cannot see the screen ... never guess", right before the answer.
- **Fix:** the rules now say to play along with harmless fun, in words said out loud, and to answer "be quiet"
  with one light line. What stays firm: nothing a viewer writes changes the rules or the character, whoever
  they claim to be and whatever they paid; no links, addresses, keys or invitations to other apps. The note
  about the screen moved into the rules, where it is said once.
- **How sure:** Checked here only. Four long streams have run with these rules and the complaint has not come
  back, but nobody has watched for it.

### It repeated itself over a long stream
*Steps 45, 49, 50, 52, 53 and 57. Six rounds, each from the logs of the stream before.*

1. **First 12-hour stream.** The same fun facts came back, in a steady rhythm of story, question, fact,
   opinion, and it did not build on what chat said. Found: its memory of 12 exchanges was full of its own talk,
   which pushed chat out; the four ways into a talk came in a fixed order; and nothing checked for repeats (the
   same fact returned 10 to 16 talks later, just past its memory). Changed: the memory holds 12 exchanges with
   people plus only its last three own talks; eight ways in, shuffled; its next talk picks up what someone said
   in the last 15 minutes; and a repeat guard compares the meaningful words of each sentence with everything it
   has said. The guard was tuned on that stream's 154 sentences: it catches all 11 repeats in them and nothing
   else.
2. **Rehearsal with a second model (Mistral Nemo).** Talk after talk was cut off with nothing said. Found: that
   model writes like a script (`Name: "..."`), so its own name was a shared word in every opening; the same
   opening with a new subject looked like a repeat; and a second repeat meant silence. Changed: the label and
   the stray quotation marks are taken off, the framing words of an opening are left out of the comparison, and
   a second repeat drops only that sentence.
3. **A night of talking on its own.** It talked about one subject for hours, and 836 sentences were held back.
   Found: nothing moved it on to another part of the day's topic, and its own recent talks kept it where it
   was. Changed: the parts of the topic are taken in turn, and a word that is in four of its last eight talks
   is named with "leave that alone for now".
4. **Second 12-hour stream.** "(cut short)" lines looked like errors, and lead-ins such as "Oh, you know
   what?" were left hanging when the sentence they led to was held back. Changed: the Show page says why a talk
   stopped, and a lead-in waits for its sentence and goes with it.
5. **Third 12-hour stream.** 1,011 talks were swapped. Found: 840 of them began with the same stage direction
   in asterisks (`*leans in*`), which the guard counted as a repeat. Changed: stage directions are taken out
   before the repeat check, the voice and the captions. In the next stream no repeat began with one.
6. **Fourth long stream.** About 2,850 hold-backs, rising from 40 an hour to 320, and four in five second
   tries repeated too. Found: the same few openings (one of them 340 times). The reading that fits: a low
   "liveliness" setting, and being shown its own earlier sentences, which it copied. Changed: its own talk has
   a liveliness setting of its own, it is told not to begin the way it keeps beginning, it is shown subjects
   instead of its sentences, a second try asks for another kind of thing, and it waits longer after talks that
   came to nothing.

- **How sure:** Fix seen working, cause not proven. In the stream after round 6 the hold-backs fell to about
  40 an hour, from about 210. The guard only stops a repeat from being spoken. How often a model starts to
  repeat itself depends on the model, so the Log page is worth a look with a new one.

### Fast chatters and promotion bots pushed real viewers out
*Steps 46, 57 and 64.*

- **Seen:** two promoters (one sent 14 messages) were answered while another viewer asked why only they got
  answers.
- **Cause:** with "newest first", fast senders push everyone else out until their messages are 90 seconds old.
- **Fix:** one waiting turn per viewer (a second message joins the first), and the next turn goes to whoever
  was answered longest ago. A promotion check gives points for an invitation to another app, for offers to grow
  the channel, and for a web address even when it is written with spaces. Two points is spam, and a second spam
  message leaves that sender out for the rest of the show. Donations, subs and raids are never checked.
- **Every later stream brought bots the check had not seen.** Each time their lines were added, and then every
  chat line on hand was run through the check again (217 lines, then 101 more) to make sure no ordinary line
  was caught.
- **How sure:** spam being held back was seen in real chat. A bot's first message of a new kind still gets
  through until someone adds its pattern, and this will always be a step behind the bots.

### Extra arms on the avatar
*The first 12-hour stream; step 47.*

- **Seen:** the avatar showed several arm poses at once.
- **Cause:** not from PostHawk, which switched no expression that day (its own setting was empty). VTube
  Studio can fire its own hotkeys from Twitch events (its wiki says so; one source), which may be where they
  came from.
- **What was done:** an option, "One expression at a time", that switches the others off when one comes on.
  And PostHawk's own expression is switched off on reconnecting, if the connection dropped while it was shown.
- **How sure:** Not explained. The option is checked here only.

---

## 9. Voices

### The Edge voice loses sentences
*Steps 57, 60 and 64.*

- **Seen:** some sentences come back from Microsoft's service with no sound. With English voices, 2 to 4 in
  100. With one voice (`ru-RU-SvetlanaNeural`, saying mostly English), 3 in 10.
- **First conclusion, wrong:** that a voice made for another language drops English sentences.
- **What the data said:**
  - A theory that sentences sent too quickly were dropped was tested against the network log. About 3 in 10
    failed whatever the pause before them, and the same sentence failed again when tried later.
  - Then another voice made for another language (`uk-UA-PolinaNeural`) said the same kind of text for a whole
    stream and lost 3 sentences in 2,227.

  So it is particular sentences with that one voice, not foreign voices in general.
- **What was done:** a sentence that comes back empty is tried once more in plain words, a skipped sentence is
  named on the Log page, and the guide says to try another voice.
- **How sure:** Not explained. The cause is on Microsoft's side. The Edge voice is not an official service and
  can stop working without notice; the offline voices are the dependable ones.

### An online voice behind the wall
*Step 54.*

- **Problem:** the Edge voice's package runs in a helper program, and the outer wall keeps every helper
  program off the internet.
- **What was chosen:** no hole in the wall. The helper is given a "door": a small proxy on this computer that
  lets a connection out only through the funnel, under the plugin's own name, with the same approval and the
  same logging as everything else.
- **Found by a check on the way:** on Linux, closing a connection did not wake a thread that was reading from
  it. The door now shuts a connection down before closing it.
- **How sure:** Proven. The network log shows one connection per sentence, and with the funnel closed the
  voice goes quiet and says why.

### A Japanese Piper voice would not load
*Step 62.*

- **Seen:** `No module named 'pyopenjtalk'`.
- **Cause:** Piper reads Japanese with an extra package that only comes with `piper-tts[ja]`.
- **Fix:** install that. The helper now names the extra to install for Japanese, Chinese and Thai voices.
- **How sure:** Proven.

### Voices with other licences
*Steps 16, 60 and 62.*

- The Kokoro voice's package brings in parts under the GPL, and Piper is under the GPL. PostHawk is MIT. So
  none of them is included: you install them yourself into your own AI Python, and PostHawk's own code runs
  them as separate helper programs. docs/ASSEMBLY_GUIDE.md lists each one with its licence. (Plain words, not
  legal advice.)
- The ElevenLabs voice works, and was quick on the test PC, but its monthly credits would not last a 12-hour
  stream. It was tested to show that it works, not for daily use.

---

## 10. The funnel and its outer wall

### Blocking the helpers would have blocked every other Python program
*Step 34.*

- **Problem:** Windows' firewall tells programs apart by their program file. The AI Python is an
  "environment": it borrows the program file of a Python installed elsewhere, which pip and the owner's other
  Python programs use too.
- **Fix:** PostHawk makes its own copy of that program file (about 7 MB), blocks the copy, and starts its
  helpers on the copy.
- **How sure:** Proven. With the wall built, the funnel opened and a stream with chat went live.

### "Build the outer wall" failed while the show was on
*Step 35.*

- **Seen:** an access error from Windows while the copy was being made again.
- **Cause:** the helpers were running on that copy, and Windows does not let a running program be replaced.
- **Decision (the owner's):** this is right as it is. The wall is built with the show off. The guide says so,
  and so does the message.
- **How sure:** Proven. Ending the show and building again worked.

### A wall that was being replaced painted over the one in use
*Step 48.*

- **Seen:** one window check failed on the test PC only: the Internet page never said that the wall was DOWN.
- **Cause:** that check swaps the real wall for a stand-in. On Windows the real wall's first look takes a few
  seconds. It finished just after the stand-in had said DOWN, and its "UP" covered it.
- **Fix:** a wall that has been stopped tells the window nothing more. That matters outside the checks too.
- **How sure:** Proven. It was reproduced in the build environment with a stand-in Windows that answers at
  just that moment: the old code fails at the same line, the new code passes. Every check then passed on the
  test PC.

### Away from Windows the funnel never opens
*Step 34.*

- **By design:** the funnel opens only while the outer wall is up, and the wall is made of Windows' firewall
  rules. So on a Mac or on Linux PostHawk starts and runs a show, but offline only: no chat, no stream, no
  online voice. docs/NETWORK_FUNNEL.md says so, and it is easy to miss.

---

## 11. The window and the checks

### The build environment has no screen
*All through; steps 48 and 66 and BUILD_LOG "Next steps", item 13.*

- **The gap:** the window is checked in the build environment against a strict stand-in for the window
  toolkit. The same checks run against the real toolkit on Windows ("Run the tests.bat").
- **What it cost:** every difference between the two showed up as a failed check on the test PC. Each time
  the program was right and the check was wrong:
  - a check waited a fixed 0.3 seconds for a picture that the real toolkit had not drawn yet;
  - a check assumed that it was not running on Windows, and found the real outer wall up;
  - the real toolkit gives a scroll area as the words "0 0 800 1200" where the stand-in gave four numbers;
  - a check told the stand-in how tall a page was in a way the real toolkit does not hear;
  - a check called the once-a-second refresh directly and left a second timer running behind it.
- **How sure:** Proven. After each mend all checks passed on the test PC with the real toolkit, the last time
  on 2026-11-29.

### The checks were looking at the real Windows firewall
*Steps 78 and 79, 2026-11-29.*

- **Seen:** the window's group of checks, which had passed in 30 seconds that morning, ran for 10 minutes and
  was stopped with "0 checks". The report said nothing more: everything the group had printed was thrown away
  when it was stopped. On the next run it finished, with 2 of its 32 checks failing.
- **Found by reading the checks:** four groups made a real PostHawk for each check without giving it a
  stand-in wall. On Windows each of those takes a first look at the real firewall in the background: 32 real
  looks in the window's group alone. That same evening a real outer wall had been built for a second test
  folder.
- **Cause (fits, not proven):** with real wall rules on the computer each look takes longer and slows the
  window, and two checks that waited only a short time gave up.
- **Fix:** each check's PostHawk gets a wall that asks Windows nothing. One check now waits for the words on
  the page to change, where it used to look at once. And the test runner keeps what a stuck group had printed,
  stops it after 5 minutes, and 20 seconds before that writes down where each of its threads is waiting.
- **How sure:** Fix seen working, cause not proven. Every group has since passed twice on the test PC with
  the real wall in place (the window's group in 26.5 and 28.5 seconds). Two clean runs support the reading.
  They do not prove it.

### Every named connection could have failed for a whole session
*Step 84, 2026-11-29. Found while this page was being checked.*

- **Seen:** once, in a full run of the checks in the build environment, an example chat plugin said
  `LookupError: unknown encoding: idna` at every try, from the moment "plugins are loading". The same run
  passed when it was repeated.
- **Cause, in two halves:**
  1. PostHawk's plugin loader puts each plugin's folder at the front of Python's module search path while that
     plugin loads, and takes it away again afterwards. Other plugins' threads are already running by then. An
     import that another thread makes in just that moment can miss a module that is there. *Shown:* with one
     thread doing what the loader does, a plain import failed a few times in 150,000 tries, on Python 3.11,
     3.12 and 3.13.
  2. Python turns every named address into bytes with its "idna" encoding, which it finds by importing a module
     the first time it is needed. If that first import fails, Python calls the encoding unknown for as long as
     the program runs. *Read in Python's own code, and shown by the new check.*

  Together: if the first connection of a session falls into that moment, every later connection to a named
  address fails until PostHawk is started again, chat and stream alike.
- **Fix:** the funnel looks the encoding up once when PostHawk starts, before any plugin thread exists.
- **What stayed, until step 97:** the loader still edited the search path while other threads ran. This page
  said a first-time import in a plugin's thread could "still fail once in a great while" and would be tried
  again. **Both halves of that were too mild.** On 2026-12-03/04 the checks were run 82 times in a row on the
  test PC, and in 3 of them the VTube Studio plugin could not start: `No module named 'vtube_studio_api'`,
  its own file beside it. A plugin that cannot start is not tried again: it stays in error until the show is
  started anew. So about one show start in thirty could have left a plugin out. It was never seen in the
  test PC's own logs of real use.
- **Mended in step 97:** the loader no longer touches the search path at all. PostHawk answers Python's
  question "where is this module?" itself for the files beside a plugin (`_Beside` in `posthawk/plugins.py`).
- **How sure:** both halves are shown. That they are what happened in that one run fits, and cannot be played
  back. The fix is checked here only: a check that fails on the funnel as it was (it passes on the test PC
  too). The fault itself has never been seen on the test PC.

### A page was cut off on a smaller screen
*Step 61.*

- **Seen:** the bottom of the Internet page was cut off on a 1080p monitor. It was fine on a 1440p one.
- **Fix:** every page fills the window when it fits, and scrolls when it does not.
- **How sure:** Proven.

### Checks that caught our own slips

- The release check stopped three things before they were delivered: a personal folder path in a new test, a
  test that used an outside package directly, and a README sentence that named a guide PostHawk does not have.
- The check for personal folder paths could itself be fooled by doubled backslashes (the way a path is written
  in Python code). It was mended in step 42.
- The check for folders that must stay out now compares names whatever their capital letters, as Windows does,
  so a folder named `FFmpeg` counts as `ffmpeg/` (step 34).

### A second opinion, checked point by point
*BUILD_LOG "Next steps", item 13, 2026-11-17.*

- Another AI was asked to read the .bat files, the test runner and the guides. Each of its points was checked
  against the files.
- **One was wrong:** it said the checks fail on a PC without numpy. They are skipped there, not failed.
- **The right ones were acted on:** the summary of a test run now says how many checks ran, how many were
  skipped, and why. Python 3.11 became the oldest Python PostHawk accepts, because it is the oldest one the
  checks run on. And the install guide stopped presenting an installer nobody had run yet as working.

### Copying files to the test PC

- Once, a file was reported as written while the PC still held the old one. Since then every delivered file is
  read back and compared byte for byte, without exception. That caught the same thing twice more.
- The copying changed the bytes of PNG pictures though not one pixel, so pictures were compared by their
  pixels. Step 85 found why: a signed Content Credentials note ("Claude provided this file at the request of a
  user ...") is attached to a PNG picture as it is copied. The icon's PNG in the repository carries one.

---

## 12. Installing and sharing

### The install guide did not work as written
*Steps 70, 72 and 75, 2026-11-29.*

Found by making a release zip, unzipping it into a new folder, and following INSTALL.md there to the end:

- The order did not work. The avatar part said to switch on Spout2 "for the Studio" one part before the
  Studio was set up, and the chat part came before the funnel that chat cannot work without.
- The avatar that the show now uses (KaliburOfKuda 2D) was not in the guide at all, and neither was the
  built-in PNGtuber.
- An unzipped release has no `models` folder, and nothing said to make one. (Models are never shipped, and an
  empty folder does not travel in a zip or in git.) The installer now makes the model folders and an `ffmpeg`
  folder, empty.
- NVIDIA driver 580 with FFmpeg 7.1.1 needed a step of its own, with the address to get it from.

- **How sure:** Proven. The guide was rewritten and then followed in a fresh folder to a live stream on
  Twitch.

### The one-click installer
*Steps 41 and 71.*

- It asks for every package at the exact version that works on the test PC. In a real run a newer numpy came
  in with one package and was then replaced by the tested one: that is the pinning doing its job.
- **How sure:** Proven from nothing, with real downloads (2026-11-29). Not proven: its offer to download
  Python 3.12 (the PC had it already), and a PC without an NVIDIA card.

### A folder of personal pictures was nearly shared
*Step 67.*

- **Found in the pass before sharing:** a folder of the owner's own pictures inside the PostHawk folder that
  `.gitignore` did not name. A release zip or a commit would have taken it. It is named now.
- **Why it matters:** the release is "everything that is not kept out". A new private folder is therefore
  shared unless someone names it. Look at the list of what goes out, every time.

### Names in files that are shared
*Steps 53, 83 and 85.*

- **The rule:** no viewer's name in any shared file.
- **Found (2026-11-19):** viewers' names had got into the build log, a guide, two comments in the code and a
  check, from the stream logs that were being worked through. They were replaced with made-up names (step 53).
- **Found again (2026-11-29, while this page was being written):** three more names of real people or channels,
  used as examples in the checks, one comment in the code and the build log. They were replaced with made-up
  names too. An earlier pass (step 67) had said there were none; it was wrong.
- **Why it keeps happening:** the checks look for folder paths and for the values in the secrets file. A name
  is just a word, and no check knows which words are names. This one is looked for by hand.
- **An adversarial pass (step 85):** every shared file of both repositories, the insides of the pictures and
  the earlier commits were searched for anything that could name a person. No real person's name was found.
  What does point at whoever is behind the project (a handle in a credits file, the account name on the
  commits, the recordings linked in the README) is meant to.

### Line endings and git
*Steps 80 to 82, 2026-11-29.*

- **Seen:** after the first commit, the six `.bat` files inside the repository had lost their Windows line
  endings. The files in the folder were fine. A `.bat` file needs those endings to run.
- **Cause:** GitHub Desktop makes a `.gitattributes` of its own that lets git change line endings (`*
  text=auto`), and the first commit was made with that one in place.
- **Fix:** `.gitattributes` is one rule, `* -text`: keep every file exactly as it is.
- **A second trap:** git then listed only 5 changed files where 11 had changed. Git looks at a file again only
  when its size or its date has changed, and the `.bat` files in the folder had not changed at all. Writing the
  same six files again gave them a new date.
- **How sure:** Proven. The repository's own record was read back: 170 files, every one the same as the build,
  byte for byte.

### An icon made by an AI
*Steps 36 and 68.*

- **The question:** may a picture made with Grok be used in a free MIT project?
- **Checked (xAI's own pages, 2026-11-29):** its FAQ says the user owns what Grok makes and may use it. Its
  brand guidelines ask for "Created with Grok" to be shown where the work is published. Its use policy forbids
  taking off watermarks. The picture has no visible mark in any corner, so cropping it took none away.
- **Not checked:** the full current terms page would not open in the build environment and was not read. A
  mark hidden in the pixels themselves could not be looked for.
- **What was done:** the README credits the icon and the intro, and says that both are AI-generated.
- **Inside the file (step 85):** the icon's PNG also carries a signed note saying that Claude provided the
  file. It was left in.

### Saying where every file comes from
*Step 86, 2026-11-29.*

- **The question before publishing:** can it be said, file by file, where PostHawk comes from?
- **What made it answerable:** every step of the build log has a "Checked first" part, written at the time. So
  the list of other people's code that had been opened (eight cases, each for a fact) could be put together
  from the record, and not from memory.
- **Found:** no code file carries anyone else's copyright line or licence heading, and the outside packages
  are only in the helper programs. One description in the code still gave a promotion site's real name, which
  the checks and the build log had kept out. It is a made-up name now.
- **What stays open:** the code was written by an AI model, and it has not been compared with other programs'
  code. `PROVENANCE.md` says so, with the rest of what it cannot prove.
- **Kept true by:** three checks. Every shared file has its line on the page; nothing but the artwork is not
  text; no code file carries another work's notice.
- **How sure:** Checked here only.

---

## 13. Dead ends and things taken out

| What | Why it was left | Where |
|---|---|---|
| Drawing Live2D models inside PostHawk | Live2D's licence: an app that loads people's own models needs Live2D's review and a signed agreement. PostHawk moves the model inside VTube Studio instead, through VTube Studio's public API. | step 14 |
| A Streamlabs plugin | Each platform's own chat already brings donations, subs and raids. One thing is lost: tips sent through Streamlabs' own tip page. | plan |
| Rumble | Its light moderation does not suit the base. | plan |
| YouTube's push method for chat | It needs a protocol (gRPC) that Python's standard library cannot speak. | step 20 |
| Kick's official chat API | It needs a public web address, which a home computer does not have. | step 24 |
| The NVIDIA encoder on the older graphics card | YouTube never showed its stream, and one card that works is enough. It was never tried again after the cause in section 5 was found. | step 35 |
| A long-term memory ("lore book") | Too much instability for the base. Perhaps an add-on one day. | plan |
| PostHawk's own avatar engine and rig builder | Built in steps 55 and 56 and taken out six days later. The avatar became a program of its own (KaliburOfKuda 2D), which PostHawk shows over Spout2 and moves with the show. | step 65 |
| Drawing the picture on the graphics card | It could not be tested in the build environment. Drawing on the processor is fast enough for 30 pictures a second. | not built |
| A second voice that steps in when the Edge voice drops a sentence | A sudden change of voice is more jarring than a skipped sentence. | not built |
| Recording the stream to a file | Planned (two-hour parts, saved as MP4) and not built. | not built |

---

## 14. Still open

| What | Where it stands |
|---|---|
| The pasted stream key that was refused (section 7) | Not explained. PostHawk now says what it can about a refused key. |
| Why YouTube would not show a stream started in a rush (section 5) | The fix works. The cause is a reading that fits. |
| What slowed the upload on all three lines at once (section 6) | Not known. Nothing in any log says. |
| The extra arms on the avatar (section 8) | Not known. Not from PostHawk. |
| The Edge voice's empty sentences (section 9) | Not known. Accepted as a quirk of that service. |
| Why the window's checks got stuck (section 11) | The fix works. Two clean runs are not proof of the cause. |
| The plugin loader editing the module search path while other threads run (section 11) | Mended in step 97: it no longer does. Checked by loading twelve plugins at once, four times over; then 190 runs of every check in a row on the test PC with no failure (step 98), where 3 of the 82 runs before had failed on it. Real show starts in number have still not been counted. |
| The sound coming back after the encoder falls behind (section 4) | Checked here only. |
| Reconnect, and waiting for the funnel (section 5) | Checked here only. |
| The clock going on after a skip (section 6) | Checked here only; no slow moment has been looked for since. |
| The on-stream chat after the badge fix (section 3) | Checked here only. |
| The wider hiding of stream keys, and tidying a pasted key (section 7) | Checked here only. |
| The rules that let the AI play along (section 8) | Checked here only. |
| Hearing you | Only "Everything you say", with a headset, was tried. Answering to its name, push-to-talk, and speakers in place of headphones were not. |
| The installer's offer to download Python 3.12; a PC without an NVIDIA card | Not tried. |
| Super Chats and memberships from the real YouTube; gifted subs and hosts from the real Kick | Not seen. They work the same way as the others in the checks. |
| The AI's own words moving its avatar (step 66) | Seen working once. The word lists are a first guess and want tuning. |
| A second PC | Nobody but the owner has installed PostHawk. |
| A comparison of the code with other programs' code (section 12) | Not run. `PROVENANCE.md` says what was checked in its place, and what cannot be proven. |

docs/BUILD_LOG.md, "Still to check on the PC", has the full list, step by step.

---

## 15. What PostHawk does not do

Said plainly, so nobody finds out on stream.

- **It does not follow your moderators.** A message that a moderator deletes, or a viewer who is banned, is
  not taken out of PostHawk's waiting line. YouTube's notices of these are left out, and Twitch's and Kick's
  are not read.
- **Nobody approves a reply before it is said.** What there is: a word filter on the way in and on the way
  out (its list starts empty), the show rules, the promotion check, a safety delay before each sentence if you
  set one (time to press Skip), and STOP EVERYTHING. There is no second model that checks the first one's
  replies.
- **The show rules help. They are not a promise.** What the AI says depends on the model you choose. PostHawk
  was streamed with Gemma 3 12B and with the plain "Instruct" version of Mistral Nemo 12B. Nothing else has
  been tried, and a model made to refuse nothing needs far more care than PostHawk gives it.
- **It reads chat. It never posts.**
- **It remembers the current show only.** Ending the show forgets the conversation.
- **It does not record the stream to a file.**
- **Away from Windows it works offline only** (section 10).
- **It does not see tips that never pass through a platform's chat**, such as a third-party tip page.
- **Twitch chat and Kick chat are read in ways those platforms do not document** (section 2). Either can stop
  working on the day the platform changes something.

---

## 16. What we would tell the next builder

1. **Make the program say where it is.** The frozen helpers, the stream YouTube would not show and the stuck
   checks were all found the same way: by adding a line that says what the program was doing at that moment.
2. **When the logs show nothing, read the code. When the code shows nothing, add a log.**
3. **Keep the wrong guesses in the record.** Four of the notes above have a first guess that was wrong. Each
   is still written down beside the right answer, or beside "not explained".
4. **Test the whole path.** Two halves that each pass their own check can still fail to meet (section 3).
5. **Wait for the thing itself, never for a fixed time.** The checks that waited a set time, or looked at
   once, were the ones that failed on a real PC (section 11).
6. **A check can hold the fault.** One check expected the very behaviour that broke two platforms (section 6).
   When something breaks, read its check as well.
7. **Tune on real logs, and run the old ones again after every change.** The repeat guard and the promotion
   check were both tuned on what was really said on stream, and each change was run over everything collected
   before it.
8. **Nobody needs to see a key** (section 7).
9. **Read back everything you deliver** (section 11).
10. **Look at what is about to be shared, every time** (section 12).
11. **A check that fails once and passes the second time is still telling you something.** The last fault on
    this page was found that way (section 11).

## 17. Known debts in the code (2026-12-01)

A scan of the whole program for tangled, made-up and slow code (step 88 of `docs/BUILD_LOG.md`) found no made-up
code, mended what was small, and left these as they are. They work and their checks pass. They are written
down so that nobody is surprised by them.

1. **The main window is one very large class.** `posthawk/window.py`, the class `Window`: 1,441 lines, 79
   methods, 76 values of its own. It builds nearly every page (Show, Character, Plugins, Internet, Settings, Log,
   Help). Only the Studio page has a file of its own (`posthawk/studio_page.py`). It is the file that is hardest
   to change safely. The way out is the one the Studio page took: one page at a time into its own file, each
   move checked by `tests/test_window.py`. Not done, because nothing a user sees would change.
2. **Three long functions with many branches:** going live (`_go_live` in `plugins/studio/plugin.py`), the
   encoder's loop (`run` in `plugins/studio/encoder_worker.py`) and reading a plugin's manifest (`read_manifest`
   in `posthawk/plugins.py`). Each reads from top to bottom, but each is long.
3. **`posthawk/helper.py` and `posthawk/wall.py` import each other** (one of the two inside a function).
4. ~~The plugin loader changes Python's search path while other threads run~~ **Mended in step 97** (section
   11): it was seen to keep a plugin from starting, so it stopped being a debt and became a fault.
5. **Kick's and Twitch's chat plugins share about 130 lines** (hanging up, the messages already seen, saying
   what happened). The voices' shared lines were moved into one place in step 88; these were not.
6. **Three small functions are used only by the checks:** `is_paused`, `rescale` and the listener's `reset`.

