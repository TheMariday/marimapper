# Fadecandy backend instructions
To use the Fadecandy backend, please ensure that you are running the Fadecandy server
A fork of the Fadecandy repo can be found [here](https://github.com/TheMariday/fadecandy)

Pick **FadeCandy** from the **Backend type** dropdown and set **Server** to wherever the Fadecandy server is running,
as `host:port`. It starts as `localhost:7890`, which is right if it's running on this machine with its default port.
Set **LEDs** to how many it drives: 64 per output, so 512 for a board with all eight in use.
It starts at 64, one output's worth, so asking for anything past LED 63 gives an error until you raise it.
If the server isn't running, Connect says so.

Press **Connect**, then **Configure**. Your chosen LED should blink.
