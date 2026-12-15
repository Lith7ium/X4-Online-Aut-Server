local path = 'src/authority/extensions/x4_authority_multiplayer_menu/ui/local_controller.lua'
local chunk = assert(loadfile(path))
local nonce = string.rep("a", 32)
local sent, inbound, now = {}, {}, 0
local socket = {
    send = function(_, text) sent[#sent + 1] = text; return true end,
    receive = function() return table.remove(inbound, 1) end,
}
local env = setmetatable({
    loadfile = function(name)
        assert(name == "./extensions/x4_authority_multiplayer_menu/ui/controller_config.lua")
        return function() return {nonce = nonce, port = 47000} end
    end,
    require = function(name) assert(name == "ffi"); return {os = "Linux"} end,
    package = {loadlib = function(_, symbol)
        assert(symbol == "luaopen_x4lan_net")
        return function()
            return {monotonic = function() return now end, open = function(host, port)
                assert(host == "127.0.0.1" and port == 47000)
                return socket
            end}
        end
    end},
}, {__index = _G})
setfenv(chunk, env)()
local controller = assert(env.X4AUTH_MENU_CONTROLLER)
local prefix = "X4MENU1|" .. nonce .. "|"
assert(controller.poll(0).status == "disconnected")
assert(controller.flight_status() == nil, "local startup is not a confirmed disconnect")
assert(sent[#sent] == prefix .. "1|state|0")
inbound[1] = "X4MENU1|" .. string.rep("b", 32) .. "|1|state|idle||wrong.test,1||0|1"
assert(controller.poll(0).status == "disconnected")
inbound[1] = prefix .. "1|state|idle||ok.test,7||0|2"
local state = controller.poll(0)
assert(state.status == "idle" and state.servers[1].host == "ok.test" and state.total_pages == 2)
controller.poll(1)
assert(sent[#sent] == prefix .. "2|state|1")
assert(controller.send("connect", {host = "ok.test", port = 7, password = "a|ä"}))
local request = prefix .. "3|connect|ok.test|7|617cc3a4"
assert(sent[#sent] == request)
now = 0.6
controller.poll(0)
assert(sent[#sent] == request)
inbound[1] = prefix .. "3|state|select_ship|||1077,BBS-493|0|1"
state = controller.poll(0)
assert(state.status == "select_ship" and state.ships[1].index == 1077)
now = 1.2
controller.poll(0)
assert(sent[#sent] == prefix .. "4|state|0")
assert(not sent[#sent]:find("617cc3a4", 1, true))
assert(controller.send("cancel", {}))
assert(sent[#sent] == prefix .. "5|cancel")
inbound[1] = prefix .. "5|state|idle||ok.test,7||0|1"
controller.poll(0)
assert(controller.send("delete", {host = "ok.test", port = 7}))
assert(sent[#sent] == prefix .. "6|delete|ok.test|7")
inbound[1] = prefix .. "6|state|idle||||0|1"
assert(#controller.poll(0).servers == 0)
now = 2
assert(controller.flight_status() == "idle")
inbound[1] = prefix .. "7|state|joined||||0|1"
local status, received_at = controller.flight_status()
assert(status == "joined" and received_at == now)
now = 3
assert(controller.flight_status() == "joined")
inbound[1] = prefix .. "8|state|disconnected||||0|1"
assert(controller.flight_status() == "disconnected")
now = 7
assert(controller.flight_status() == nil, "expired local replies must not confirm a disconnect")
