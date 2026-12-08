# OH GOD WHAT HAVE YOU DONE TO MARIMAPPER??

Hi, don't fret! I've got you boo.

Upgrading from V3 to V4 is easy as pie. Firstly, update Marimapper with

`uv tool upgrade marimapper`

(Or, if you're installing fresh, follow the [install instructions](../README.md#step-0-install).)

The big change that will affect you is that Marimapper no longer stores individual CSVs, but instead uses `.marimapper` files.

Migrate your project by launching Marimapper pointed at wherever you stored your scans' CSVs:

`marimapper --import-from /path/to/your/csvs`

This will launch marimapper with the offer to start a new `.marimapper` project from them.

![](images/import_from_v3.png)

Then carry on from [Step 2 of the README](../README.md#step-2-connect-your-camera).

## Where did my commands go?

Everything now happens in the browser, so most of the command line has gone. `marimapper --help` shows what's left.

| V3                                                   | V4                                                                         |
|------------------------------------------------------|----------------------------------------------------------------------------|
| `marimapper wled --server ...` (any backend)         | `marimapper`, then pick the backend and fill in its settings under **Backend** |
| `marimapper custom my_backend.py`                    | `marimapper --custom-backend my_backend.py`                                |
| `--dir`                                              | Projects live in one place, shown on the welcome screen. Use `--projects` to keep them elsewhere |
| `--device`, `--exposure`, `--threshold`              | **Camera** and **Configure**                                               |
| `--start`, `--end`                                   | The **LEDs** box under **Scan control**, e.g. `0-599`                      |
| `--interpolation_max_fill`, `--interpolation_max_error`, `--camera_model` | The **Reconstruction** tab |
| `--disable_movement_check`                           | **Movement tolerance** under **Scan control**                              |
| `marimapper_check_camera`                            | **Camera**: pick it, **Connect**, and watch the preview                    |
| `marimapper_check_backend`                           | **Connect**, then **Configure**: your chosen LED blinks                    |
| `marimapper_upload_mapping_to_pixelblaze`            | **Upload Pixelblaze Map** under **File** → **Backend export**              |
