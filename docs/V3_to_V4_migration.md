# OH GOD WHAT HAVE YOU DONE TO MARIMAPPER??

Hi, don't fret! I've got you boo.

Upgrading from V3 to V4 is easy as pie. Firstly, update Marimapper with

`uv tool upgrade marimapper`

(Or, if you're installing fresh, follow the [install instructions](../README.md#step-0-install).)

The big change that will affect you is that Marimapper no longer stores individual CSVs, but instead uses `.marimapper` files.

Migrate your project by launching Marimapper with:

`marimapper --import-from /path/to/your/csvs`

And you'll be greeted by the welcome screen, which will offer to start a new `.marimapper` project from them.
If the folder doesn't exist or has no `led_map_2d_*.csv` files in it, Marimapper will say so and stop.

![](images/import_from_v3.png)

Then carry on from [Step 2 of the README](../README.md#step-2-connect-your-camera).
