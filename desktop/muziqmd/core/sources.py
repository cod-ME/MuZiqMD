"""Songs that come from somewhere a plugin knows about (a streaming service, a server…) carry a
"plugin:<plugin>/<source>/<song>" address. Just before one plays, the plugin is asked where the music
actually is (an http(s) address or a file), here: the plugin host registers itself in RESOLVERS."""
RESOLVERS = {}      # scheme ("plugin") -> fn(address) -> an http(s) address or a file path


def needs_resolving(src):
    return isinstance(src, str) and src.startswith("plugin:")


def resolve(src):
    """Where to play src from. Raises ValueError (in words) when it can't be played now."""
    if not needs_resolving(src):
        return src
    fn = RESOLVERS.get("plugin")
    if fn is None:
        raise ValueError("this song comes from a plugin that isn't running")
    return fn(src)
