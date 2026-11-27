![logo.png](docs/images/logo.png)

[![Supported Python Version](https://img.shields.io/badge/python-3.12-blue)]()
[![Windows](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml)
[![Ubuntu](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml)
[![MacOS](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)



### Marimapper can use your webcam to map addressable LEDs to 3D space!

![](docs/images/reconstruct_with_normals_and_strips.png)

Above example data folder can be found under [docs/highbeam_example/](docs/highbeam_example)

> [!CAUTION]
> Exposure control is [not supported on mac](https://github.com/TheMariday/marimapper/issues/51)
>
> Marimapper will tell you when your camera won't take an exposure setting. You can still darken the picture
> in third party tools, or in the software that came with your webcam


## Step 0: Install

If you're on Windows, first install UV with

`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

(The `-ExecutionPolicy ByPass` lets this one command run without changing any of Windows' settings.)

Or if you're using Linux or Mac

`curl -LsSf https://astral.sh/uv/install.sh | sh`

Once UV is installed, install marimapper with

`uv tool install git+https://github.com/TheMariday/marimapper`

If you don't want to use UV, then Marimapper also supports PipX and pip

## Step 1: Start a project

Run `marimapper` from any console. It opens in your web browser.

Everything lives in a **project**: your scans, your settings, and which camera and backend you used.
Start a new one from the welcome screen, or open one you made earlier. Projects save themselves as you go,
and the welcome screen tells you which folder they live in. Opening one picks its camera and backend again,
ready for you to press **Connect**.

Already have some `led_map_2d_*.csv` files from an older version? Run `marimapper --import-from path/to/folder`
and the welcome screen will offer to start a project from them.

> [!TIP]
> Run `marimapper --help` to see every option. There aren't many, everything else is in the browser!

## Step 2: Connect your camera

On the **Capture** tab, pick your webcam from the **Camera** dropdown and press **Connect**.
Plug a camera in and it shows up there by itself.

A webcam starts at `640x480`, which suits most. If yours can do better, change **Width** and **Height** before
connecting. Some USB webcams only reach their bigger sizes with **Format** set to `MJPG`.
If the camera can't give the size you asked for, Connect tells you what it gave instead.

A phone or IP camera works too: choose **Web stream**, type its address, like `http://192.168.1.20:8080/video`,
and press **Connect**. Its size is set in whatever app is doing the streaming.

Point the camera at your LEDs using the preview underneath.

These cameras are known to work:

- HP 4310 (settings may not revert)
- Logitech C920
- Dell Latitude 5521 built-in
- HP Envy x360 built-in

If your camera works, please drop me a line, so I can add it to the list!

> [!IMPORTANT]
> Use the same camera, at the same size, for every scan in a project! All the views are solved through one lens,
> so a second camera will quietly spoil the map.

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
- 🧪 Dummy - lights nothing, for trying Marimapper out without any hardware

If your LED backend isn't supported, you need to write your own, [it's super simple](docs/backends/custom.md)!

## Step 4: Setup your scene

- 🪨 Make sure that your camera is stable and won't move, try mounting it on a tripod if you can
- 💡 Make sure there are no light sources in your cameras view, tape up power leds and notification lights
- ✋ Make sure you can move your camera around without changing the layout of your leds,
even a small nudge can throw off the reconstructor!

## Step 5: Configure

Press **Configure**. This shows you what a scan will see: a **very** dark picture with one of your LEDs blinking.

- **LED** - which LED blinks. Pick one your camera can see
- **Exposure** - the lower the darker. What the numbers mean depends on your camera, it could be `-10` or `1000`, so
  try a number and watch the picture
- **Threshold** - how bright a pixel needs to be to count as an LED, between `0-255`. Raise it if things that
  aren't LEDs get picked up
- **Focus and gain** - folded away, as most webcams don't need them. Focus is held still for the scan, at `0`
  (far, on most webcams): raise it if LEDs close to the camera look blurred, or tick **Autofocus**. Leave
  **Gain** at `0` unless the LEDs are too dim to pick out at any exposure. Webcams differ, and some ignore these

When the blinking LED is the only thing marked, press **Done**. You only need to do this once per project,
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

On the **File** tab, under **Export**. Each file downloads through your browser, starting with your project's name:

- **2D Scans (csv)** - a zip with one `index,u,v` CSV per enabled scan
- **3D Map (csv)** - `led_map_3d.csv`, as `index,x,y,z,xn,yn,zn,error`
- **3D Map (ply)** - the same, as a point cloud
- **PixelBlaze map** - `pixelblaze_map.json`, for pasting into PixelBlaze's mapper tab

If your controller can take a map directly (PixelBlaze can), connect it and press **Upload map**.

# Not working?

Make sure you've read this readme all the way through and do give those error messages a good read too.

They should be able to tell you at least roughly what area is going wrong.

If you want a lot more reading material, run `marimapper -v` to put it into verbose mode.
This will tell you pretty much everything marimapper is doing under the hood.
Also good if you're just curious as to why *x* is taking so long!

`marimapper --version` will tell you which version you're on, handy for bug reports.

# Feedback

I would really love to hear what you think and if you have any bugs or improvements, please raise them here or drop me a
line on [Telegram](https://t.me/themariday).

You can also raise issues [on this repo's issues page](https://github.com/TheMariday/marimapper/issues)

If you implement a backend that you think others might use,
please raise a [pull request](https://github.com/TheMariday/marimapper/pulls)
or just drop me a message on [Telegram](https://t.me/themariday)!

You can find a guide on how to write backends [here](marimapper/backends/backend_writing_guide.md)

# Support

If marimapper has saved you some time and you'd like to say thanks, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/themariday)
or [sponsor me on GitHub](https://github.com/sponsors/TheMariday).

# Licensing

The licensing on this is [GPLv3](LICENSE).

The TLDR is you can do anything you like with this as long as it's open source
