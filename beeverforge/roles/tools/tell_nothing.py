"""The way to end a turn nobody spoke in with no message, and in no other turn: a
harness takes no empty answer. Asked to end with no text it wrote "nothing", which was sent."""
from beeverforge.roles.tool import Tool, arguments


def silence(chosen: list) -> Tool:
    return Tool("tell_nothing", "End this turn with no message to the person: what happened "
                "changes nothing for them, or they know it already.", arguments({}),
                lambda _desk: chosen.append(True) or "No message is sent. End here.")
