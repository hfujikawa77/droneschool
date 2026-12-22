-- Lesson 3b: Predictive Battery Failsafe
-- WARNING: Can command RTL or LAND.

-- Configuration
local RTL_SPEED = 5.0
local RESERVE_PCT = 20
local MODE_RTL = 6
local MODE_LAND = 9

local UPDATE_MS = 1000
local REPORT_MS = 5000

-- Battery estimator
local rate = 0.2
local last_mah = nil
local last_ms = nil

-- Failsafe state
local triggered = false
local last_report_ms = 0
local last_fail_ms = 0

local function alert(action)
    gcs:send_text(2, action)
end

gcs:send_text(6, "Lesson 3b predictive failsafe started")

function update()

    local now = millis():tofloat()

    -- Reset when disarmed
    if not arming:is_armed() then
        triggered = false
        last_mah = nil
        last_ms = nil
        rate = 0.2
        return update, UPDATE_MS
    end

    -- Read battery data
    local remaining = battery:capacity_remaining_pct(0)
    local consumed = battery:consumed_mah(0)
    local capacity = battery:pack_capacity_mah(0)

    -- Estimate battery consumption rate
    if consumed ~= nil and capacity ~= nil and capacity > 0 then

        if last_mah ~= nil and last_ms ~= nil then

            local dt = (now - last_ms) / 1000

            if dt > 0 then

                if consumed >= last_mah then

                    local mah_per_s =
                        (consumed - last_mah) / dt

                    local new_rate =
                        (mah_per_s / capacity) * 100

                    -- Low-pass filter
                    rate = rate + 0.1 * (new_rate - rate)

                else
                    -- Battery counter reset
                    rate = 0.2
                end
            end
        end

        last_mah = consumed
        last_ms = now
    end

    -- Missing battery data: skip decision
    if remaining == nil or consumed == nil
        or capacity == nil or capacity <= 0 then
        return update, UPDATE_MS
    end

    -- Read home and current position
    local home = ahrs:get_home()
    local here = ahrs:get_position()

    if home == nil or here == nil then
        return update, UPDATE_MS
    end

    -- Calculate distance to home
    local dist = here:get_distance(home)

    -- Calculate required battery percentage
    local needed =
        (dist / RTL_SPEED) * rate + RESERVE_PCT

    -- Periodic telemetry report
    if now - last_report_ms >= REPORT_MS then

        gcs:send_text(
            6,
            string.format(
                "dist %.0fm rate %.2f%%/s need %.0f%% have %d%%",
                dist,
                rate,
                needed,
                remaining
            )
        )

        last_report_ms = now
    end

    -- Predictive battery failsafe
    if remaining < needed and not triggered then

        local mode = vehicle:get_mode()

        -- Already returning or landing
        if mode == MODE_RTL or mode == MODE_LAND then

            triggered = true

        else

            -- Attempt RTL
            local accepted = vehicle:set_mode(MODE_RTL)

            if accepted then

                triggered = true

                alert(
                    string.format(
                        "BATT %d%% < NEED %.0f%% -> RTL",
                        remaining,
                        needed
                    )
                )

            else

                -- RTL refused: attempt LAND
                local land_accepted =
                    vehicle:set_mode(MODE_LAND)

                if land_accepted then

                    triggered = true

                    alert(
                        string.format(
                            "BATT %d%% < NEED %.0f%% -> LAND",
                            remaining,
                            needed
                        )
                    )

                else

                    -- Retry next tick, but limit messages
                    if now - last_fail_ms >= 5000 then

                        alert("BATT FAILSAFE: RTL/LAND FAILED")

                        last_fail_ms = now
                    end

                end
            end
        end
    end

    return update, UPDATE_MS
end

return update()

