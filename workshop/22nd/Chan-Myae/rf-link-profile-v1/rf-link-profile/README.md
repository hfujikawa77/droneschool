# RF Link Profile

A BlueOS extension that shows the drone's radio links live (telemetry, RC, Wi-Fi), compares them with
theory, and estimates range. It also predicts the video link (VTx). It only listens: it never sends a command or a setting to the flight controller.

**School project. Range and coverage are predictions.** Live signals were checked on a real rover (Raspberry Pi 5, CUAV V5,
ArduRover 4.5.2, ELRS and a telemetry radio), but measurements at different distances have not been done yet.

## Try it on a laptop, no drone needed

    DATA_DIR=./data python3 app/server.py

Open http://localhost:9877, go to Setup, tick **Demo flight**, save.

## Install

You need BlueOS on the Raspberry Pi, with the flight controller already showing in BlueOS.

**A. Build on the Pi (simplest).** Copy this folder to the Pi, open a terminal on the Pi itself (over SSH, not
inside the BlueOS container), then run `./install_on_pi.sh`. The page is at `http://<Pi address>:9877`.

**B. Upload a file (BlueOS 1.5 or newer).** Put this folder in a GitHub repository. The included workflow builds
`rf-link-profile-arm64.tar`: download it from the Actions tab, unzip it, and upload the .tar in the BlueOS
Extensions page. If BlueOS asks for settings, paste:

    {"ExposedPorts":{"9877/tcp":{}},"HostConfig":{"NetworkMode":"host","Binds":["/usr/blueos/extensions/rf-link-profile:/data"]}}

Host network mode is required: without it the extension cannot see the Pi's Wi-Fi.

**Page not opening from `blueos.local`?** On a normal network that name can lead to the Pi's direct cable address,
192.168.2.2, which other computers cannot reach. Use the Pi's network address instead, for example
`http://<Pi address>/extension/rflinkprofile`.

## Set up the flight controller

| Link | What to do |
|---|---|
| Telemetry radio | Needed if the radio is plugged into the flight controller. ArduPilot does not forward its signal report, so copy `lua/rf_relay.lua` to `APM/scripts/` on the SD card, set `SCR_ENABLE` = 1 and restart. Needs ArduPilot 4.5 or newer. The message "RF relay: running" should appear in the ground station. It must be the only script that uses `mavlink:receive_chan()`, because scripts share one message queue. |
| RC | ELRS needs a full serial port, for example TELEM2: `SERIAL2_PROTOCOL` = 23, and add 8192 to `RC_OPTIONS` for its 420k speed. Set `RSSI_TYPE` = 3 (receiver). For ELRS or Crossfire, `RC_OPTIONS` bit 11 changes the value from RSSI to link quality: choose the matching format in Setup. |
| Wi-Fi | Nothing for the Pi's own Wi-Fi. For a separate Wi-Fi telemetry module that sends `RADIO_STATUS`, change "Signal report comes from" in Setup. |

Then in Setup enter the **real** frequency, power, antenna gains and receiver limit of each radio. The values
filled in are typical figures, not measurements of your hardware. Use only frequencies and power allowed in your country.

**Where the radio list comes from.** Power is the most the device can send: lower it to what you really use and to what
your country allows. HaLow channels differ by country, so set the real frequency.

| Radio | Source of receiver limit and power |
|---|---|
| SiK, Holybro SiK V3 | Holybro documentation, at the usual 64 kbit/s |
| RFD900x, RFD868x | RFDesign data sheet, at 64 kbit/s |
| Microhard P900 | Holybro documentation |
| ELRS | ExpressLRS "Signal Health" page. Power is 100 mW, a common setting |
| TBS Crossfire | TBS manual says "up to -130 dBm", so expect less in practice. Power is an example |
| Herelink | -99 dBm at 20 MHz from the maker. Power is an example |
| HaLow Heltec HT-H7608 (V2) and HT-HD01, Morse Micro MM6108 | Data sheets, slowest rate (MCS 0). A 1 MHz channel reaches furthest, 8 MHz is fastest |
| HaLow other device | Typical MM6108 values, not from a data sheet of your device |
| Analog 5.8 GHz video | RX5808 receiver data sheet (-90 dBm typical); rapidFIRE: ImmersionRC |
| Analog 1.3 GHz video | Shops give -85 to -97 dBm; the careful value is used |
| WFB-ng, OpenIPC | Data sheet of an RTL8812AU module, MCS 1, typical value |
| DJI, Walksnail, HDZero, SIYI | Not in the list: no published receiver limit was found |
| Antenna gains | Typical, except Holybro SiK V3 and P900 |

**Video (VTx):** the drone transmits and the GCS receives, so Setup shows the transmitter on the drone side. A VTx does not report
its signal to the flight controller, so the app only predicts it. Analog video becomes noisy well before the receiver limit.
Keep the VTx channel away from the Wi-Fi channel if both use 5.8 GHz.

**HaLow signal:** the Pi reads only its own 2.4/5 GHz Wi-Fi. With a HaLow radio chosen (below 1000 MHz) the app predicts range and
coverage for it, but shows its signal as "not measured" and does not mix in the Pi's own Wi-Fi.
If the HaLow card is inside the Pi, type its interface name in Setup to read its signal.

## The four pages

