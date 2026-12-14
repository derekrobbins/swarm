class SwarmError(Exception):
    """An error the operator should see as a message, not a traceback."""


class ConfigError(SwarmError):
    pass


class ModuleError(SwarmError):
    pass


class Stall(Exception):
    """Raised inside a transition: the item is marked stalled with this reason."""
