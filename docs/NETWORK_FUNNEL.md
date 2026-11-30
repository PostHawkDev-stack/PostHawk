# The internet funnel

PostHawk works offline. The funnel is the **one door** between PostHawk and the internet. Around it stands an **outer wall**, kept by Windows itself. This guide explains what both do, how to check them, and, just as important, what they cannot do.

## The promise

Nothing in PostHawk talks to the internet except through the funnel, and the funnel only lets a connection through when **all three** of these are true:

1. **The funnel is open.** It is closed every time PostHawk starts, and STOP EVERYTHING closes it.
2. **The plugin listed that exact destination** (address and port) in its `plugin.json`, with a reason.
3. **You approved that destination** on the Internet page.

And the funnel opens only while the **outer wall** is up: Windows' own firewall blocks every other program PostHawk starts (below, "The outer wall").

Everything else is refused, and every attempt, allowed or refused, is written in plain words to `logs/network.log` and shown on the Internet page.

Six things that come with PostHawk use the internet, all on port 443, encrypted. The three chat plugins:
- **YouTube live chat** reaches `www.googleapis.com`, YouTube's official API. docs/ASSEMBLY_GUIDE.md, "YouTube live chat", says exactly what it sends and receives.
- **Twitch chat** reaches `irc-ws.chat.twitch.tv`, Twitch's chat server. It sends only a visitor name and your channel's name, and receives your chat.
- **Kick chat** reaches `ws-us2.pusher.com`, the chat service Kick uses (run by a company called Pusher), `web.kick.com`, to ask which chat key Kick's own website uses now (Kick changes it now and then), and once `kick.com`, to look up your chatroom number (not needed if you type the number in). It sends only your channel's name, its chatroom number and a made-up visitor ID, and receives your chat. This way of reading Kick chat is not official: docs/ASSEMBLY_GUIDE.md, "Kick chat", explains. On the Internet page the three share one switch, under Kick.

And three more:
- **The Studio's Go live** sends your stream to each platform you switched on: Kick's stream server (`fa723fc1b171.global-contribute.live-video.net`), Twitch's (`ingest.global-contribute.live-video.net`) and YouTube's (`a.rtmps.youtube.com`). Each has its own switch on the Internet page, under its platform.
- **The Edge voice** sends each sentence the AI says to `speech.platform.bing.com`, Microsoft's online voices (below, "Helper programs and the door").
- **The ElevenLabs voice** sends each sentence the AI says, and your ElevenLabs API key, to `api.elevenlabs.io`.

All of them are off at first, and their addresses are listed on the Internet page but not approved until you approve them.

## The Internet page

- **Open the funnel / Close the funnel**: the main switch. Closing it cuts every open connection at once. Opening it checks the outer wall first: while the wall is down, the funnel stays closed and says so.
- **The outer wall**: whether Windows' firewall blocks PostHawk's other programs, with Build the outer wall, Check the wall and Take it down (below).
- **Who may go where**: grouped by platform (Kick, Twitch, YouTube, then Other), with one ON/OFF switch for each thing a plugin does there, like Kick's chat or Kick's stream. A switch approves every address listed under it, each shown with its reason (Kick chat has three). Each address is still approved and logged on its own. Switching it off cuts those connections at once. If only some addresses under a switch are approved, it shows OFF and says so; switching it on approves them all. Approvals are remembered between starts; the main switch is not.
- **Open connections right now**: each connection, how long it has been open, and how many bytes went out and came in.
- **Run the leak test**: tries to get out past the guard in two ways, a direct connection and an address lookup. Both must be blocked, and the result says so.
- **Network log**: the latest lines of `logs/network.log`.

## The guard

A funnel is only useful if nothing can walk around it. So when PostHawk starts, before anything else is loaded, it puts a **guard** on Python's own networking. From then on, any code inside PostHawk, whether a plugin or a library a plugin uses, that tries to do any of these outside the funnel is stopped before anything is sent:

- connect to another computer;
- send data to another computer;
- listen for connections from the network;
- look up an internet address ("what is the address of example.com?");
- look up the name of an address.

Each blocked attempt is logged as "BLOCKED outside the funnel", along with which part of PostHawk tried it.

**This computer itself is allowed.** Connections to this same machine (called "localhost" or "loopback") never leave it, and some of Python's own machinery uses them. That is also how the VTube Studio avatar plugin talks to VTube Studio: both run on your PC, so nothing goes out.

## What the guard cannot do (read this)

Be clear about the limits:

