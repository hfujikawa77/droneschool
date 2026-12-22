-- RF relay for RF Link Profile.
-- ArduPilot keeps RADIO_STATUS (the telemetry radio's signal report) to itself and
-- does not forward it to other links, so the Raspberry Pi never sees it.
-- This script copies each report to the other MAVLink links. It changes nothing else.
-- Needs ArduPilot 4.5 or newer, SCR_ENABLE = 1, file in APM/scripts/ on the SD card.
--
-- Run it as the only script that calls mavlink:receive_chan(): ArduPilot has one shared
-- message queue, so two such scripts take messages away from each other.

local RADIO_STATUS = 109  -- current SiK firmware
local RADIO = 166         -- older SiK firmware, same contents
local HEARTBEAT = 0
local LENGTH = 9          -- payload size of both radio messages

-- ArduPilot older than 4.7 crashes and restarts if a script sends to a link that does not
-- exist. So send only to links that something was received from: those certainly exist.
local heard = {}

mavlink:init(20, 3)
mavlink:register_rx_msgid(RADIO_STATUS)
mavlink:register_rx_msgid(RADIO)
mavlink:register_rx_msgid(HEARTBEAT)
gcs:send_text(6, "RF relay: running")

-- ArduPilot's message buffer has a 12 byte header, or 15 bytes in newer builds
-- where the system ID grew from 1 byte to 4. Find the message ID to tell which.
local function split(msg)
  for _, header in ipairs({ 12, 15 }) do
    local id = string.unpack("<I3", msg, header - 2)
    if id == RADIO_STATUS or id == RADIO then
      return id, string.sub(msg, header + 1, header + LENGTH)
    end
  end
end

function update()
  for _ = 1, 20 do
    local msg, from = mavlink:receive_chan()
    if not msg then break end
    heard[from] = true
    local id, payload = split(msg)
    if id then
      for link in pairs(heard) do
        if link ~= from then mavlink:send_chan(link, id, payload) end
      end
    end
  end
  return update, 200
end

return update, 1000
