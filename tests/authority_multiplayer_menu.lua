local source = 'src/authority/extensions/x4_authority_multiplayer_menu/ui/'
local update
function SetScript(event, handler)
    assert(event == "onUpdate")
    update = handler
end
local elapsed = 0
function GetCurRealTime() return elapsed end
local function tick(delta)
    elapsed = elapsed + (delta or 1)
    update()
end
local fields, descriptors, requests = {}, {}, {}
local raw = {
    status = "idle", page = 0, total_pages = 2,
    servers = {{host = "example.test", port = 47000}},
}
local last_page
X4AUTH_MENU_CONTROLLER = {
    poll = function(page) last_page = page; return raw end,
    send = function(operation, data)
        local copied = {}
        for key, value in pairs(data) do copied[key] = value end
        requests[#requests + 1] = {operation, copied}
        return true
    end,
}
local function row()
    local cells = {}
    local function cell()
        return {
            handlers = {},
            createText = function() end,
            setColSpan = function(self) return self end,
            createEditBox = function(self, properties)
                fields[properties.description] = self
                self.properties = properties
                return self
            end,
            setText = function(self, value) self.value = value; return self end,
        }
    end
    for i = 1, 5 do cells[i] = cell() end
    return cells
end
local ftable = {addRow = row}
local stock_draw_failure, refresh_count = nil, 0
local menu = {name = "OptionsMenu", isStartmenu = true, currentOption = "main", optionTable = 1}
function menu.displayOption(table_obj, descriptor) descriptors[#descriptors + 1] = descriptor end
function menu.displayOptions(page)
    menu.currentOption = page
    if stock_draw_failure == "skip_row" then return end
    if stock_draw_failure == "throw_draw" then error("stock draw interrupted") end
    descriptors, fields = {}, {}
    if page == "main" then
        menu.displayOption(ftable, {id = "settings"})
    else
        assert(page == "multiplayer")
        menu.displayOption(ftable, {id = "stock"})
        menu.displayOption(ftable, {id = "stock2"})
    end
end
function menu.submenuHandler(page) menu.displayOptions(page) end
function menu.refresh()
    refresh_count = refresh_count + 1
    menu.submenuHandler(menu.currentOption)
end
Menus = {menu}
assert(loadfile(source .. 'multiplayer_menu.lua'))()
tick()
local entry = assert(descriptors[1])
assert(entry.name == "Multiplayer" and descriptors[2].id == "settings")
menu.isStartmenu = false
menu.displayOptions("main")
assert(#descriptors == 1 and descriptors[1].id == "settings")
menu.isStartmenu = true
menu.submenuHandler(entry.submenu)
tick()
local function get(id)
    for _, descriptor in ipairs(descriptors) do
        if descriptor.id == "x4_authority_" .. id then return descriptor end
    end
    error("missing " .. id)
end
get("next").callback()
tick()
assert(last_page == 1)
raw = {status = "idle", page = 1, total_pages = 2, servers = {{host = "10.1.2.3", port = 47001}}}
tick()
assert(get("server_1").name == "10.1.2.3:47001")
raw.status = "session_ended"
tick()
assert(descriptors[1].name() == "Multiplayer session ended.")
assert(get("server_1").name == "10.1.2.3:47001")
get("server_1").callback()
assert(fields["IP Address or Hostname"].value == "10.1.2.3")
assert(fields.Password == nil and fields["Password (optional)"].properties.textHidden == true)
fields["Password (optional)"].handlers.onTextChanged(nil, "private text")
get("save").callback()
assert(requests[#requests][1] == "add" and not requests[#requests][2].password)
assert(requests[#requests][2].previous_host == "10.1.2.3")
get("add").callback()
fields["IP Address or Hostname"].handlers.onTextChanged(nil, "999.9.9.9")
fields.Port.handlers.onTextChanged(nil, "47002")
fields["Password (optional)"].handlers.onTextChanged(nil, "discarded")
get("save").callback()
raw = {status = "invalid_address"}
tick()
assert(descriptors[1].name():find("Invalid server address", 1, true))
assert(fields["IP Address or Hostname"].value == "999.9.9.9")
assert(fields.Port.value == "47002" and fields["Password (optional)"].value == "")
-- A second invalid save can have an identical status and no changed rows.
get("save").callback()
tick()
assert(fields["IP Address or Hostname"].value == "999.9.9.9")
get("connect").callback()
tick()
assert(fields["IP Address or Hostname"].value == "999.9.9.9")
fields["IP Address or Hostname"].handlers.onTextChanged(nil, "example.org")
fields.Port.handlers.onTextChanged(nil, "47002")
local old_password = fields["Password (optional)"]
old_password.handlers.onTextChanged(nil, "private text")
get("connect").callback()
assert(requests[#requests][1] == "connect" and requests[#requests][2].password == "private text")
old_password.handlers.onEditBoxDeactivated(nil, "private text")

local saved_servers = {{host = "example.org", port = 47002}}
raw = {status = "connecting", servers = saved_servers}
tick()
assert(fields["Password (optional)"] == nil)
raw = {status = "wrong_password", servers = saved_servers}
tick()
assert(descriptors[1].name() == "Authentication failed. Check the server password.")
raw = {status = "world_access_failed", servers = saved_servers}
tick()
assert(fields["IP Address or Hostname"].value == "example.org" and fields.Port.value == "47002")
assert(fields["Password (optional)"].value == "")
assert(descriptors[1].name() == "Could not get access to the server's world. Check the password or contact the host.")
fields["Password (optional)"].handlers.onTextChanged(nil, "different text")
get("connect").callback()
assert(requests[#requests][2].password == "different text")
raw = {status = "company_unconfirmed", servers = saved_servers}
tick()
assert(descriptors[1].name() == "Company controls unconfirmed. Check trade and fleet settings with the host.")
assert(fields["Password (optional)"].value == "")
get("connect").callback()
assert(requests[#requests][2].host == "example.org" and not requests[#requests][2].password)
raw = {status = "session_full", servers = saved_servers}
tick()
assert(fields["IP Address or Hostname"].value == "example.org" and fields.Port.value == "47002")
assert(fields["Password (optional)"].value == "")
assert(descriptors[1].name() == "Session Full")
get("connect").callback()
assert(requests[#requests][2].host == "example.org" and not requests[#requests][2].password)

raw = {status = "changed_pin", fingerprint = string.rep("a", 64)}
tick()
assert(get("trust").value == "Trust New Certificate")
get("trust").callback()
assert(requests[#requests][1] == "trust" and requests[#requests][2].fingerprint == raw.fingerprint)
assert(not requests[#requests][2].password)
raw = {status = "confirm_pin", fingerprint = string.rep("b", 64)}
tick()
assert(get("trust").value == "Trust and Connect")
raw = {status = "select_ship", ships = {{code = "BBS-493", index = 1077}}}
tick()
get("ship_1077").callback()
assert(requests[#requests][1] == "select_ship" and requests[#requests][2].index == 1077)
get("cancel").callback()
assert(requests[#requests][1] == "cancel")

for state, message in pairs({
    waiting_for_world = "Waiting for the server to prepare the world...",
    receiving_save = "Receiving the server checkpoint...",
    checking_loading_save = "Checking the checkpoint and loading X4...",
}) do
    raw = {status = state}
    tick()
    assert(descriptors[1].name() == message)
    assert(get("cancel").value == "Cancel")
end

menu.submenuHandler("main")
raw = {status = "idle", servers = {{host = "new-server.test", port = 47003}}}
menu.submenuHandler(entry.submenu)
tick()
assert(get("server_1").name == "new-server.test:47003")

-- A deletion always names the saved endpoint, even with unsaved edits.
get("server_1").callback()
fields.Port.handlers.onTextChanged(nil, "47004")
fields["Password (optional)"].handlers.onTextChanged(nil, "private text")
local before_delete = #requests
get("delete").callback()
assert(descriptors[3].name == "new-server.test:47003")
local confirm = get("confirm_delete").callback
get("keep").callback()
confirm() -- A stale callback after cancellation must have no effect.
assert(#requests == before_delete and fields.Port.value == "47004")
get("delete").callback()
get("confirm_delete").callback()
assert(#requests == before_delete + 1 and requests[#requests][1] == "delete")
local removed = requests[#requests][2]
assert(removed.host == "new-server.test" and removed.port == 47003 and not removed.password)
raw = {status = "idle", servers = {}}
tick()
assert(descriptors[3].name == "No saved servers" and not fields.Port)
get("add").callback()
for _, item in ipairs(descriptors) do assert(item.id ~= "x4_authority_delete") end

-- Losing an entire stock draw keeps the same adapter state pending until a
-- completed page draw. Retries follow the existing poll cadence.
for _, fail in ipairs({"skip_row", "throw_draw", "skip_refresh", "throw_refresh"}) do
    raw = {status = "waiting_for_world"}
    tick()
    local waiting_rows, request_count = descriptors, #requests
    local refresh = menu.refresh
    if fail == "skip_row" or fail == "throw_draw" then
        stock_draw_failure = fail
    else
        menu.refresh = function()
            menu.refresh = refresh
            refresh_count = refresh_count + 1
            if fail == "throw_refresh" then error("refresh interrupted") end
        end
    end
    raw = {status = "select_ship", ships = {{code = "KHI-001", index = 2}}}
    local before_attempt = refresh_count
    tick()
    stock_draw_failure = nil
    assert(refresh_count == before_attempt + 1 and descriptors == waiting_rows)
    tick(0.125)
    assert(refresh_count == before_attempt + 1 and descriptors == waiting_rows)
    tick(0.125)
    assert(refresh_count == before_attempt + 2 and get("ship_2").name == "KHI-001")
    tick()
    assert(refresh_count == before_attempt + 2 and #requests == request_count)
end

-- Delayed callbacks from either a replaced widget on the same form or a
-- departed form cannot change its text or prevent/force a later poll.
raw = {status = "idle", servers = {{host = "example.test", port = 47000}}}
tick()
get("add").callback()
local original_host = fields["IP Address or Hostname"]
original_host.handlers.onTextChanged(nil, "saved.example")
get("save").callback() -- Invalid port redraws the same form and its widget.
local current_host = fields["IP Address or Hostname"]
assert(original_host ~= current_host and current_host.value == "saved.example")
current_host.handlers.onEditBoxActivated()
current_host.handlers.onTextChanged(nil, "current.example")
original_host.handlers.onEditBoxDeactivated(nil, "obsolete.example")
local before_edit_poll = refresh_count
raw = {status = "waiting_for_world"}
tick()
assert(refresh_count == before_edit_poll and fields["IP Address or Hostname"] == current_host)
current_host.handlers.onEditBoxDeactivated(nil, "current.example")
tick()
assert(descriptors[1].name() == "Waiting for the server to prepare the world...")
current_host.handlers.onEditBoxActivated()
raw = {status = "select_ship", ships = {{code = "KHI-002", index = 3}}}
tick()
assert(get("ship_3").name == "KHI-002")
