# Art-Net backend tutorial

Pick **ArtNet** from the **Backend type** dropdown and set:

- **Server**: your controller's IP address or host name. It starts as `255.255.255.255`, which broadcasts to your whole
  network
- **LED type**: `RGB` (3 channels) or `RGBW` (4)
- **Total fixture count**: how many LEDs you have. Going over is fine
- **Base universe**: the universe your first LED is in, counting from 0

Press **Connect**, then **Configure**, and your chosen LED should blink white. **Connect** doesn't check that your
controller is there, so the blinking LED is how you know.

## How LEDs are numbered

LED 0 starts at channel 1 of **Base universe**, and the rest follow on with no gaps. An LED is never split across two
universes, so each one holds 170 RGB LEDs or 128 RGBW. Patch your controller to match.

If each output starts in its own universe, skip the numbers in between. For two outputs of 100 RGB LEDs, set **LEDs**
under **Scan control** to `0-99,170-269`, and **Total fixture count** to 270.

## Other software

From the first LED it lights until you press **Disconnect**, Marimapper sends to all of its universes, 30 to 40 times a
second, each time followed by an ArtSync. Stop any other software that's sending to them first.

## Something not right?

- **Nothing lights**: if you're broadcasting, try your controller's own address
- **An LED is the wrong color, and part of the next one lights too**: change **LED type**
- **Two LEDs light at once**: two of your outputs are patched to the same channels, or other software is sending too
