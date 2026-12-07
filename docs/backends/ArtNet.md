Hey

Hey you

Know how ArtNet works?

Care to contribute?

I have no idea how it works... That's why it's "experimental"

All I know is that it has something todo with art

And quite a lot todo with nets

Oh, and that picking **ArtNet** from the **Backend type** dropdown gives you these:

| Setting              | Default           | What it does                                                  |
|----------------------|-------------------|---------------------------------------------------------------|
| Fixtures             | `160`             | How many fixtures to scan, one fixture per LED                |
| Base universe        | `0`               | The universe your first fixture is on, the rest follow on     |
| Channels per fixture | `4`               | How many channels each fixture has, all set to full to light it |
| Server               | `255.255.255.255` | Where the packets go                                          |
| Broadcast            | off               | Sends to a broadcast address. An address ending in `.255`, like the default, is sent as one anyway |

Your fixtures need to be on universes one after the other, with no gaps, and none split across two:
a universe holds as many whole fixtures as fit in 512 channels, so 170 three-channel fixtures or 128 four-channel ones.

Press **Connect**, then **Configure**, and your chosen LED should blink. If it doesn't, you now know as much as I do
