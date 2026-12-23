"""Plugins: add to MuZiqMD or change it (see docs/plugins.md).

package.py   the .muzplugin file: checking, installing, packing (no Qt)
manager.py   installed plugins: on and off, starting and stopping, what they add (no widgets)
api.py       what a plugin's setup(app) gets
host.py      events and timers wherever Qt runs (the window and the terminal player)
gui.py       the window: pages, sources, looks, Settings → Plugins, adding and browsing
catalogue.py the plugin catalogue (index.json on GitHub)"""
