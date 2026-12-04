<img src="plugin/icon.png" width="96" align="right" alt="Plugin icon: the X warmup path with blue, green, orange and red corners around a spindle">

### Machine Warmup for ncSender

**Version 0.4.1** · [Download the latest release](https://github.com/Gedas-dev/ncsender-plugin-machine-warmup/releases/latest)

An [ncSender](https://github.com/siganberg/ncSender) plugin that warms up your CNC before a job: the **spindle** ramps up through its speed range, and the **X, Y and Z motors** run an X pattern across the machine with a feed that ramps up too. One button, a set time, and the machine is back at the center when it is done.

![The Machine Warmup window: the duration is set to 1 minute, the end feed and the Z plunge depth are raised, then Start. The machine homes, moves to the center and traces the X pattern while the spindle speeds up and the feed rises; a live map shows where the tool is. At the end it returns to center and a summary says what was done.](docs/window.gif)

- **Spindle warmup:** ramps the spindle from a start RPM to an end RPM over the warmup time, then stops it. Equal handles give a constant speed.
- **Motion warmup:** homes, goes to the center of the travel, then visits the four corners of an X pattern and comes back to center between each, with the feed ramping from start to end.
- **Z plunges (optional):** Z goes down by the plunge depth at each corner and back up at the center.
- **Read from your firmware every time:** travel ($130–$132), homing direction ($23), pull-off ($27), homing seek rate ($25), axis speeds ($110/$111), spindle range ($30/$31) and laser mode ($32).
- **Live view while it runs:** a spinning spindle that speeds up with the RPM, a map of the machine with the tool moving on the path, the current RPM and feed, and a cold-to-hot progress bar.
- **Update from the window:** when a new version is out, an **Update now** button appears at the top of the window.
- **Stop at any time:** the spindle stops at once, the current short move finishes and the machine returns to center.

#### Install

1. Download the zip from the [latest release](https://github.com/Gedas-dev/ncsender-plugin-machine-warmup/releases/latest). In ncSender open **Settings → Plugins → Install Plugin** and choose it. Do not unzip it.
2. Open **Machine Warmup** from the plugin toolbar.
3. Check the **Machine Configuration** box: it shows the travel read from your firmware. If it says Motion Warmup is unavailable, it tells you which setting is missing.
4. Set the duration, speeds and distances, and press **Start Warmup**. Your choices are kept for next time.

#### Updating

When a newer version is on GitHub, a banner appears at the top of the Machine Warmup window. **What's new** shows the release notes, and **Update now** installs it through ncSender, the same as Settings → Plugins, keeping your settings. It will not update while a job or the warmup is running. Close the window and open it again to use the new version.

![The update banner: Update now, then "Updating to 0.4.1", then "Updated to 0.4.1" with a Close button](docs/update.gif)

ncSender asks GitHub about once every 15 minutes, so a new release can take that long to show.

#### Before you start

> [!WARNING]
> **Motion Warmup moves the whole machine.** It homes, then travels close to the ends of X and Y. Clear the table of clamps, tools and workpieces, and keep hands away.
>
> **Z Axis Motion plunges Z down** by the plunge depth at every corner. Remove the bit, or make sure nothing is within that depth under it.
>
> **Spindle Warmup runs the spindle with no cut.** Make sure the collet is empty or holds a tool tightly.

- Homing must be on in the firmware, with **Set machine origin to 0** ($22) on. The plugin uses this to find the center; without it, Motion Warmup stays off and says why.
- If laser mode is on ($32 = 1), Spindle Warmup is turned off, so M3 can never fire the laser.
- The warmup will not start while a job is running or paused, or while the machine is busy. From an alarm, Motion Warmup may start, because it homes first.

#### How the motion works

All moves are absolute machine moves (`G53 G1`), so your work offsets are never touched and nothing is left in relative mode. The window:

1. sends `$H` and waits for homing to finish;
2. moves X and Y to the middle of their travel at the homing seek rate ($25), with Z left where homing put it;
3. only then starts the spindle and the warmup clock, so "5 minutes" means 5 minutes of warmup;
4. traces center → corner 1 → center → corner 2 → … in moves of about 5 seconds each, so the feed ramps smoothly and Stop answers quickly;
5. at the end returns to center and shows a summary.

**Total X / Y Motion Distance** is the whole width of the pattern: each corner is half that far from the center. The corners and the plunge always stay at least the pull-off (and at least 2 mm) away from each end of travel, whatever the sliders say.

#### Questions

- **Do I need to home first?** No, Motion Warmup homes for you. Spindle Warmup alone does not move the machine.
- **What happens if I close the window while it runs?** The plugin sends M5 as the window closes, the move in progress finishes and the machine stays there. Press Stop first when you can: it is the cleaner way.
- **What if the machine goes into alarm?** The warmup stops, the spindle is stopped and the window shows the alarm.

#### Testing

- `node tests/warmup.test.cjs` runs 23 tests on the window's logic and on the files (versions, icon, pictures). The release workflow runs them too.
- `python3 tests/e2e/run_e2e.py` opens the real window in Chromium against a simulated ncSender and machine (`tests/e2e/sim.py`) and checks a full run, Stop, alarm, a running job, laser mode, reversed homing direction, old saved settings, unreadable firmware, the update banner and six screen sizes. It needs Python Playwright.
- So far this version has been tested **in simulation only**, not yet on a real machine. Reports welcome.

#### License

GPL-3.0. See [LICENSE](LICENSE).
