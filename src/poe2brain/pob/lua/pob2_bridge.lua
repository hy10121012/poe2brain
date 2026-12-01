-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
-- pob2_bridge.lua
-- Persistent headless PathOfBuilding-PoE2 JSON-RPC 2.0 bridge over stdin/stdout.
--
-- Capabilities:
--   1. Named build slots ("main", "ref", "candidate", ...) + switch/clone/reset/delete/undo/redo
--   2. Import/export of PoB2 share codes (eN... zlib/gzip wbits=15/47 via FFI libz), raw XML,
--      and official GGG PoE2 BuildPlanner (.build JSON via Modules.BuildExportPoE2)
--   3. Full PoE2 stats extraction (FullDPS, TotalDPS, TotalEHP, Life/ES/Mana, Spirit reserved/total,
--      Resistances, Armour/Evasion/Deflection/Block, MaxHits, active skills/supports, passives, gear)
--   4. Dewatering / PoB-warrior audit (snapshot config + flasks/charms, attribute each unsustainable
--      buff/charge/shock/customMod/non-Pinnacle boss setting, compute sustainable Pinnacle stats,
--      restore original state losslessly)
--   5. Single & batch non-destructive candidate item upgrade diffs via CalcsTab:GetMiscCalculator()
--   6. Passive node add/remove diff & top reachable unallocated notables ranking
--   7. TradeQueryGenerator marginal stat weights & ready-to-POST trade2 weighted search JSON per slot

local stdout = io.stdout
local stderr = io.stderr

local function logStderr(...)
	local n = select("#", ...)
	local parts = {}
	for i = 1, n do
		parts[i] = tostring((select(i, ...)))
	end
	stderr:write(table.concat(parts, "\t"), "\n")
	stderr:flush()
end

-- Reserve stdout strictly for newline-delimited JSON-RPC frames.
_G.print = logStderr

-- Tune LuaJIT GC aggressively BEFORE loading PoB2 TreeData / ModCache so dead startup
-- parse tables are collected incrementally instead of inflating the OS heap watermark.
collectgarbage("setpause", 110)
collectgarbage("setstepmul", 300)

local ffi = require("ffi")

if ffi.os == "Windows" then
	ffi.cdef[[
int _chdir(const char *path);
char *_getcwd(char *buf, int size);
void *OpenProcess(uint32_t dwDesiredAccess, int bInheritHandle, uint32_t dwProcessId);
uint32_t WaitForSingleObject(void *hHandle, uint32_t dwMilliseconds);
int CloseHandle(void *hObject);
]]
else
	ffi.cdef[[
int chdir(const char *path);
char *getcwd(char *buf, size_t size);
int getppid(void);

struct pob2_pollfd {
	int   fd;
	short events;
	short revents;
};
int poll(struct pob2_pollfd *fds, unsigned int nfds, int timeout);
long read(int fd, void *buf, size_t count);
]]
end

ffi.cdef[[
typedef struct pob2_z_stream_s {
	const uint8_t *next_in;
	unsigned int   avail_in;
	unsigned long  total_in;
	uint8_t       *next_out;
	unsigned int   avail_out;
	unsigned long  total_out;
	const char    *msg;
	void          *state;
	void          *zalloc;
	void          *zfree;
	void          *opaque;
	int            data_type;
	unsigned long  adler;
	unsigned long  reserved;
} pob2_z_stream;

int deflateInit2_(pob2_z_stream *strm, int level, int method, int windowBits, int memLevel, int strategy, const char *version, int stream_size);
int deflate(pob2_z_stream *strm, int flush);
int deflateEnd(pob2_z_stream *strm);
int inflateInit2_(pob2_z_stream *strm, int windowBits, const char *version, int stream_size);
int inflate(pob2_z_stream *strm, int flush);
int inflateEnd(pob2_z_stream *strm);
const char *zlibVersion(void);
]]

