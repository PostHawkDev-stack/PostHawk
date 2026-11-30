"""PostHawk: the base ("glue") for an offline AI streamer.

This folder is the CORE. It uses only Python's own standard library, so the app
itself is 100% our own code and can be shared under the MIT license.
Everything heavy (an AI model, a voice, vision, a chat connection) is a PLUGIN
that lives in the "plugins" folder next to this one.

Map of the core (docs/HOW_IT_WORKS.md tells the whole story):
    events.py    the one shape every audience message takes
    bus.py       the switchboard that passes messages between parts
    lanes.py     the two waiting lines: priority (donations...) and regular chat
    director.py  decides who gets answered next and paces the show
    context.py   packs a message safely for the brain (viewer text can never change the rules)
    character.py the AI's character card (and reading cards made elsewhere) and today's topic
    textutil.py  cuts replies into sentences and tidies text for speaking
    plugins.py   what a plugin is, and the code that loads and runs plugins
    funnel.py    the ONE door to the internet, with a guard on every other door
    web.py       small web requests through the funnel, for a website's official API
    websocket.py a small WebSocket client (VTube Studio on this computer, or through the funnel)
    settings.py  where your choices are remembered
    activity.py  the plain-language log
    gpu.py       reads how much graphics memory is free (NVIDIA)
    helper.py    runs a plugin's AI model as a separate helper program (in the AI Python)
    app.py       wires all of the above together
    window.py    the window you see (black background, white text)
    widgets.py   the window's buttons, switches and lists
    launch.py    starting up, with plain-language messages if something is missing
"""

APP_NAME = "PostHawk"
VERSION = "0.1.0"
