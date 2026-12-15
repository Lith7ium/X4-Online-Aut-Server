-- Standalone start-menu extension. The local companion adapter supplies
-- X4AUTH_MENU_CONTROLLER and owns persistence, authentication and launch.
local PAGE = "x4_authority_multiplayer"
local statuses = {
    idle = "",
    connecting = "Connecting...",
    confirm_pin = "Verify this server's certificate fingerprint before connecting.",
    select_ship = "Choose a Company ship.",
    joining = "Joining the multiplayer world...",
    waiting_for_world = "Waiting for the server to prepare the world...",
    receiving_save = "Receiving the server checkpoint...",
    checking_loading_save = "Checking the checkpoint and loading X4...",
    joined = "Joined.",
    session_ended = "Multiplayer session ended.",
    disconnected = "Connection lost. Reconnect to the server.",
    refused = "Could not complete the join. Check the connection details and try again.",
    changed_pin = "The server certificate changed. Verify the new fingerprint with the operator.",
    world_access_failed = "Could not get access to the server's world. Check the password or contact the host.",
    company_unconfirmed = "Company controls unconfirmed. Check trade and fleet settings with the host.",
    wrong_password = "Authentication failed. Check the server password.",
    unreachable = "Could not reach the server.",
    invalid_address = "Invalid server address. Check the IP address or hostname and port.",
    session_full = "Session Full",
}

local function valid_port(port)
    return type(port) == "number" and port >= 1 and port <= 65535 and port == math.floor(port)
end

local function valid_host(host)
    return type(host) == "string" and #host <= 253 and host ~= "" and
        host:find("[^A-Za-z0-9._:%-]") == nil and host:find("[A-Za-z0-9]") ~= nil
end

local function valid_fingerprint(value)
    return type(value) == "string" and #value == 64 and not value:find("[^0-9a-f]")
end

