![logo.png](docs/images/logo.png)

[![Windows](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml)
[![Ubuntu](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml)
[![MacOS](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml)



### Marimapper can use your webcam or droidcam to map addressable LEDs to 3D space!

> [!NOTE]
> Now with a shiny new ui!

![](docs/images/reconstruct_with_normals_and_strips.png)

The project above is [docs/highbeam_example/highbeam.marimapper](docs/examples/highbeam.marimapper).
To open it, start Marimapper with `marimapper --projects path/to/highbeam_example` and pick it under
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

Once UV is installed, install Marimapper with

`uv tool install git+https://github.com/TheMariday/marimapper`

## Step 1: Start a new project

To launch Marimapper, open a terminal and type `marimapper`, followed by enter.

Start a new project from the welcome screen, or pick one you made earlier under **Load previous project**.

Want to look around first? **Open Glowstick Example** opens a finished map, no camera or LEDs needed.

> [!NOTE]
> Your project is saved automatically

Coming back to marimapper after a while? from V3? See the [V3 to V4 migration guide](docs/V3_to_V4_migration.md).

## Step 2: Connect your camera

On the **Capture** tab, pick your webcam from the **Camera** dropdown and press **Connect**.

A phone or IP camera works too: choose **Web stream**, type its address, like `http://192.168.1.20:8080/video`,
and press **Connect**. 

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
> Otherwise reconstruction will either fail or degrade slowly. It's a nasty way to go!

## Step 3: Choose your backend

For Marimapper to communicate with your leds, it requires a backend.

Pick yours from the **Backend type** dropdown, fill in its settings (like its IP address), and press **Connect**.
The settings are saved with your project, so you only type them once.

Please see below for the specifics of each backend:

- 🟢 [FadeCandy](docs/backends/FadeCandy.md) - Tested
- 🟢 [FCMega](docs/backends/FCMEGA.md) - Tested
- 🟠 [WLED](docs/backends/WLED.md) - Community tested
- 🟠 [Pixelblaze](docs/backends/PixelBlaze.md) - Community tested
- 🔴 [ArtNet](docs/backends/ArtNet.md) - Experimental

If your LED backend isn't supported, you need to write your own, [it's super simple](docs/backends/custom.md)!

## Step 4: Setup your scene

There are two things that are critical for getting a good scan: Scene setup and camera placement. Here are some tips!
 
- 🪨 Make sure that your camera is stable and won't move, try mounting it on a tripod if you can
- 💡 Make sure there are no light sources in your camera's view, tape up power leds and notification lights
- ✋ Make sure you can move your camera around without changing the layout of your leds
- ⛰️ When placing your camera:
  - Try and fit as many LEDs into the cameras view as possible
  - Make sure the angle the leds are viewed at changes between scans (20° is usually a good sweet-spot)

## Step 5: Configure

Once you have a camera and backend connected, place the camera infront of your leds and press **Configure**

This window will cause the backend to flash a particular LED, 
adjust the camera settings until the scene is dark and the LED is detected when it's on by a small cross.

If LED 0 isn't in view, you can change it to one that is.

> [!IMPORTANT]
> The entire reconstruction process hinges on the scans being correct, 
> so if your camera is struggling to detect your LED, 
> adjust your scene and settings until it's reliable,

## Step 6: [It's time to thunderize!](https://youtu.be/-5KJiHc3Nuc?t=121)

Type which LEDs to scan into the **LEDs** box, like `0-600`, `0,45,100-200` or any mixture, 
then press **Start Scan**.

This will turn each LED on and off in turn, **do not move the camera or leds during capture!**

Once complete, rotate your leds or move your webcam to a new position, and scan again!

Once you have two or more scans, the 3D map should appear and keeps updating as you scan more.
It will start out looking a bit funky but should resolve as you add more scans.

## Step 7: Export

On the **File** tab, under **Export**. Each file downloads through your browser, named after your project,
so a project called `ceiling` gives `ceiling_led_map_3d.csv`:

- **Download 2D Scans** - `<project>_led_maps_2d.zip`, with one `index,u,v` CSV per enabled scan
- **Download 3D Map** - `<project>_led_map_3d.csv`, as `index,x,y,z,xn,yn,zn,error`

Under **Backend export** is whatever the backend you picked on the **Capture** tab can do with your map, its buttons named after it.
A greyed-out button says why in brackets, like **Upload Pixelblaze Map (not connected)**, or **(not supported)** for a backend
that can't do anything with a map. For Pixelblaze:

- **Download Pixelblaze Map** - `<project>_pixelblaze_map.json`, for pasting into Pixelblaze's mapper tab
- **Upload Pixelblaze Map** - sends the map straight to your Pixelblaze. Make sure it's connected on the **Capture** tab first

# Not working?

Make sure you've read this readme all the way through and do give those error messages a good read too.

They should be able to tell you at least roughly what area is going wrong.

If you want a lot more reading material, run `marimapper -v` to put it into verbose mode.
This will tell you pretty much everything Marimapper is doing under the hood.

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

If Marimapper has saved you some time, and you'd like to say thanks, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/themariday)
or [sponsor me on GitHub](https://github.com/sponsors/TheMariday).

# Licensing

The licensing on this is [GPLv3](LICENSE).

The TLDR:
- You **cannot** distribute without source reference (github.com/themariday/marimapper) 
- You **cannot** distribute with **closed-source changes**