1. **It works inside Python.** If a plugin starts a separate program, that program is not guarded. A video encoder for broadcasting is an example. So is the Windows built-in voice, which starts Windows PowerShell to speak, though it only speaks text and uses no internet. The same goes for a non-Python library that does its own networking.
   - PostHawk's own **helper programs** put the same guard on themselves, and a test checks it. Their native parts (llama.cpp, onnxruntime, espeak-ng, OpenCV) are not Python, so the guard cannot cover them. They only read model files from your computer.
   - The **outer wall** (below) covers the helper programs, native parts included, and FFmpeg: Windows itself blocks them.
2. **A plugin is code running on your computer.** The guard catches mistakes and libraries that quietly "phone home". It is not a cage: a plugin written on purpose to get around it could. Only install plugins you trust, from people you trust, and prefer ones whose code you or someone you trust has read.
3. **It cannot check what an approved connection carries.** Once you approve a destination, the plugin can send whatever it likes there. Approve only destinations whose reason makes sense, and watch the byte counts.

## The outer wall: Windows' own firewall

The funnel lives in PostHawk's main program. The outer wall has Windows itself keep everything else PostHawk starts off the internet, so a library that tries to "phone home" from a helper program, or from FFmpeg, is stopped by Windows even where PostHawk's guard cannot see it.

**What Windows blocks.** Each of these gets a rule in Windows Defender Firewall named "PostHawk outer wall: ...". The rule blocks the program's outgoing connections to every address except this computer itself (PostHawk's parts talk to each other on this computer, so that stays open):
- **The AI Python**, which runs the helper programs: the brain, the Kokoro voice, hearing, vision and the Studio's helpers.
- **FFmpeg**, which the Studio's helpers start for going live and for screen layers (and the Studio's "FFmpeg for NVENC", if you set one). FFmpeg never sends the stream itself: it hands it to PostHawk on this computer, and PostHawk sends it through the funnel.

**PostHawk's own copy of the AI Python.** Windows' firewall tells programs apart by their program file. The `ai_python` folder is an "environment": it borrows the program file of a Python installed elsewhere on your computer, which your other Python programs (and pip) use too. Blocking that file would block all of them. So when you build the wall, PostHawk copies that program file and the few files beside it (`python.exe` and its libraries, about 7 MB) into the `outer_wall` folder inside PostHawk, blocks the copy, and from then on starts its helpers with the copy. Your other Python programs, and `ai_python\Scripts\python -m pip`, are not affected. If that Python is updated, PostHawk notices that its copy is out of date: build the wall again. A Python inside the PostHawk folder needs no copy: it is blocked as it is.

**The funnel opens only while the wall is up.** "Up" means all of these are true:
1. This is Windows.
2. PostHawk's copy of the AI Python is made and up to date.
3. Each program above has its rule: switched on, outgoing, block.
4. Windows' firewall is on for the network this computer is on now.
5. No helper program is still running on a Python that Windows does not block (one started before the wall was built: end the show and start it again).
6. The **wall test** passed: PostHawk's copy of the AI Python, without the guard and without any of its packages, tried to reach a test address that leads nowhere (192.0.2.1, set aside for examples and never used on the internet), and Windows refused it at once.

PostHawk checks all of this when the funnel is about to open. While it is open, PostHawk looks again every 10 seconds (are the programs, the copy and the helpers the same?) and does the whole check every 5 minutes. If the wall goes down, PostHawk closes the funnel and says why on the Internet page and the Log page.

**On the Internet page**, under THE OUTER WALL:
- **Build the outer wall**: makes PostHawk's copy, then asks Windows' permission (the usual "Do you want to allow this app to make changes to your device?", for Python) and adds the rules. Building it again replaces them. **Build it with the show off.** That is on purpose: while the show is on, the helpers are running on PostHawk's copy, and Windows does not let a running program be replaced. PostHawk then says "PostHawk could not make its own copy ... If the show is on, end it and try again" and changes nothing. End the show, build, and start the show again. The same goes after you change an FFmpeg or the AI Python in the Settings: the wall goes down until you build it again, with the show off.
- **Check the wall**: looks at everything again and runs the wall test.
- **Take it down**: closes the funnel, then asks Windows' permission and removes PostHawk's rules.

The rules stay between starts, so you build the wall once. The page lists each program the wall blocks, which plugins use it, and how it stands. An FFmpeg outside the PostHawk folder is blocked for your other programs too, and the page says so.

