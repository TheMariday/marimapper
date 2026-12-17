import json
import struct
import time

import zenoh

# where a Zenoh router listens unless told otherwise
DEFAULT_PORT = 7447
# finding a receiver takes a moment, more so if it has addresses that can't be reached
FIND_SECONDS = 10.0
# an LED id no receiver has: every LED out
NO_LED = -1


def endpoint(server: str) -> str:
    """A Zenoh endpoint, from a host, a host:port, or one typed in full."""
    if "/" in server:
        return server
    if server.count(":") > 1 and "]:" not in server:  # IPv6, without a port
        return f"tcp/[{server.strip('[]')}]:{DEFAULT_PORT}"
    return f"tcp/{server}" if ":" in server else f"tcp/{server}:{DEFAULT_PORT}"


def open_session(server: str) -> zenoh.Session:
    """Connected to whatever is on this network, or only to server if it's given."""
    config = zenoh.Config()
    if not server:
        return zenoh.open(config)
    try:
        config.insert_json5("connect/endpoints", json.dumps([endpoint(server)]))
        # or any other receiver found, or that it knows of, is sent every LED too
        config.insert_json5("scouting/multicast/enabled", "false")
        config.insert_json5("scouting/gossip/enabled", "false")
        return zenoh.open(config)
    except zenoh.ZError:
        raise RuntimeError(
            f"Zenoh backend failed to start as Server is {server}, "
            "which is not an address"
        ) from None


class Backend:
    """Publishes the LED to light as a little-endian int32, or -1 for none.

    The receiver lights that LED and turns every other one off.

    https://zenoh.io/
    """

    # saved in projects: never rename it
    name = "Zenoh"
    settings = [
        (
            "server",
            "Server",
            "",
            "Leave blank to find your receiver on this network, or type its address "
            "to send to only that one.",
        ),
        ("key", "Key", "demo/int", "The key expression your receiver subscribes to."),
    ]

    def __init__(self, server: str, key: str):
        server, key = server.strip(), key.strip()
        try:
            zenoh.KeyExpr(key)
        except zenoh.ZError:
            raise RuntimeError(
                f"Zenoh backend failed to start as {key!r} is not a Zenoh key"
            ) from None

        self.key = key
        self.where = f"at {server}" if server else "on this network"
        self.session = open_session(server)
        try:
            self.publisher = self.session.declare_publisher(
                key,
                # a dropped message would be an LED never lit, or never put out
                congestion_control=zenoh.CongestionControl.BLOCK,
                express=True,  # sent now, not held back to batch with others
            )
            self.find_receiver()
        except Exception:
            self.session.close()
            raise

    def has_receiver(self) -> bool:
        return self.publisher.matching_status.matching

    def find_receiver(self) -> None:
        """Wait for one: anything published before it's found is lost."""
        deadline = time.monotonic() + FIND_SECONDS
        while not self.has_receiver():
            if time.monotonic() > deadline:
                raise ConnectionError(
                    f"Nothing {self.where} is subscribed to {self.key}. "
                    "Is your receiver running?"
                )
            time.sleep(0.05)

    def light(self, led_id: int | None) -> None:
        # publishing to nobody isn't an error to Zenoh
        if not self.has_receiver():
            raise ConnectionError(f"Nothing is subscribed to {self.key} any more")
        self.publisher.put(struct.pack("<i", NO_LED if led_id is None else led_id))

    def close(self) -> None:
        self.session.close()