1. **Setup**: the radios. For each link enter the transmitter (GCS side), the receiver (drone side) and the antennas, and
   the relay radio if you have one. Save.
2. **Path**: where things are. Press **Place GCS**, **Place relay** or **Place drone** and click the map, drag a pin, or type
   exact values in the table. Below are the terrain, Fresnel zone and signal of each hop.
3. **Live**: measured signals, comparison with theory, RC channels, Wi-Fi and recorded flights.
4. **Map**: the predicted signal in colour around the GCS. Choose the link beside the map.

The top line also shows the Raspberry Pi's temperature and fan speed. On a Pi 5 the fan is off below about 50 °C.

**GCS place:** the autopilot's home is used until you place the GCS yourself. **Use autopilot home** goes back to it. Places
are saved, also those set during a demo flight, so check them before a real flight.
**Drone place:** the real drone is followed until you place a planned one.

**Antenna direction** (in Setup, for the GCS and the relay)

| Choice | Meaning |
|---|---|
| All round | Same signal in every direction, for example a normal rod antenna |
| Turns with the drone | An antenna tracker, always pointed the right way |
| Fixed direction | Points one way. Turn it on the Path page with the dot at the end of its beam, or with **Point at** |

**Relay:** it repeats one link and is in use as soon as it has a place. The app compares direct and relayed signal and uses
the better one. A relayed link is only as good as its weaker hop.

**Colours on the map**

| Colour | Signal | Margin above the receiver limit |
|---|---|---|
| Green | Excellent | 30 dB or more |
| Yellow | Good | 20 to 30 dB |
| Orange | Fair | 10 to 20 dB |
| Red | Weak | 0 to 10 dB |
| Grey | No link | below the limit |

These levels are a choice, not an official standard. Lines between stations are green for a reliable link, orange for a weak
one (less than the safety reserve) and red for no link. Zoom with + and −, the mouse wheel or two fingers.

| Background map | Needs |
|---|---|
| Satellite (Esri), Topographic (Esri) | Internet every time. Esri does not allow saving them for offline use |
| OpenTopoMap, OpenStreetMap | Internet the first time |
| Topographic, Japan only (GSI) | Internet the first time; Japanese labels |

The Pi saves the pictures you have looked at (at most 200 MB), except Esri. Before flying without internet, choose
OpenTopoMap, OpenStreetMap or GSI and open the map once at each
radius and zoom you will use.

## What it calculates

| Value | Formula |
|---|---|
| Free space loss | `FSPL = 20 log10(4 pi d / wavelength)` (ITU-R P.525) |
| Predicted signal | `TX power + both antenna gains - cable loss - FSPL` |
| Margin | `measured signal - receiver limit` |
| Estimated range now | `distance x 10^((margin - safety reserve) / 20)`, capped at the radio horizon |
| Loss off the side of a fixed antenna | `12 (angle / beam width)^2` dB, at most 25 dB (3GPP sector antenna pattern) |
| Link by relay | The smaller margin of GCS to relay and relay to drone |
| Radio horizon | `4.12 (sqrt(h1) + sqrt(h2))` km, heights in m |
| Fresnel radius | `sqrt(wavelength x d1 x d2 / d)`; 60% of it should be clear |
| Loss from hills | Bullington method (ITU-R P.526) |
| Path loss exponent n | Straight line fit of signal against log10(distance). For RC, only beyond the last reading at -50 dBm |
| SiK signal | `dBm = raw / 1.9 - 127` |
| ELRS/Crossfire signal | `dBm = -120 + 70 x raw / 254` (reverses ArduPilot's scaling) |

## Limits to mention in the report

- Signals are calculated one way: from GCS to drone, and for the VTx from drone to GCS. Antenna direction is horizontal only, and the drone antenna counts as all round.
- The relay antenna facing the GCS is assumed to point at it. Delay and speed loss in the relay are not calculated.
- ArduPilot squeezes ELRS/Crossfire RSSI into -120 to -50 dBm, so the RC line goes flat at -50 when close.
  Those distances are left out of the fit. RC therefore needs a flight to at least 3 times the distance where the
  line stops being flat; with the default radio values that is roughly 150 m or more, and further if the signal is noisy.
- A receiver that reports only percent has no dBm value, so margin and range stay empty.
- The predictions have not been compared with measurements at different distances yet.
- Range estimates assume open space ahead. Trees, buildings, interference and antenna direction are not included.
  Never fly to the estimated range to test it.
- Terrain comes from AWS Terrain Tiles. Open Path and Map once for the site with internet and they are saved.
- Indoors without GPS there is no distance, so only the live signal values work.

## School project idea

Press **Record flight**, fly straight out and back at constant height over open ground, then repeat near trees.
Stop the recording after each flight. On the Live page, under "Signal against distance", choose each recording in
"Readings from" and compare n: open space should be near 2, obstructed paths higher. ("Live" mixes everything from the
last 15 minutes.) Recordings download as CSV, with the radio settings in use on every row.

## Files

`app/server.py` collects data and serves the page, `app/links.py` converts readings, `app/static/rf.js` holds the
radio maths, `app/static/app.js` draws. Tests: `node tests/test_rf.js` and `python3 -m unittest discover tests`.

The idea comes from the Android planner "seletskiy|RF". This is a new program: none of that app's code is used.