local checkParentAlive
if ffi.os == "Windows" then
	local parentHandle = nil
	local envPpid = tonumber(os.getenv("POE2BRAIN_PARENT_PID") or "")
	if envPpid and envPpid > 0 then
		local okK, k32 = pcall(ffi.load, "kernel32")
		if okK and k32 then
			local h = k32.OpenProcess(0x00100000, 0, envPpid) -- SYNCHRONIZE
			if h ~= nil then
				parentHandle = { k32 = k32, handle = h }
			end
		end
	end
	checkParentAlive = function()
		if parentHandle ~= nil then
			-- WAIT_TIMEOUT = 0x00000102; any other return means parent exited
			if parentHandle.k32.WaitForSingleObject(parentHandle.handle, 0) ~= 0x00000102 then
				os.exit(0)
			end
		end
	end
else
	local INITIAL_PPID = ffi.C.getppid()
	checkParentAlive = function()
		local curPpid = ffi.C.getppid()
		if curPpid ~= INITIAL_PPID or curPpid <= 1 then
			os.exit(0)
		end
	end
end

-- Resolve sibling bridge modules before PoB switches the process working directory.
local scriptPath = debug.getinfo(1, "S").source:sub(2)
local bridgeDir = scriptPath:match("^(.*[/\\])") or "./"
if not bridgeDir:match("^[/\\]") and not bridgeDir:match("^%a:[/\\]") then
	local cwd = ffi.new("char[32768]")
	local result
	if ffi.os == "Windows" then
		result = ffi.C._getcwd(cwd, ffi.sizeof(cwd))
	else
		result = ffi.C.getcwd(cwd, ffi.sizeof(cwd))
	end
	if result == nil then error("Cannot resolve the PoB2 bridge module directory", 0) end
	bridgeDir = ffi.string(cwd) .. "/" .. bridgeDir
end
do
	local probe = io.open(bridgeDir .. "poe2brain_bridge/engine.lua", "r")
	if probe then
		probe:close()
	else
		local envDir = os.getenv("POB2_BRIDGE_DIR")
		if envDir and envDir ~= "" then
			bridgeDir = envDir:gsub("\\", "/"):gsub("/+$", "") .. "/"
		end
	end
end

-- Allow passing PoB2 src directory via POB2_SRC_DIR or arg[1] if CWD is elsewhere.
local pobSrcDir = os.getenv("POB2_SRC_DIR") or (arg and arg[1])
if pobSrcDir and pobSrcDir ~= "" then
	local rc = (ffi.os == "Windows") and ffi.C._chdir(pobSrcDir) or ffi.C.chdir(pobSrcDir)
	if rc ~= 0 then
		stderr:write("[pob2_bridge] Failed to chdir to POB2_SRC_DIR: " .. tostring(pobSrcDir) .. "\n")
		os.exit(1)
	end
end

package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;" .. package.path

-- Ensure utf8 global is populated (luautf8 C module).
if type(_G.utf8) ~= "table" then
	local okU, utf8Mod = pcall(require, "lua-utf8")
	if not okU then
		okU, utf8Mod = pcall(require, "utf8")
	end
	if okU and type(utf8Mod) == "table" then
		_G.utf8 = utf8Mod
	else
		stderr:write("[pob2_bridge] Missing lua-utf8 C module in LUA_CPATH\n")
		os.exit(1)
	end
end

local dkjson = require("dkjson")

local function jsonObj(tbl)
	tbl = tbl or {}
	if next(tbl) == nil then
		return setmetatable(tbl, { __jsontype = "object" })
	end
	return tbl
end

local function writeFrame(payload)
	local encoded, err = dkjson.encode(payload)
	if not encoded then
		encoded = dkjson.encode({
			jsonrpc = "2.0",
			id = payload and payload.id or dkjson.null,
			error = { code = -32603, message = "JSON encode error: " .. tostring(err) },
		})
	end
	stdout:write(encoded, "\n")
	stdout:flush()
end

