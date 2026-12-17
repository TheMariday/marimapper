# WLED backend tutorial

WLED should work pretty much out of the box. Pick **WLED** from the **Backend type** dropdown and set **Server** to
your controller's IP address or its name, like `wled.local`. It starts as `4.3.2.1`.

Is your object lit by several WLED controllers? Put all of them in **Server**, split by commas, in the order their
LEDs follow each other: `wled-front.local, wled-back.local`. They are mapped as one strip: if the first drives 600 LEDs,
LED 600 is the first LED of the second controller.

Connecting makes segment 0 cover the whole strip, removes segment 1 and turns every LED off, on every controller. That is WLED's live
state only: rebooting it, or loading a preset, puts your segments back.

Press **Connect**, then **Configure**, and your chosen LED should blink.

Once you've checked your WLED setup is talking nicely with Marimapper, you can go ahead and start mapping!

More info about WLED can be found [here](https://kno.wled.ge/)

Phew, that was a short tutorial. Treat yourself to a biscuit for all your hard work!
