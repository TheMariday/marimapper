# sACN backend tutorial

sACN is also called E1.31. Pick **sACN** from the **Backend type** dropdown and set:

- **Server**: leave it blank to send to every controller by multicast, or type your controller's IP address or host name
- **LED type**: `RGB` (3 channels) or `RGBW` (4)
- **Total fixture count**: how many LEDs you have. Going over is fine
- **Base universe**: the universe your first LED is in, counting from 1
- **Priority**: 0 to 200. It starts at 100, which most software uses

Press **Connect**, then **Configure**, and your chosen LED should blink white. **Connect** doesn't check that your
controller is there, so the blinking LED is how you know.

## How LEDs are numbered

LED 0 starts at channel 1 of **Base universe**, and the rest follow on with no gaps. An LED is never split across two
universes, so each one holds 170 RGB LEDs or 128 RGBW. Patch your controller to match.

If each output starts in its own universe, skip the numbers in between. For two outputs of 100 RGB LEDs, set **LEDs**
under **Scan control** to `0-99,170-269`, and **Total fixture count** to 270.

## Other software

From the first LED it lights until you press **Disconnect**, Marimapper sends to all of its universes. If other software
is sending to them too, either stop it, or set **Priority** higher than it uses. Controllers that follow priority then
ignore it until you disconnect.

## Something not right?

- **Nothing lights**: if **Server** is blank, try your controller's own address. Multicast only goes out on one of your
  computer's networks, and that might be the wrong one
- **An LED is the wrong color, and part of the next one lights too**: change **LED type**
- **Two LEDs light at once**: two of your outputs are patched to the same channels, or other software is sending with
  the same priority

Marimapper sends sACN over IPv4 only, and doesn't use universe synchronization. This hasn't been tried on a real
controller yet. If you get it working on yours, please let us know!
