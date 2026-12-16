-- Lesson 2: Reading Altitude and Battery

gcs:send_text(6, "Lesson 2 started")

function update()

    -- Read altitude (NED: Down is positive)
    local d = ahrs:get_relative_position_D_home()

    local alt_text = "---"

    if d then
        local alt = -d
        alt_text = string.format("%.1f", alt)
    end

    -- Read battery voltage
    local voltage = battery:voltage(0)

    -- Read remaining battery percentage
    local remaining = battery:capacity_remaining_pct(0)

    local batt_text = string.format("%.1f", voltage)

    local remaining_text = "--"

    if remaining then
        remaining_text = string.format("%d", remaining)
    end

    -- Construct telemetry message
    local message = "Alt " .. alt_text ..
                    " m | Batt " .. batt_text ..
                    " V " .. remaining_text .. "%"

    gcs:send_text(6, message)

    return update, 1000
end

return update()
