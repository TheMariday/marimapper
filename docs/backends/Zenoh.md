# Zenoh backend tutorial

[Zenoh](https://zenoh.io/) is for when you've written your own LED driver. Marimapper publishes which LED to light, and
your driver subscribes and lights it.

Start your receiver, then pick **Zenoh** from the **Backend type** dropdown and set:

- **Server**: leave it blank to send to every receiver on this network, or type the address of one, like `192.168.1.20`,
  to send to only that. It uses port 7447 unless you add another
- **Key**: the key expression your receiver subscribes to. It starts as `demo/int`

Press **Connect**, then **Configure**, and your chosen LED should blink.

## Writing a receiver

Each message is one LED number, as a 4 byte little-endian signed integer. Light that LED and turn every other one off.
`-1` means turn them all off. Keep showing the last one you got, as nothing's sent until there's a change to make. The
same number can come more than once in a row.

This one prints what it's sent. It needs `pip install eclipse-zenoh`:

```python
import struct

import zenoh


def received(sample):
    (led_id,) = struct.unpack("<i", sample.payload.to_bytes())
    print("all off" if led_id == -1 else f"only LED {led_id} on")


with zenoh.open(zenoh.Config()) as session:
    session.declare_subscriber("demo/int", received)
    input("Press enter to stop\n")
```

## Something not right?

- **Nothing is subscribed**: check your receiver is running, **Key** is the same as the one it uses, and **Server** is
  right if you've set it. If it's blank, your network or a VPN might be blocking discovery, so set it. Receivers listen
  on a random port unless you tell them otherwise, so give yours a fixed one with Zenoh's `listen/endpoints` setting
- **Using a Zenoh router**: set **Server** to the router's address, and have your receiver connect in `client` mode
- **It disconnects during a scan**: your receiver stopped, or dropped off the network
- **A run of LEDs is missed before it disconnects**: it takes 10 seconds to notice a receiver that loses its connection.
  Set Zenoh's `transport/link/tx/lease` on your receiver to make that shorter, like `2000` for 2 seconds
