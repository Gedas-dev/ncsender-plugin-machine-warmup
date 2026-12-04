## What's Changed

### New Features
- **Feed ramp**: the motion feed now ramps from a start value to an end value over the warmup, as the window always described. This has only been tested in simulation so far.
- **Live view**: while the warmup runs, a spinning spindle speeds up with the RPM and a map shows the tool moving on the X path.
- **New icon**: a round icon that matches the other plugins on the toolbar.

### Improvements
- **Saved speeds**: the spindle start and end RPM and the feed range are kept for next time, along with your other choices.
- **Smoother and quicker to stop**: long moves are split into moves of about 5 seconds, so the feed ramps smoothly and Stop answers within seconds.
- **Absolute moves**: every move is a machine-coordinate move, so the machine is never left in relative mode and work offsets are never touched.
- **Small machines**: distances now start at 20 mm, and the corners and the plunge always stay inside the travel.

### Bug Fixes
- **Spindle left running on an error**: an alarm or a failed command now stops the spindle at once.
- **Z plunge direction**: Z now plunges away from its home switch as the firmware says, instead of always downward in negative Z.
- **Moves timing out**: a long move at a slow feed no longer times out after 15 seconds and piles up commands.
- **Center ignored the pull-off**: the center and corners now allow for the homing pull-off.
- **Feed ceiling**: the highest feed is now the slower of X and Y, not the fastest axis.
- **Start during a job**: the warmup no longer starts while a job is running or paused, or while the machine is busy.
- **Laser mode**: with laser mode on, Spindle Warmup is turned off so M3 cannot fire the laser.

![The Machine Warmup window in version 0.4.0](https://raw.githubusercontent.com/Gedas-dev/ncsender-plugin-machine-warmup/v0.4.0/docs/window.gif)
