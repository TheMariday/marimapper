# Pixelblaze backend tutorial

To use Pixelblaze with Marimapper you first need to upload a pattern file to your controller.

You can do this via the web UI by uploading [this file](https://github.com/TheMariday/marimapper/blob/main/marimapper/backends/pixelblaze/marimapper.epe)
as a new pattern.

Once this is done, pick **Pixelblaze** from the **Backend type** dropdown. Its **Server** starts as `4.3.2.1`,
change it if your Pixelblaze lives somewhere else.

Press **Connect**, then **Configure**, and your chosen LED should blink. Connecting pauses any playlist or shuffle,
so it can't change the pattern mid-scan. Press play on your Pixelblaze to start it again when you're done.

Once you've checked your Pixelblaze setup is talking nicely with Marimapper, you can go ahead and start mapping!

Once you're done, press **Upload Pixelblaze Map** under File → Backend export, while it's still connected.
Or press **Download Pixelblaze Map** there, and paste the file into the Pixelblaze's mapper tab yourself.

Now you've learnt the Pixelblaze specifics, shoo! Back to the main README.md with you!
