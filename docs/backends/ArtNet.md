# Art-Net backend tutorial

Art-Net is a way of sending lighting data over a network, and lots of LED controllers understand it. Set your controller
up to receive Art-Net first, using its own app or web page.

Then pick **ArtNet** from the **Backend type** dropdown and fill in:

- **Server**: your controller's IP address or host name. It starts as `255.255.255.255`, which sends to every device on
  your network. That's handy for a quick test, but the controller's own address is kinder to everything else on there
- **Broadcast**: leave this off, unless **Server** is a broadcast address that doesn't end in `.255`
- **LED type**: `RGB` or `RGBW`
- **Total fixture count**: how many LEDs you have. It's fine to go a bit over
- **Base universe**: the universe your first LED is in, usually 0

Press **Connect**, then **Configure**, and your chosen LED should blink white.

Connecting can't tell whether your controller is there, as Art-Net never answers back. The blinking LED is how you know.

## Universes, in small words

Art-Net sends boxes of numbers. Each box is called a *universe*, and holds 512 numbers called *channels*. Each channel
is how bright one color is, from 0 to 255.

An RGB LED uses 3 channels, so the first box looks like this:

```text
Universe 0
 1  2  3 | 4  5  6 | 7  8  9 | ...
 R  G  B | R  G  B | R  G  B | ...
  LED 0  |  LED 1  |  LED 2  | ...
```

When a box is full, the next LED starts a new one:

| LED type | Channels for each LED | LEDs in a universe | LED 0 to the end of universe 0 | First LED in universe 1 |
|----------|-----------------------|--------------------|--------------------------------|-------------------------|
| RGB      | 3                     | 170                | 0 to 169                       | 170                     |
| RGBW     | 4                     | 128                | 0 to 127                       | 128                     |

## Setting up your controller

Marimapper expects your LEDs to follow on from each other, with no gaps:

- The first LED starts at channel 1 of your **Base universe**
- Each output starts where the last one ended
- No LED is split across two universes. If your controller has a setting for that, turn it off

Say you have two outputs of 100 RGB LEDs. The first starts at universe 0, channel 1. The second starts at universe 0,
channel 301, and carries on into universe 1 after its 70th LED. Marimapper calls them LEDs 0 to 99 and 100 to 199.

If two outputs share the same channels, two LEDs light at once and your map will come out wrong.

Does each of your outputs start in a universe of its own? That works too: just skip the LED numbers that aren't there.
With 100 RGB LEDs on each, the second output starts at LED 170, so set **LEDs** under **Scan control** to
`0-99,170-269`, and **Total fixture count** to 270.

Some controllers count universes from 1 rather than 0. If yours does, take 1 off for **Base universe**.

## While you're connected

From the first LED it lights until you press **Disconnect**, Marimapper sends every universe up to 40 times a second,
even when nothing is changing. Controllers expect that, and some go dark without it. It also keeps your other LEDs off.

So stop any other lighting software first, or the two will fight over your LEDs, and press **Disconnect** when you want
it back.

## Something not right?

- **Nothing lights**: check **Server** and **Base universe**, and that your controller is set to receive Art-Net
- **An LED is the wrong color, and part of the next one lights too**: change **LED type**
- **Two LEDs light at once**: two of your outputs share the same channels. See
  [Setting up your controller](#setting-up-your-controller)
- **LEDs past a certain number don't light**: raise **Total fixture count**, and check your controller is listening to
  enough universes
- **The LEDs flicker**: something else is probably sending to them as well
- **The scan says something is lit when nothing should be**: look for other lights in view, or other lighting software
  still running

Changed a setting? Press **Disconnect**, then **Connect** again.

This has been tried on an Advatek PixLite E4-S Mk3. If you get it working on something else, please let us know!