local function read_state(raw)
    if type(raw) ~= "table" or statuses[raw.status] == nil then return nil end
    local page, total_pages = raw.page or 0, raw.total_pages or 1
    if type(page) ~= "number" or type(total_pages) ~= "number" or page < 0 or
        page >= total_pages or total_pages > 200000 or
        page ~= math.floor(page) or total_pages ~= math.floor(total_pages) then return nil end
    local state = {status = raw.status, servers = {}, ships = {}, page = page, total_pages = total_pages}
    local identity = {raw.status, tostring(page), tostring(total_pages)}
    for _, server in ipairs(type(raw.servers) == "table" and raw.servers or {}) do
        if #state.servers == 32 then break end
        if type(server) == "table" and valid_host(server.host) and valid_port(server.port) then
            state.servers[#state.servers + 1] = {host = server.host, port = server.port}
            identity[#identity + 1] = server.host .. "|" .. server.port
        end
    end
    if (state.status == "confirm_pin" or state.status == "changed_pin") and valid_fingerprint(raw.fingerprint) then
        state.fingerprint = raw.fingerprint
        identity[#identity + 1] = state.fingerprint
    end
    if state.status == "select_ship" then
        for _, ship in ipairs(type(raw.ships) == "table" and raw.ships or {}) do
            if #state.ships == 64 then break end
            if type(ship) == "table" and type(ship.index) == "number" and ship.index >= 1 and
                ship.index <= 200000 and ship.index == math.floor(ship.index) and
                type(ship.code) == "string" and ship.code:match("^%u%u%u%-%d%d%d$") then
                state.ships[#state.ships + 1] = {index = ship.index, code = ship.code}
                identity[#identity + 1] = ship.index .. "|" .. ship.code
            end
        end
    end
    return state, table.concat(identity, "\n")
end

local menu
local state = {status = "disconnected", servers = {}, ships = {}, page = 0, total_pages = 1}
local state_key
local editor, submitted_server
local message
local active_widgets, focused_widget
local drawing, redraw_pending
local next_poll = 0
local requested_page = 0
local initial_refresh = true

local function redraw()
    redraw_pending = true
    if menu and menu.currentOption == PAGE and type(menu.refresh) == "function" then
        pcall(menu.refresh)
    end
end

local function send(operation, data)
    local adapter = X4AUTH_MENU_CONTROLLER
    if type(adapter) ~= "table" or type(adapter.send) ~= "function" then
        message = statuses.disconnected
        return false
    end
    local ok, accepted = pcall(adapter.send, operation, data or {})
    if not ok or accepted ~= true then
        message = "The multiplayer companion did not accept the request."
        return false
    end
    message = nil
    requested_page = 0
    next_poll = 0
    return true
end

local function server_address(server)
    local host = server.host
    if host:find(":", 1, true) then host = "[" .. host .. "]" end
    return host .. ":" .. server.port
end

local function edit(server)
    submitted_server = nil
    editor = {
        host = server and server.host or "",
        port = server and tostring(server.port) or "",
        previous = server,
        password = "",
    }
    message = nil
    focused_widget = nil
    redraw()
end

local function send_form(operation)
    if not editor then return end
    local host = editor.host:match("^%s*(.-)%s*$")
    local port = editor.port:match("^%d+$") and tonumber(editor.port) or nil
    if not valid_host(host) or not valid_port(port) then
        message = "Enter an IP address or hostname and a port from 1 to 65535."
        redraw()
        return
    end
    local data = {host = host, port = port}
    if operation == "connect" then
        local password = editor.password
        -- Keep the endpoint for retry and detach the old widget callbacks so
        -- deactivating the previous password widget cannot restore its text.
        editor = {host = host, port = tostring(port), previous = editor.previous, password = ""}
        if #password > 128 or password:find("%c") then
            message = "Use a password of up to 128 bytes without control characters."
            redraw()
            return
        end
        if password ~= "" then data.password = password end
    elseif editor.previous then
        data.previous_host = editor.previous.host
        data.previous_port = editor.previous.port
    end
    local accepted = send(operation, data)
    data.password = nil
    if accepted and operation == "add" then
        submitted_server = {host = host, port = tostring(port), previous = editor.previous, password = ""}
        editor = nil
    end
    focused_widget = nil
    redraw()
end

local function field(ftable, columns, widgets, key, label, max_chars, hidden)
    local row = ftable:addRow(true, {})
    row[2]:createText(label)
    local cell = row[3]:setColSpan(columns - 2):createEditBox({
        description = label,
        maxChars = max_chars,
        textHidden = hidden,
        closeMenuOnBack = false,
    }):setText(editor[key])
    local form = editor
    widgets[key] = cell
    local function is_current()
        return menu.currentOption == PAGE and form == editor and active_widgets and active_widgets[key] == cell
    end
    cell.handlers.onEditBoxActivated = function()
        if is_current() then focused_widget = cell end
    end
    cell.handlers.onTextChanged = function(_, text)
        if is_current() and type(text) == "string" then
            form[key] = text
        end
    end
    cell.handlers.onEditBoxDeactivated = function(_, text)
        if not is_current() then return end
        if type(text) == "string" then
            form[key] = text
        end
        if focused_widget == cell then focused_widget = nil end
    end
end

local function draw_page(ftable, row, columns, widgets)
    local function header(text)
        row(ftable, {id = "header", name = text}, columns)
    end
    local function button(id, name, label, action)
        row(ftable, {id = id, name = name, value = label, valuetype = "button", callback = action}, columns)
    end
    header(function() return message or statuses[state.status] end)
    if (state.status == "confirm_pin" or state.status == "changed_pin") and state.fingerprint then
        local fingerprint = state.fingerprint
        header(fingerprint)
        local label = state.status == "changed_pin" and "Trust New Certificate" or "Trust and Connect"
        button("x4_authority_trust", "Certificate", label, function()
            send("trust", {fingerprint = fingerprint})
        end)
    elseif state.status == "select_ship" then
        for _, ship in ipairs(state.ships) do
            local index = ship.index
            button("x4_authority_ship_" .. index, ship.code, "Select", function()
                send("select_ship", {index = index})
            end)
        end
    elseif state.status == "idle" or state.status == "disconnected" or state.status == "session_ended" or
        state.status == "refused" or state.status == "company_unconfirmed" or
        state.status == "wrong_password" or state.status == "unreachable" or state.status == "session_full" or
        state.status == "invalid_address" or state.status == "world_access_failed" then
        if editor and editor.confirm_delete then
            local form = editor
            local saved = form.previous
            header("Remove this address from Saved Servers?")
            header(server_address(saved))
            header("The server and its saved certificate will be kept.")
            button("x4_authority_keep", "", "Cancel", function()
                if editor ~= form then return end
                form.confirm_delete = false
                message = nil
                redraw()
            end)
            button("x4_authority_confirm_delete", "", "Confirm Delete", function()
                if editor ~= form or not form.confirm_delete then return end
                if send("delete", saved) then editor = nil end
                redraw()
            end)
            return
        end
        header("Saved Servers")
        if #state.servers == 0 then header("No saved servers") end
        for i, server in ipairs(state.servers) do
            local endpoint = server
            button("x4_authority_server_" .. i, server_address(endpoint), "Open", function()
                edit(endpoint)
            end)
        end
        button("x4_authority_add", "", "Add Server", function() edit() end)
        if editor then
            header(editor.previous and "Edit Server" or "Add Server")
            field(ftable, columns, widgets, "host", "IP Address or Hostname", 253, false)
            field(ftable, columns, widgets, "port", "Port", 5, false)
            field(ftable, columns, widgets, "password", "Password (optional)", 128, true)
            button("x4_authority_save", "", "Save Server", function() send_form("add") end)
            button("x4_authority_connect", "", "Connect", function() send_form("connect") end)
            if editor.previous then
                local form = editor
                button("x4_authority_delete", "", "Delete Server", function()
                    if editor ~= form then return end
                    form.confirm_delete = true
                    message, focused_widget = nil, nil
                    redraw()
                end)
            end
        end
    end
    if state.total_pages > 1 then
        header(string.format("Page %d of %d", state.page + 1, state.total_pages))
        if state.page > 0 then
            button("x4_authority_prev", "", "Previous", function()
                requested_page, next_poll = state.page - 1, 0
            end)
        end
        if state.page + 1 < state.total_pages then
            button("x4_authority_next", "", "Next", function()
                requested_page, next_poll = state.page + 1, 0
            end)
        end
    end
    if state.status == "connecting" or state.status == "confirm_pin" or state.status == "changed_pin" or
        state.status == "select_ship" or state.status == "joining" or
        state.status == "waiting_for_world" or state.status == "receiving_save" or
        state.status == "checking_loading_save" then
        button("x4_authority_cancel", "", "Cancel", function() send("cancel") end)
    end
end

local function install(options)
    local row, draw, handle = options.displayOption, options.displayOptions, options.submenuHandler
    if type(row) ~= "function" or type(draw) ~= "function" or type(handle) ~= "function" then return end
    local entry = {id = PAGE, name = "Multiplayer", submenu = PAGE}
    options.displayOption = function(ftable, option, columns)
        if drawing then
            if not drawing.started then
                drawing.started = true
                draw_page(ftable, row, columns or 5, drawing.widgets)
                drawing.complete = true
            end
            return
        end
        if options.isStartmenu and options.currentOption == "main" and
            type(option) == "table" and option.id == "settings" then
            row(ftable, entry, columns)
        end
        return row(ftable, option, columns)
    end
    options.displayOptions = function(parameter, ...)
        if parameter ~= PAGE or not options.isStartmenu then return draw(parameter, ...) end
        local attempt = {widgets = {}}
        drawing = attempt
        local ok = pcall(draw, "multiplayer", ...)
        drawing = nil
        options.currentOption = PAGE
        -- A refresh can return without asking us to render any rows.
        redraw_pending = not (ok and attempt.complete)
        if not redraw_pending then
            active_widgets, focused_widget = attempt.widgets, nil
        end
    end
    options.submenuHandler = function(parameter, ...)
        if options.isStartmenu and parameter == PAGE then
            -- Stock refresh re-enters this handler on the current page.
            if options.currentOption ~= PAGE then next_poll = 0 end
            return options.displayOptions(PAGE)
        end
        editor, submitted_server, message = nil, nil, nil
        active_widgets, focused_widget = nil, nil
        return handle(parameter, ...)
    end
    menu = options
end

local function update()
    if not menu and type(Menus) == "table" then
        for _, candidate in ipairs(Menus) do
            if type(candidate) == "table" and candidate.name == "OptionsMenu" then
                install(candidate)
                break
            end
        end
    end
    if not menu or not menu.isStartmenu then
        editor, active_widgets, focused_widget = nil, nil, nil
        return
    end
    if initial_refresh and menu.currentOption == "main" and menu.optionTable and not menu.contextMenuMode then
        initial_refresh = false
        if type(menu.refresh) == "function" then pcall(menu.refresh) end
    end
    if menu.currentOption ~= PAGE then
        editor, active_widgets, focused_widget = nil, nil, nil
        return
    end
    if editor and focused_widget then return end
    local elapsed = GetCurRealTime()
    if elapsed < next_poll then return end
    next_poll = elapsed + 0.25
    local adapter = X4AUTH_MENU_CONTROLLER
    local ok, raw
    if type(adapter) == "table" and type(adapter.poll) == "function" then
        ok, raw = pcall(adapter.poll, requested_page)
    end
    local updated, key
    if ok then updated, key = read_state(raw) end
    if not updated then updated, key = read_state({status = "disconnected"}) end
    local restore_form = updated.status == "invalid_address" and not editor and submitted_server ~= nil
    if restore_form then
        editor, submitted_server = submitted_server, nil
    end
    if key ~= state_key or restore_form then
        if updated.status ~= state.status then
            requested_page = 0
            message = nil
        end
        state, state_key = updated, key
        redraw_pending = true
    end
    if redraw_pending then redraw() end
end

SetScript("onUpdate", update)
