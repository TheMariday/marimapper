# Advatek PixLite Mk3 backend tutorial

This backend uses a PixLite Mk3 that supports API v1.9. It lights one pixel at a time through the controller's
test-data mode, so your saved configuration is left as it is.

Configure your pixel outputs in Advatek Assistant first. Then pick **PixLite** from the **Backend type** dropdown and
set **Server** to your controller's IP address or host name. It starts as `192.168.0.50`.

Start with the controller in live mode. Press **Connect**, then **Configure**, and your chosen LED should blink.
Pressing **Disconnect** puts the controller back into live mode. If the connection drops while disconnecting, or
Marimapper is closed without disconnecting, press **Connect** then **Disconnect** to put it back into live mode, or
use Advatek Assistant.

Use a dedicated controller while scanning: test-data mode replaces its live output.

## How LEDs are numbered

Marimapper numbers *logical* LEDs, the way the controller sees them:

- Leading null pixels on each output are skipped
- Each group counts as one LED, including a short group at the end of a string
- LED 0 is the first logical LED on the first output that has any. The numbers carry on in port order, skipping
  outputs that are empty or all null pixels

An A4 has 4 outputs in normal mode or 8 in expanded mode. An E16 has 16 or 32. The controller applies null pixels,
grouping, zigzag and reverse mapping itself (section 7.1 of the PixLite Mk3 Management Guide V20260618).
Physical testing of outputs with null pixels and grouping is still pending.

Marimapper can't tell how many pixels are actually connected, only how many are configured. Set the scan range to
the LEDs you have, and scan one output at a time if that's easier to check.

## Brightness

The **Brightness** slider starts at 255, its brightest. Too bright for the camera? Press **Disconnect**, slide it down, as
low as 1, and press **Connect** again. It only sets how bright the test pixel is: the controller's saved intensity
settings are left alone.

Use the lowest brightness and exposure that still detect every LED. Reflections on a wall or desk can be detected
as LEDs when the LED itself is hidden.

## Password-protected controllers

Test-data mode uses the controller's administrator account. For a password-protected one, set the
`PIXLITE_PASSWORD` environment variable before starting Marimapper, and put the full HTTPS URL in **Server**, like
`https://192.168.0.50:4443` (PixLite uses port 4443). The controller's certificate must be trusted; you can point
`REQUESTS_CA_BUNDLE` at a CA bundle for it.

The password isn't a setting in the app, so it is never saved in your project.

This backend was written by James Walton of Advatek.
