# OH GOD WHAT HAVE YOU DONE TO MARIMAPPER??

Hi, don't fret! I've got you boo.

Upgrading from V3 to V4 is easy as pie. Firstly, update Marimapper with

`uv tool upgrade marimapper`

(Or, if you're installing fresh, follow the [install instructions](../README.md#step-0-install).)

The big change that will affect you is that Marimapper no longer stores individual CSVs, but instead uses `.marimapper` files.

Migrate your project by launching Marimapper by pointing marimapper to wherever your stored your scan's CSV's using the below command:

`marimapper --import-from /path/to/your/csvs`

This will launch marimapper with the offer to start a new `.marimapper` project from them.

![](images/import_from_v3.png)

Side note, most if not all cli arguments have now moved to the UI, but do checkout what remains with `marimapper --help` 

Then carry on from [Step 2 of the README](../README.md#step-2-connect-your-camera).