-- Load zlib via FFI for PoB2 share codes and Timeless Jewel LUTs.
local function loadZlib()
	local candidates = {}
	local explicit = os.getenv("POB2_ZLIB_PATH")
	if explicit and explicit ~= "" then
		candidates[#candidates + 1] = explicit
	end
	if ffi.os == "Windows" then
		candidates[#candidates + 1] = "../runtime/zlib1.dll"
		candidates[#candidates + 1] = "zlib1"
		candidates[#candidates + 1] = "../runtime/z.dll"
	end
	candidates[#candidates + 1] = "z"
	candidates[#candidates + 1] = "libz.dylib"
	candidates[#candidates + 1] = "libz.so.1"
	candidates[#candidates + 1] = "../runtime/zlib1.dll"
	candidates[#candidates + 1] = "zlib1"
	for _, name in ipairs(candidates) do
		local ok, lib = pcall(ffi.load, name)
		if ok and lib then
			return lib
		end
	end
	return nil
end

local zlib = loadZlib()
local zlibVer = zlib and ffi.string(zlib.zlibVersion()) or "1.2.11"

local function realDeflate(dataStr, isGzip)
	if not zlib then
		error("zlib FFI unavailable", 0)
	end
	local n = #dataStr
	local strm = ffi.new("pob2_z_stream")
	-- _SimpleGraphic.def.lua contract: ZLib header (wbits=15) by default, Gzip (wbits=31) when isGzip=true.
	local wbits = isGzip and (15 + 16) or 15
	local ret = zlib.deflateInit2_(strm, 9, 8, wbits, 8, 0, zlibVer, ffi.sizeof(strm))
	if ret ~= 0 then
		error("deflateInit2_ failed with code " .. tostring(ret), 0)
	end
	local inBuf = ffi.new("uint8_t[?]", n + 1)
	if n > 0 then
		ffi.copy(inBuf, dataStr, n)
	end
	strm.next_in = inBuf
	strm.avail_in = n
	local bufSize = 65536
	local outBuf = ffi.new("uint8_t[?]", bufSize)
	local chunks = {}
	repeat
		strm.next_out = outBuf
		strm.avail_out = bufSize
		ret = zlib.deflate(strm, 4) -- Z_FINISH = 4
		if ret < 0 then
			zlib.deflateEnd(strm)
			error("deflate failed with code " .. tostring(ret), 0)
		end
		local have = bufSize - strm.avail_out
		if have > 0 then
			chunks[#chunks + 1] = ffi.string(outBuf, have)
		end
	until ret == 1 -- Z_STREAM_END = 1
	zlib.deflateEnd(strm)
	-- Pin FFI buffers across the entire zlib C stream lifecycle so LuaJIT GC cannot collect them early!
	if inBuf == nil or outBuf == nil then error("unreachable") end
	return table.concat(chunks)
end

local function realInflate(dataStr)
	if not zlib then
		error("zlib FFI unavailable", 0)
	end
	local n = #dataStr
	local strm = ffi.new("pob2_z_stream")
	-- windowBits = 15 + 32 (47) auto-detects ZLib (0x78..) and Gzip (0x1f 0x8b) headers.
	local ret = zlib.inflateInit2_(strm, 15 + 32, zlibVer, ffi.sizeof(strm))
	if ret ~= 0 then
		ret = zlib.inflateInit2_(strm, -15, zlibVer, ffi.sizeof(strm))
		if ret ~= 0 then
			error("inflateInit2_ failed with code " .. tostring(ret), 0)
		end
	end
	local inBuf = ffi.new("uint8_t[?]", n + 1)
	if n > 0 then
		ffi.copy(inBuf, dataStr, n)
	end
	strm.next_in = inBuf
	strm.avail_in = n
	local bufSize = 65536
	local outBuf = ffi.new("uint8_t[?]", bufSize)
	local chunks = {}
	local iterations = 0
	repeat
		strm.next_out = outBuf
		strm.avail_out = bufSize
		ret = zlib.inflate(strm, 0) -- Z_NO_FLUSH = 0
		if ret ~= 0 and ret ~= 1 then
			zlib.inflateEnd(strm)
			error("inflate failed with code " .. tostring(ret), 0)
		end
		local have = bufSize - strm.avail_out
		if have > 0 then
			chunks[#chunks + 1] = ffi.string(outBuf, have)
		end
		iterations = iterations + 1
		if iterations > 100000 then
			zlib.inflateEnd(strm)
			error("inflate exceeded iteration safety cap", 0)
		end
	until ret == 1 or (strm.avail_in == 0 and (bufSize - strm.avail_out) == 0)
	zlib.inflateEnd(strm)
	-- Pin FFI buffers across the entire zlib C stream lifecycle so LuaJIT GC cannot collect them early!
	if inBuf == nil or outBuf == nil then error("unreachable") end
	return table.concat(chunks)
end

-- Boot PathOfBuilding-PoE2 headless environment.
-- Note: HeadlessWrapper.lua executes _SimpleGraphic.def.lua, which defines no-op Deflate/Inflate,
-- so we pre-load _SimpleGraphic.def.lua, override Deflate/Inflate BEFORE Launch.lua runs OnInit,
-- and leave continuousIntegrationMode false so ModCache.lua loads normally!
local bootT0 = os.clock()
local bootOk, bootErr = pcall(function()
	dofile("_SimpleGraphic.def.lua")
	function GetVirtualScreenSize()
		return 1920, 1080
	end
	_G.Deflate = function(d, isGzip)
		local ok, res = pcall(realDeflate, d, isGzip)
		if ok then return res end
		logStderr("[pob2_bridge] Deflate error:", res)
		return nil, tostring(res)
	end
	_G.Inflate = function(d)
		local ok, res = pcall(realInflate, d)
		if ok then return res end
		logStderr("[pob2_bridge] Inflate error:", res)
		return nil, tostring(res)
	end

	__callbackTable__ = {}
	function runCallback(name, ...)
		if __callbackTable__[name] then
			return __callbackTable__[name](...)
		elseif __mainObject__ and __mainObject__[name] then
			return __mainObject__[name](__mainObject__, ...)
		end
	end

	local origRequire = require
	function require(name)
		if name == "lcurl.safe" then
			return nil
		end
		return origRequire(name)
	end

	checkParentAlive()
	dofile("Launch.lua")
	__mainObject__.continuousIntegrationMode = false
	runCallback("OnInit")
	runCallback("OnFrame")
	if __mainObject__.promptMsg then
		error("PoB2 startup promptMsg: " .. tostring(__mainObject__.promptMsg), 0)
	end
	checkParentAlive()
end)

if not bootOk then
	stderr:write("[pob2_bridge] Boot failed: " .. tostring(bootErr) .. "\n")
	os.exit(1)
end

local bootSeconds = os.clock() - bootT0
local mainObj = __mainObject__.main
mainObj.disableDevAutoSave = true

-- Cancel PoB2's background GUI dropdown coroutine (`LoadItems`) and release unused
-- Unique/Rare GUI template catalogs so subsequent OnFrame calls never parse ~1,500
-- Item instances into memory.
if mainObj.onFrameFuncs then
	mainObj.onFrameFuncs["LoadItems"] = nil
	mainObj.onFrameFuncs["FirstFrame"] = nil
end
if mainObj.uniqueDB then
	if mainObj.uniqueDB.list then wipeTable(mainObj.uniqueDB.list) end
	mainObj.uniqueDB.loading = nil
end
if mainObj.rareDB then
	if mainObj.rareDB.list then wipeTable(mainObj.rareDB.list) end
	mainObj.rareDB.loading = nil
end
if data then
	data.uniques = {}
	data.rares = {}
end
collectgarbage("collect")
collectgarbage("collect")

-- A recursive copy of a ModStore proxy writes through its __newindex into the shared
-- tree. Attribute overrides only need their own node fields and mutable stat lines.
function common.classes.PassiveSpec:SwitchAttributeNode(nodeId, attributeIndex)
	local base = self.tree.nodes[nodeId]
	if base and base.isAttribute then
		local override = copyTableSafe(base, true, true)
		override.__index = override
		self:ReplaceNode(override, base.options[attributeIndex])
		override.sd = copyTable(override.sd, true)
		self.tree:ProcessStats(override)
		self.hashOverrides[nodeId] = override
	end
end

-- Some character exporters count granted skill gems alongside socketed augments.
-- One unknown rune makes PoB infer rune effects from the already-scaled item text.
do
	local parseRaw = common.classes.Item.ParseRaw
	function common.classes.Item:ParseRaw(raw, rarity, highQuality)
		local skillCount = 0
		local hasUnknownAugment = false
		raw = raw:gsub("\n[ \t]*Rune:[ \t]*([^\r\n]+)", function(value)
			local name = value:match("^(.-)%s*$")
			if name ~= "None" and not data.itemMods.Runes[name] then
				if data.gemForBaseName[name:lower()] then
					skillCount = skillCount + 1
					return ""
				end
				hasUnknownAugment = true
			end
		end)
		if skillCount > 0 then
			raw = raw:gsub("\n[ \t]*Sockets:[ \t]*([SJ \t]+)", function(sockets)
				local kept = {}
				for socket in sockets:gmatch("[SJ]") do
					if socket == "S" and skillCount > 0 then
						skillCount = skillCount - 1
					else
						kept[#kept + 1] = socket
					end
				end
				return #kept > 0 and "\nSockets: " .. table.concat(kept, " ") or ""
			end)
		end
		parseRaw(self, raw, rarity, highQuality)
		if hasUnknownAugment then
			-- PoB and the game serialize rune lines with their socket effect already applied.
			for _, line in ipairs(self.runeModLines) do
				line.socketedRuneEffectAlreadyApplied = true
			end
			self:BuildModList()
		end
	end
end
local base64 = require("base64")
local BuildExportPoE2 = require("Modules.BuildExportPoE2")
local tradeHelpers = LoadModule("Classes/TradeHelpers")

package.path = bridgeDir .. "?.lua;" .. package.path
local runtime = {
	BuildExportPoE2 = BuildExportPoE2,
	base64 = base64,
	bootSeconds = bootSeconds,
	checkParentAlive = checkParentAlive,
	configOptionsList = LoadModule("Modules/ConfigOptions"),
	dkjson = dkjson,
	jsonObj = jsonObj,
	mainObj = mainObj,
	realDeflate = realDeflate,
	realInflate = realInflate,
	tradeHelpers = tradeHelpers,
	zlibVer = zlibVer,
	hasZlib = zlib ~= nil,
}
local build = mainObj.modes["BUILD"]
local methods = {}
local engine = require("poe2brain_bridge.engine")(runtime)
local stats = require("poe2brain_bridge.stats")(runtime, engine)
local slots = require("poe2brain_bridge.slots")(methods, runtime, engine, stats)
require("poe2brain_bridge.import_export")(methods, runtime, engine, stats, slots)
require("poe2brain_bridge.character")(methods, runtime, engine, stats, slots)
require("poe2brain_bridge.audit")(methods, runtime, engine, stats, slots)
require("poe2brain_bridge.item_upgrades")(methods, runtime, engine, stats, slots)
require("poe2brain_bridge.passives")(methods, runtime, engine, stats, slots)
require("poe2brain_bridge.breakdown")(methods, runtime, engine, stats, slots)
require("poe2brain_bridge.radius_jewels")(methods, runtime, engine, stats, slots)

-- ---- Batch RPC & Graceful Shutdown ----

methods.call_batch = function(params)
	if not params or type(params.calls) ~= "table" then
		error("params.calls (array of {method, params}) is required", 0)
	end
	local out = {}
	for i, call in ipairs(params.calls) do
		checkParentAlive()
		local mName = call and call.method
		local fn = mName and methods[mName]
		if not fn or mName == "call_batch" then
			out[i] = { ok = false, method = mName or dkjson.null, error = "Unknown or disallowed batch method: " .. tostring(mName) }
		else
			local okC, resOrErr = pcall(fn, call.params or {})
			checkParentAlive()
			if okC then
				out[i] = { ok = true, method = mName, result = resOrErr }
			else
				out[i] = { ok = false, method = mName, error = tostring(resOrErr) }
			end
		end
	end
	return { results = out }
end

local shouldExit = false
methods.shutdown = function()
	shouldExit = true
	return { ok = true }
end

-- Optional startup banner if POB2_READY_BANNER=1 is set
if os.getenv("POB2_READY_BANNER") == "1" then
	writeFrame({
		jsonrpc = "2.0",
		method = "bridge.ready",
		params = methods.ping(),
	})
end

-- ============================================================================
-- Main JSON-RPC 2.0 stdin/stdout Loop (with POSIX poll + getppid orphan guard)
-- ============================================================================

local stdinPendingBuf = ""
local stdinEof = false
local stdinPollFd = (ffi.os ~= "Windows") and ffi.new("struct pob2_pollfd[1]") or nil
local stdinReadBuf = (ffi.os ~= "Windows") and ffi.new("uint8_t[65536]") or nil

local function readStdinLine()
	if ffi.os == "Windows" then
		return io.read("*l")
	end
	while true do
		local nlPos = stdinPendingBuf:find("\n", 1, true)
		if nlPos then
			local line = stdinPendingBuf:sub(1, nlPos - 1)
			if line:sub(-1) == "\r" then
				line = line:sub(1, -2)
			end
			stdinPendingBuf = stdinPendingBuf:sub(nlPos + 1)
			return line
		end
		if stdinEof then
			if stdinPendingBuf ~= "" then
				local tail = stdinPendingBuf
				stdinPendingBuf = ""
				return tail
			end
			return nil
		end

		checkParentAlive()
		stdinPollFd[0].fd = 0
		stdinPollFd[0].events = 1 -- POLLIN
		stdinPollFd[0].revents = 0
		local rc = ffi.C.poll(stdinPollFd, 1, 250)
		checkParentAlive()

		if rc > 0 then
			local n = tonumber(ffi.C.read(0, stdinReadBuf, 65536)) or -1
			if n == 0 then
				stdinEof = true
			elseif n > 0 then
				stdinPendingBuf = stdinPendingBuf .. ffi.string(stdinReadBuf, n)
			else
				local errNo = ffi.errno()
				if errNo ~= 4 and errNo ~= 11 and errNo ~= 35 then
					stdinEof = true
				end
			end
		elseif rc < 0 then
			if ffi.errno() ~= 4 then
				stdinEof = true
			end
		end
	end
end

while not shouldExit do
	checkParentAlive()
	local line = readStdinLine()
	if line == nil then
		stdout:flush()
		stderr:flush()
		os.exit(0)
	end
	checkParentAlive()
	local trimmed = line:match("^%s*(.-)%s*$")
	if trimmed ~= "" then
		local req, _, decErr = dkjson.decode(trimmed)
		if type(req) ~= "table" then
			writeFrame({
				jsonrpc = "2.0",
				id = dkjson.null,
				error = { code = -32700, message = "Parse error: " .. tostring(decErr or "invalid JSON") },
			})
		else
			local reqId = req.id
			if reqId == nil then reqId = dkjson.null end
			local methodName = req.method
			local fn = type(methodName) == "string" and methods[methodName] or nil
			if not fn then
				writeFrame({
					jsonrpc = "2.0",
					id = reqId,
					error = { code = -32601, message = "Method not found: " .. tostring(methodName) },
				})
			else
				local okCall, resOrErr = pcall(fn, req.params or {})
				checkParentAlive()
				if okCall then
					writeFrame({
						jsonrpc = "2.0",
						id = reqId,
						result = resOrErr,
					})
				else
					writeFrame({
						jsonrpc = "2.0",
						id = reqId,
						error = { code = -32000, message = tostring(resOrErr) },
					})
				end
			end
		end
	end
end

stdout:flush()
stderr:flush()
os.exit(0)