**What it changes in Windows, exactly.** `tools/outer_wall.py` is the only part of PostHawk that runs with Windows' permission. It uses netsh, Windows' own tool for firewall rules, and does only two kinds of thing: it removes rules whose names start with "PostHawk outer wall: ", and it adds such rules, each blocking one program's outgoing connections. It never adds a rule that allows anything, and it never touches any other rule. What it did goes into `logs/outer_wall.log`. To see the rules yourself: Windows Defender Firewall with Advanced Security, then Outbound Rules.

**What the wall does not cover (read this):**
- **PostHawk's main program.** It holds the funnel, so it must reach the sites you approved, and a firewall rule cannot tell approved sites apart by name (streaming sites use many addresses that change). There, the funnel and the guard do the work. The main program uses only Python's own standard library.
- **Programs that belong to Windows or to a driver**, which PostHawk asks for small jobs: Windows PowerShell (the Windows voice speaks through it, and the wall check reads the firewall's rules with it) and NVIDIA's nvidia-smi (the list of graphics cards). They are shared with the rest of your computer, so PostHawk does not block them. None of them uses the internet for these jobs.
- **Address lookups.** Windows looks up internet addresses in a service of its own, not inside the program that asks, so a blocked program may still learn an address, though it cannot connect to it. *(Inferred from how Windows works.)* PostHawk's own Python code cannot even look one up, because of the guard.
- **Another security program.** Some antivirus programs take over from Windows' firewall. Then Windows' rules may do nothing, the wall test fails, and the funnel stays closed.
- **Plugins from other people** that start a program PostHawk does not know about. The wall covers the programs that plugins name in their "ai_python" and "ffmpeg" settings (docs/PLUGIN_GUIDE.md).
- **Other systems.** The wall is made of Windows' firewall rules, so on a computer that is not running Windows the funnel stays closed.

## Helper programs and the door

Helper programs (the brain, the voices, hearing, vision and the Studio's helpers) run in the AI Python, behind the outer wall and with the guard on, so none of them can reach the internet. One plugin needs to: the **Edge voice**, whose package (edge-tts) speaks through Microsoft's servers. For that, a plugin can open a **door** (`posthawk/door.py`, `self.internet_door()` in docs/PLUGIN_GUIDE.md):
- The door is a small proxy that listens on this computer only (127.0.0.1), and the helper is given its address as its "proxy". The outer wall lets the helper reach this computer, so it gets as far as the door and no further.
- The door lets a connection out only through the funnel, under the plugin's own name: only to an address listed in that plugin's plugin.json, only after you switched it on on the Internet page, only while the funnel is open. Anything else gets "refused" with the reason, in `logs/network.log` like any other refusal.
- Every connection through it shows under **Open connections right now**, and its OPENED and CLOSED lines (with bytes) are in the network log. Closing the funnel, or switching the plugin's address off, cuts it at once.
- It needs a key that only that helper is given, so other programs on this computer cannot use it, and it closes when the plugin stops.
- It only carries encrypted connections (CONNECT): it sees where they go and how many bytes, never what is inside.

## Quick answers

- **Does PostHawk send anything anywhere right now?** Not unless you switched on a chat plugin (YouTube, Twitch or Kick), a platform's Stream, or the Edge or ElevenLabs voice, approved its address, built the outer wall and opened the funnel. The funnel starts closed, and the network log would show any attempt.
- **Why will the funnel not open?** The outer wall is down. The Internet page says why, under THE OUTER WALL. Usually: press Build the outer wall (once), and if the show was already on, end it and start it again.
- **What is the outer_wall folder?** PostHawk's own copy of the AI Python's program file, the one Windows blocks. It is made on your PC and kept out of the shared release. If you delete it, the wall is down until you build it again.
- **How do I remove the wall completely?** Internet page: Take it down. Then delete the outer_wall folder. PostHawk's helpers then run on the AI Python as before, and the funnel stays closed.
- **What is the number after the address, like "port 443" (or ":443" in the network log)?** The port: which door on that computer the connection goes to. 443 is the usual door for secure (https) websites, so `www.googleapis.com` port 443 is exactly YouTube's API.
- **Where is my YouTube API key?** With the stream keys, in `data/secrets.json`. The funnel's log shows the address and port of each connection, never what is sent, so the key never appears there.
- **Where are my stream keys?** In `data/secrets.json` on your computer. They are never logged, never shown, and left out of the shared release.
- **How do I know the guard is working?** Internet page, "Run the leak test". "Run the tests.bat" checks it too.
- **How do I know the outer wall is working?** Internet page, "Check the wall": it runs the wall test for real.
