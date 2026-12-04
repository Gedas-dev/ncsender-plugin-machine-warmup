## What's Changed

### Bug Fixes
- **Closing the window during a warmup**: closing the Machine Warmup window now stops the warmup the same as Stop: the spindle stops and the machine returns to center. Before, it could keep running out of sight with no Stop button. This has only been tested in simulation so far.
- **Update checks after closing**: the window's update check now ends when the window closes, instead of adding another one every time it is opened.
