![logo.png](docs/images/logo.png)

[![Windows](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml)
[![Ubuntu](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml)
[![MacOS](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml)



### Marimapper can use your webcam or droidcam to map addressable LEDs to 3D space!

> [!NOTE]
> Now with a shiny new ui!

![](docs/images/reconstruct_with_normals_and_strips.png)

The project above is [docs/highbeam_example/highbeam.marimapper](docs/highbeam_example/highbeam.marimapper).
To open it, start marimapper with `marimapper --projects path/to/highbeam_example` and pick it under
**Load previous project**.

> [!CAUTION]
> Exposure control is [not supported on mac](https://github.com/TheMariday/marimapper/issues/51)
>
> Marimapper will tell you when your camera won't take an exposure setting. You can still darken the picture
> in third party tools, or in the software that came with your webcam


## Step 0: Install

If you're on Windows, first open a terminal and install UV with

`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

Or if you're using Linux or Mac

`curl -LsSf https://astral.sh/uv/install.sh | sh`

Once UV is installed, install marimapper with

`uv tool install git+https://github.com/TheMariday/marimapper`

## Step 1: Start a new project

To launch Marimapper, open a terminal and type `marimapper`, followed by enter. It opens in your web browser.

Start a new project from the welcome screen, or pick one you made earlier under **Load previous project**.
The welcome screen also shows which folder your projects are kept in.

> [!NOTE]
> Your project is saved automatically

Coming from V3, with a folder of `led_map_2d_*.csv` files? See the [V3 to V4 migration guide](docs/V3_to_V4_migration.md).

## Step 2: Connect your camera

On the **Capture** tab, pick your webcam from the **Camera** dropdown and press **Connect**.

A phone or IP camera works too: choose **Web stream**, type its address, like `http://192.168.1.20:8080/video`,
and press **Connect**. 

Point the camera at your LEDs using the preview underneath.

Marimapper produces much better results when the camera's exposure is controllable, this is set in the Configure step.
However, it's dependent on the camera having exposure control.

Here is a list of cameras that have been tested that support exposure control

- Logitech C920 < Mariday's personal favourite
- HP 4310 (settings may not revert)
- Dell Latitude 5521 built-in
- HP Envy x360 built-in

If your camera works, please drop me a line, so I can add it to the list!

> [!IMPORTANT]
> You must use the same camera with the same settings for every scan in the project.
> Otherwise reconstruction will either fail or degrade slowly.

## Step 3: Choose your backend

For Marimapper to communicate with your leds, it requires a backend.

Pick yours from the **Backend Type** dropdown, fill in its settings (like its IP address), and press **Connect**.
The settings are saved with your project, so you only type them once.

Please see below for the specifics of each backend:

- 🟢 [FadeCandy](docs/backends/FadeCandy.md) - Tested
- 🟢 [FCMega](docs/backends/FCMEGA.md) - Tested
- 🟠 [WLED](docs/backends/WLED.md) - Community tested
- 🟠 [PixelBlaze](docs/backends/PixelBlaze.md) - Community tested
- 🔴 [ArtNet](docs/backends/ArtNet.md) - Experimental

If your LED backend isn't supported, you need to write your own, [it's super simple](docs/backends/custom.md)!

## Step 4: Setup your scene

- 🪨 Make sure that your camera is stable and won't move, try mounting it on a tripod if you can
- 💡 Make sure there are no light sources in your camera's view, tape up power leds and notification lights
- ✋ Make sure you can move your camera around without changing the layout of your leds,
even a small nudge can throw off the reconstructor!

## Step 5: Configure

Press **Configure**. This shows you what a scan will see: a **very** dark picture with one of your LEDs blinking.

- **LED** - which LED blinks. Pick one your camera can see
- **Exposure (ms)** - how long the camera looks for each frame, in milliseconds: the lower the darker. It starts at
  what your camera was already using, which is far too bright for a scan; around `1` suits a dim room. Windows
  cameras only take halvings (`2`, `1`, `0.5`, `0.25`...), so it goes to the nearest
- **Threshold** - how bright a pixel needs to be to count as an LED, between `0-255`. Raise it if things that
  aren't LEDs get picked up
- **Focus and gain** - folded away, as most webcams don't need them. Focus is held still for the scan, at `0`
  (far, on most webcams): raise it if LEDs close to the camera look blurred, or tick **Autofocus**. Leave
  **Gain** at `0` unless the LEDs are too dim to pick out at any exposure. Webcams differ, and some ignore these

When the blinking LED is the only thing marked, press **Done**. You only need to do this once per project.
**Cancel** puts everything back the way it was.

## Step 6: [It's time to thunderize!](https://youtu.be/-5KJiHc3Nuc?t=121)

Type which LEDs to scan into the **LEDs** box, like `0-600`, `0,45,100-200` or any mixture, then press **Start Scan**.

This will turn each LED on and off in turn, **do not move the camera or leds during capture!**

The strip underneath fills in as it goes: green for found, grey for missed, and the LED lit right now in white. **Stop Scan** stops after the LED
it's on, and asks whether to keep what it found.

With **Movement tolerance** on, the first LED is lit again at the end. If it has moved more than the level
you picked (Strict 0.5%, Normal 1%, Loose 2% or Very loose 4% of the picture's width), you'll be told how far
and asked whether to keep the scan anyway. If a camera that stayed put is said to have moved, loosen it.

Now rotate your leds or move your webcam to a new position, and scan again.

> [!TIP]
> As long as some of your leds are mostly in view, you can move your webcam to wherever you like!
> Try and get at least 3 views between 6° - 20° apart

Once you have two scans, the 3D map appears and keeps updating as you scan more.
If it doesn't look quite right, add some more scans!

### The Scans tab

Every scan gets a row, named after when you started it, with the strip it was scanned with and whether
it made it into the map. **Disable** leaves a scan out of the map (**Enable** puts it back), and **Delete**
removes it. Deleting can't be undone!

### The Reconstruction tab

- **Auto-reconstruct** - rebuild the map whenever something changes. Turn it off on big projects and press
  **Reconstruct now** when you're ready
- **Delay (s)** - how long to wait between updates while scanning, to give a slow machine some room
- **Max gap fill** and **Max spacing error** - how missing LEDs are filled in between found ones. `-1` is no limit
- **Lens distortion** - how much lens bending to correct for: None (the default), Low, Medium or High. Start
  with None and go up only if straight runs of LEDs come out curved: each step needs more LEDs, and too few
  makes the map worse or leaves cameras unplaced. These are colmap's `SIMPLE_PINHOLE`, `SIMPLE_RADIAL`,
  `OPENCV` and `FULL_OPENCV` camera models
- **Orientation** - drag the handle in the 3D view to turn the map the right way up. Exports come out the way
  it's turned. **Reset transform** puts it back

### Looking at the map

- Drag to rotate, scroll to zoom, right-drag to pan
- LEDs are joined by lines along the strip, with their normals. Green ones were reconstructed, blue ones
  were filled in between their neighbours or merged
- Each camera shows what it saw as dots, with the scan's name: green where the LED made the map, yellow
  where only this camera saw it, red where other cameras saw it too but it still wasn't placed
- Placed cameras are white. Scans that haven't been placed yet wait along one edge of the grid: yellow if
  they share too few LEDs with the others, red if they share enough but still couldn't be placed.
  Disabled scans wait, grey, along another edge
- The **Statistics** strip on the Reconstruction tab shows every LED in the same colours

## Step 7: Take your map with you

On the **File** tab, under **Export**. Each file downloads through your browser, named after your project,
so a project called `ceiling` gives `ceiling_led_map_3d.csv`:

- **2D Scans (csv)** - `<project>_led_maps_2d.zip`, with one `index,u,v` CSV per enabled scan
- **3D Map (csv)** - `<project>_led_map_3d.csv`, as `index,x,y,z,xn,yn,zn,error`
- **PixelBlaze map** - `<project>_pixelblaze_map.json`, for pasting into PixelBlaze's mapper tab

If your controller can take a map directly (PixelBlaze can), connect it and press **Upload map**.

# Not working?

Make sure you've read this readme all the way through and do give those error messages a good read too.

They should be able to tell you at least roughly what area is going wrong.

If you want a lot more reading material, run `marimapper -v` to put it into verbose mode.
This will tell you pretty much everything marimapper is doing under the hood.

# FAQ
- [Why isn't multi-camera supported?](https://github.com/TheMariday/marimapper/discussions/96)


# AI usage

Ugh I hate how I have a section about this. Since 2026, AI has been used in this project.

If you have a PR which contains AI generated content, please be aware I will be asking YOU details about its implementation.

I am still critical about the morality of its training, climate impact and general sloppification of the web.

However, clones of Marimapper are becoming more and more prevalent and the maintainer Mariday has a limited amount of time outside their
day job to work on this fully by hand. 

One thing still stands, the responsibility of ensuring Marimapper's reliability and quality remains with the maintainer, not a chatbot.

If you would like to raise a PR with changes you do not understand, 
then please raise it as a feature request so that it can be implemented inline with the goals of Marimapper.

# Feedback

I would really love to hear what you think and if you have any bugs or improvements, please raise them here or drop me a
line on [Telegram](https://t.me/themariday).

You can also raise issues [on this repo's issues page](https://github.com/TheMariday/marimapper/issues)

If you implement a backend that you think others might use,
please raise a [pull request](https://github.com/TheMariday/marimapper/pulls)
or just drop me a message on [Telegram](https://t.me/themariday)!

You can find a guide on how to write backends [here](marimapper/backends/backend_writing_guide.md)

# Support

If marimapper has saved you some time, and you'd like to say thanks, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/themariday)
or [sponsor me on GitHub](https://github.com/sponsors/TheMariday).

# Licensing

The licensing on this is [GPLv3](LICENSE).

The TLDR:
- You **cannot** distribute without source reference (github.com/themariday/marimapper) 
- You **cannot** distribute with **closed-source changes**
