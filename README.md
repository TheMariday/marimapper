![logo.png](docs/images/logo.png)

[![Windows](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_windows.yml)
[![Ubuntu](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_ubuntu.yml)
[![MacOS](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml/badge.svg)](https://github.com/TheMariday/MariMapper/actions/workflows/test_mac.yml)



### Marimapper uses your webcam or droidcam to map addressable LEDs to 3D space!

> Any type of LED, any camera, any LED layout, any position, any OS. Simples!

![](docs/images/reconstruct_with_normals_and_strips.png)

## Step 0: Install

If you're on Windows, first open a terminal and install UV with

`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

Or if you're using Linux or Mac

`curl -LsSf https://astral.sh/uv/install.sh | sh`

Once UV is installed, install Marimapper with

`uv tool install --python 3.12 git+https://github.com/TheMariday/marimapper`

## Step 1: Start a demo project

To launch Marimapper, open a terminal and type `marimapper`, followed by enter.

The first time you launch it, **Open Glowstick Example** on the welcome screen opens a finished map, no camera or LEDs needed.

Coming back to Marimapper after a while? See the [V3 to V4 migration guide](docs/V3_to_V4_migration.md).

## Step 2: Connect your camera

Now you've had a look around, start a new project: on the **File** tab press **Projects**, then **New Project**.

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

Once you have a camera and backend connected, place the camera in front of your leds and press **Configure**

This window will cause the backend to flash a particular LED. 
Lower the **Exposure** until the scene is dark, then set the **Threshold** so the blinking LED is the only thing marked with a small cross.

If LED 0 isn't in view, you can change it to one that is.

> [!IMPORTANT]
> The entire reconstruction process hinges on the scans being correct, 
> so if your camera is struggling to detect your LED, 
> adjust your scene and settings until it's reliable.

> [!CAUTION]
> Exposure control is [not supported on mac](https://github.com/TheMariday/marimapper/issues/51)
>
> Marimapper will tell you when your camera won't take an exposure setting. You can still darken the picture
> in third party tools, or in the software that came with your webcam

## Step 6: [It's time to thunderize!](https://youtu.be/-5KJiHc3Nuc?t=121)

Type which LEDs to scan into the **LEDs** box, like `0-600`, `0,45,100-200` or any mixture, 
then press **Start Scan**.

This will turn each LED on and off in turn, **do not move the camera or leds during capture!**

Once complete, rotate your leds or move your webcam to a new position, and scan again!

Once you have two or more scans, the 3D map should appear and keeps updating as you scan more.
It will start out looking a bit funky but should resolve as you add more scans.

## Step 7: Export

You can export your project as a CSV of 3D positions, 
zip of 2D detections or 
even upload it straight to your backend if it supports that!

The 3D CSV's columns are `index,x,y,z,xn,yn,zn,error`, and the zip holds one `index,u,v` CSV per enabled scan.

### Lighting desks and visualisers (MVR)

You can export your map as an [MVR](https://gdtf-share.com/) scene, with a GDTF fixture for each LED. Choose them in the **Fixtures** tab:

1. Put your `.gdtf` files in the `fixtures` folder next to your projects folder (hover over **GDTF** to see where it is).
They appear in the dropdown, next to a plain RGB pixel that's always there.
2. Select some LEDs: hold Shift and click one to add it or take it out, hold Shift and drag a box to add everything in it
(including LEDs hidden behind others), or type a range like `0-49,100`.
3. Choose the GDTF, and its DMX mode if it has more than one, and press **Apply**. The LEDs are drawn as that fixture's 3D model.
4. Press **Download MVR** in the **File** tab. LEDs with no fixture are drawn as circles and left out of the file, and you're told how many.

Each fixture faces along its LED's normal, with each map unit taken as 25mm.
They're patched in LED order from universe 1 address 1, never splitting a fixture over two universes.
An LED with no fixture keeps 3 channels free, and one missing from the map keeps as many as the LED before it, so neither shifts the rest.

Keep in mind that the **File** tab will only show you export options for whatever backend you've selected in the **Capture** tab.

# Feedback

I would really love to hear what you think and if you have any bugs or improvements, 
please raise them [on this repo's issues page](https://github.com/TheMariday/marimapper/issues)
or drop me a line on [Telegram](https://t.me/themariday).

# Support & Credits

If Marimapper has saved you some time, and you'd like to say thanks, you can
[buy me a coffee on Ko-fi](https://ko-fi.com/themariday)
or [sponsor me on GitHub](https://github.com/sponsors/TheMariday).

The logo is set in the [Action Jackson](https://www.dafont.com/action-jackson.font) font by [Tom Murphy](http://fonts.tom7.com/)

Thanks to everyone who has contributed to Marimapper:

- [russss](https://github.com/russss)
- [gunicsba](https://github.com/gunicsba)
- [savdb](https://github.com/savdb)
- [TGCFabian](https://github.com/TGCFabian)
- All my beautiful community testers and anyone who's given me feedback <3 

# Licensing

The licensing on this is [GPLv3](LICENSE).

The TLDR:
- You **cannot** distribute without source reference (github.com/themariday/marimapper) 
- You **cannot** distribute with **closed-source changes**

# AI usage

Ugh I hate how I have a section about this. Since 2026, AI has been used in this project.

If you have a PR which contains AI generated content, please be aware I will be asking YOU details about its implementation.

I am still critical about the morality of its training, climate impact and general sloppification of the web.

However, clones of Marimapper are becoming more and more prevalent and the maintainer Mariday has a limited amount of time outside their
day job to work on this fully by hand. 

One thing still stands, the responsibility of ensuring Marimapper's reliability and quality remains with humans, not a chatbot.

If you would like to raise a PR with changes you do not understand, 
then please raise it as a feature request so that it can be implemented in line with the goals of Marimapper.
