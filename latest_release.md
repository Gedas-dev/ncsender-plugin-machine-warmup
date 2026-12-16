## What's Changed

### New Features
- **Spindle watchdog**: if the window disappears during a warmup, because a tablet goes to sleep, WiFi drops or the page is reloaded, ncSender itself stops the spindle after about 10 seconds.

### Improvements
- **Spindle warning**: if the spindle does not confirm its stop, the window says so in red and keeps trying until it does.
- **Slow machines**: homing and moves are waited for as long as the machine is moving, also with a low feed override or after a long feed hold.
- **Homing check**: Motion Warmup stays off and says why when homing leaves out X, Y or Z.
- **Close button**: it is now at the top right, also while the warmup runs, and all buttons have the same size.

### Bug Fixes
- **Inch mode**: after a program in inches the warmup could send the machine far past the end of its travel. It now always works in millimetres.
- **Reset**: after a feed hold and a reset the warmup went on and started the spindle again. It now ends and nothing moves.
- **Jobs**: a job started from another screen no longer gets the warmup's spindle speeds.
- **Laser mode**: a beam that was still on is switched off before the machine moves.
- **Completed message**: it appears only after the spindle has really stopped.
- **Saved choices**: laser mode no longer switches Spindle Warmup off for good.
- **Speed sliders**: two handles at the maximum can be pulled apart again.
- **Z plunge**: it always stays the full pull-off away from the end of travel.

![The Machine Warmup window in version 0.5.0](https://raw.githubusercontent.com/Gedas-dev/ncsender-plugin-machine-warmup/v0.5.0/docs/window.gif)
