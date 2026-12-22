-- Lesson 1: Basic Lua Timer

local count = 0

gcs:send_text(0, "Lesson 1 started")

function update()
    count = count + 1
    gcs:send_text(0, "tick " .. count)

    return update, 2000
end

return update()
