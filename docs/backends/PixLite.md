# Advatek PixLite Mk3 backend tutorial

This backend uses a PixLite Mk3 that supports API v1.9. It lights one pixel at a time through the controller's
test-data mode, so your saved configuration is left as it is.

Configure your pixel outputs in Advatek Assistant first. Then pick **PixLite** from the **Backend type** dropdown and
set **IP address** to your controller's IP address or host name. It starts as `192.168.0.50`.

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

The **Brightness** slider starts at 64 and goes from 1 to 255. Too dim or too bright for the camera? Press
**Disconnect**, move it, and press **Connect** again. It only sets how bright the test pixel is: the controller's saved
intensity settings are left alone.

Use the lowest brightness and exposure that still detect every LED. Reflections on a wall or desk can be detected
as LEDs when the LED itself is hidden.

## Password-protected controllers

Test-data mode uses the controller's administrator account. If yours has a password:

1. Launch Marimapper with the password set, swapping `abx` for yours. From PowerShell on Windows:

   ```powershell
   $env:PIXLITE_PASSWORD="abx"; marimapper.exe
   ```

   Got a `$` or a backtick in your password? Use single quotes instead, as PowerShell changes those inside double ones.

   From a terminal on Mac or Linux:

   ```bash
   PIXLITE_PASSWORD='abx' marimapper
   ```

2. Press **Connect**

If the password is refused, check it's the admin one, not the operator's. Marimapper only reads it as it starts, so
close it and launch it again to change it.

Marimapper asks the controller whether it has a password, and if it does, switches to HTTPS on PixLite's port, 4443.
Using another port? Put the whole address in **IP address**, like `https://192.168.0.50:8443`.

A PixLite's own certificate can't pass the usual HTTPS checks, so Marimapper trusts the one it sees the first time you
connect, and remembers its fingerprint for that address. Make that first connection on a network you trust, as whatever
answers is also sent your password's hash.

If the certificate at that address ever changes, Connect refuses. Find out why it changed first, then delete the line
for that address from `pixlite_fingerprints.txt` and press **Connect** to trust the new one. The message says where the
file is, which is:

- Windows: `%LOCALAPPDATA%\marimapper\pixlite_fingerprints.txt`
- Mac: `~/Library/Application Support/marimapper/pixlite_fingerprints.txt`
- Linux: `~/.local/share/marimapper/pixlite_fingerprints.txt`

The password isn't a setting in the app, so it is never saved in your project.

### Scans are slower with a password

A password means HTTPS, and a PixLite sets up a new secure connection for every request. On an E4-S Mk3 that took about
0.35 seconds each time, against 0.01 without a password. Each LED needs two requests, one on and one off, so expect
around 0.7 seconds more per LED, or 6 minutes more for 500.

In a hurry? Remove the admin password while you scan and put it back afterwards, but only on a network you trust, as
anyone on it could control the PixLite in the meantime.

This backend was written by James Walton of Advatek.
