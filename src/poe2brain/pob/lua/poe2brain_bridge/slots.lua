-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(methods, runtime, engine, stats)
	local MAX_HISTORY = 5
	local slots = {}
	local activeSlot = "main"

	engine.resetEngineToNewBuild("main")
	slots["main"] = {
		name = "main",
		packed = engine.packXml(engine.saveEngineToXML()),
		rev = 1,
		undoStack = {},
		redoStack = {},
	}

	local function setSlotXml(slotEntry, xmlText, syncTag)
		slotEntry.packed = engine.packXml(xmlText)
		slotEntry.syncTag = syncTag
	end

	local function getSlotXml(slotEntry)
		return engine.unpackXml(slotEntry.packed)
	end

	local function normalizeSlotName(params, key)
		local s = params and params[key or "slot"]
		if s == nil or s == "" then
			return activeSlot
		end
		s = tostring(s)
		if not s:match("^[%w_%-%.\128-\255]+$") then
			error("Invalid slot name '" .. s .. "' (use alphanumeric, _, -, .)", 0)
		end
		return s
	end

	local function ensureSlot(slotName, createIfMissing)
		if slotName == activeSlot and slots[slotName] then
			return slots[slotName]
		end
		-- Save outgoing active slot as compact compressed XML before tearing down active Build
		if activeSlot and slots[activeSlot] then
			setSlotXml(slots[activeSlot], engine.saveEngineToXML(), slots[activeSlot].syncTag)
		end
		if not slots[slotName] then
			if createIfMissing == false then
				error("Unknown slot '" .. tostring(slotName) .. "'", 0)
			end
			engine.resetEngineToNewBuild(slotName)
			slots[slotName] = {
				name = slotName,
				packed = engine.packXml(engine.saveEngineToXML()),
				rev = 1,
				undoStack = {},
				redoStack = {},
			}
			activeSlot = slotName
			return slots[slotName]
		end
		local targetXml = getSlotXml(slots[slotName])
		engine.loadEngineFromXML(targetXml, slotName)
		targetXml = nil
		activeSlot = slotName
		collectgarbage("collect")
		return slots[slotName]
	end

	local function pushUndoSnapshot(slotEntry)
		local snap = engine.packXml(engine.saveEngineToXML())
		table.insert(slotEntry.undoStack, snap)
		if #slotEntry.undoStack > MAX_HISTORY then
			table.remove(slotEntry.undoStack, 1)
		end
		slotEntry.redoStack = {}
	end

	local function finalizeSlotMutation(slotEntry)
		engine.refreshBuild()
		slotEntry.rev = (slotEntry.rev or 1) + 1
		setSlotXml(slotEntry, engine.saveEngineToXML())
	end

	methods.ping = function()
		local slotNames = {}
		for k, _ in pairs(slots) do slotNames[#slotNames + 1] = k end
		table.sort(slotNames)
		return {
			ok = true,
			bridgeVersion = "0.1.0",
			luajitVersion = jit and jit.version or _VERSION,
			zlibVersion = runtime.zlibVer,
			treeVersion = latestTreeVersion,
			bootSeconds = runtime.bootSeconds,
			activeSlot = activeSlot,
			slots = slotNames,
		}
	end

	-- ---- Capability 1: Slot Management ----

	methods.slot_sync_tag = function(params)
		local s = normalizeSlotName(params, "slot")
		local entry = slots[s]
		if entry and params and params.setTag then
			entry.syncTag = tostring(params.setTag)
		end
		return {
			exists = entry ~= nil,
			syncTag = (entry and entry.syncTag) or runtime.dkjson.null,
		}
	end

	methods.list_slots = function()
		if activeSlot and slots[activeSlot] then
			setSlotXml(slots[activeSlot], engine.saveEngineToXML(), slots[activeSlot].syncTag)
		end
		local out = {}
		for name, entry in pairs(slots) do
			out[#out + 1] = {
				slot = name,
				rev = entry.rev or 1,
				isActive = (name == activeSlot),
				undoDepth = #(entry.undoStack or {}),
				redoDepth = #(entry.redoStack or {}),
				xmlBytes = engine.packedXmlBytes(entry.packed),
			}
		end
		table.sort(out, function(a, b) return a.slot < b.slot end)
		return { activeSlot = activeSlot, slots = out }
	end

	methods.snapshot_all_slots = function()
		if activeSlot and slots[activeSlot] then
			setSlotXml(slots[activeSlot], engine.saveEngineToXML())
		end
		local snapSlots = {}
		for name, entry in pairs(slots) do
			local undoXmls = {}
			for i, u in ipairs(entry.undoStack or {}) do
				undoXmls[i] = engine.unpackXml(u)
			end
			local redoXmls = {}
			for i, r in ipairs(entry.redoStack or {}) do
				redoXmls[i] = engine.unpackXml(r)
			end
			snapSlots[name] = {
				xml = getSlotXml(entry),
				rev = entry.rev or 1,
				undoStack = undoXmls,
				redoStack = redoXmls,
			}
		end
		return {
			activeSlot = activeSlot,
			slots = runtime.jsonObj(snapSlots),
		}
	end

	methods.restore_all_slots = function(params)
		if not params or type(params.slots) ~= "table" then
			error("params.slots (map of slot -> {xml, rev}) is required", 0)
		end
		local newSlots = {}
		for name, rawEntry in pairs(params.slots) do
			local sName = tostring(name)
			if type(rawEntry) == "table" and type(rawEntry.xml) == "string" and rawEntry.xml ~= "" then
				local undoPacked = {}
				if type(rawEntry.undoStack) == "table" then
					local startIdx = math.max(1, #rawEntry.undoStack - MAX_HISTORY + 1)
					for i = startIdx, #rawEntry.undoStack do
						undoPacked[#undoPacked + 1] = engine.packXml(rawEntry.undoStack[i])
					end
				end
				local redoPacked = {}
				if type(rawEntry.redoStack) == "table" then
					local startIdx = math.max(1, #rawEntry.redoStack - MAX_HISTORY + 1)
					for i = startIdx, #rawEntry.redoStack do
						redoPacked[#redoPacked + 1] = engine.packXml(rawEntry.redoStack[i])
					end
				end
				newSlots[sName] = {
					name = sName,
					packed = engine.packXml(rawEntry.xml),
					rev = tonumber(rawEntry.rev) or 1,
					undoStack = undoPacked,
					redoStack = redoPacked,
				}
			end
		end
		if not newSlots["main"] then
			engine.resetEngineToNewBuild("main")
			newSlots["main"] = {
				name = "main",
				packed = engine.packXml(engine.saveEngineToXML()),
				rev = 1,
				undoStack = {},
				redoStack = {},
			}
		end
		slots = newSlots
		local targetActive = (params.activeSlot and slots[tostring(params.activeSlot)]) and tostring(params.activeSlot) or "main"
		activeSlot = targetActive
		local activeXml = getSlotXml(slots[activeSlot])
		engine.loadEngineFromXML(activeXml, activeSlot)
		activeXml = nil
		collectgarbage("collect")
		return { ok = true, activeSlot = activeSlot }
	end

	methods.switch_slot = function(params)
		if not params or not params.slot then
			error("params.slot is required", 0)
		end
		local slotName = normalizeSlotName(params, "slot")
		local entry = ensureSlot(slotName, params.createIfMissing ~= false)
		return {
			slot = slotName,
			rev = entry.rev,
			character = stats.extractCharacterInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.clone_slot = function(params)
		if not params or not params.target then
			error("params.target is required", 0)
		end
		local srcName = normalizeSlotName(params, "source")
		local dstName = normalizeSlotName(params, "target")
		if not slots[srcName] then
			error("Source slot '" .. srcName .. "' does not exist", 0)
		end
		if srcName == activeSlot then
			setSlotXml(slots[srcName], engine.saveEngineToXML())
		end
		slots[dstName] = {
			name = dstName,
			packed = slots[srcName].packed,
			rev = 1,
			undoStack = {},
			redoStack = {},
		}
		if dstName == activeSlot and srcName ~= dstName then
			local dstXml = getSlotXml(slots[dstName])
			engine.loadEngineFromXML(dstXml, dstName)
			dstXml = nil
		elseif params.activate then
			if srcName == activeSlot then
				activeSlot = dstName
				if engine.build then engine.build.buildName = dstName end
			else
				ensureSlot(dstName, false)
			end
		end
		return {
			ok = true,
			source = srcName,
			target = dstName,
			activeSlot = activeSlot,
			xmlBytes = engine.packedXmlBytes(slots[dstName].packed),
		}
	end

	methods.copy_main_skill_from_slot = function(params)
		if not params or not params.source then
			error("params.source is required", 0)
		end
		local srcName = normalizeSlotName(params, "source")
		local dstName = normalizeSlotName(params, "target")
		ensureSlot(srcName, false)
		local srcIdx = tonumber(engine.build.mainSocketGroup) or 1
		local saved = {}
		engine.build.skillsTab:Save(saved)
		local srcGroup
		for _, skillSet in ipairs(saved) do
			if tonumber(skillSet.attrib.id) == engine.build.skillsTab.activeSkillSetId then
				srcGroup = skillSet[srcIdx]
				break
			end
		end
		if not srcGroup or srcGroup.attrib.removed or #srcGroup == 0 then
			error("Source slot '" .. srcName .. "' has no main socket group gems", 0)
		end

		local dstEntry = ensureSlot(dstName, true)
		pushUndoSnapshot(dstEntry)
		local skills = engine.build.skillsTab
		local groups = skills.socketGroupList
		local dstIdx = tonumber(engine.build.mainSocketGroup) or 1
		if not groups[dstIdx] then dstIdx = 1 end
		skills:LoadSkill(srcGroup, skills.activeSkillSetId)
		local graft = table.remove(groups)
		groups[dstIdx] = graft
		engine.build.mainSocketGroup = dstIdx
		engine.build.savers.Poe2Brain = nil
		finalizeSlotMutation(dstEntry)
		return {
			ok = true,
			source = srcName,
			target = dstName,
			groupIndex = dstIdx,
			stats = stats.extractStatsTable(),
		}
	end

	local function applyCharacterOptions(params)
		if not params then return end
		local tree = engine.build.spec and engine.build.spec.tree
		if params.className and tree then
			local targetClass = tostring(params.className):lower()
			local matchedCid
			for cid, c in pairs(tree.classes or {}) do
				if type(c) == "table" and c.name and c.name:lower() == targetClass then
					matchedCid = cid
					break
				end
			end
			if not matchedCid then
				error("Unknown PoE2 class '" .. tostring(params.className) .. "'", 0)
			end
			engine.build.spec:SelectClass(matchedCid)
		end
		if params.ascendancy and tree then
			local targetAsc = tostring(params.ascendancy):lower()
			if targetAsc == "none" or targetAsc == "" then
				engine.build.spec:SelectAscendClass(0)
			else
				local c = tree.classes[engine.build.spec.curClassId]
				local matchedAid
				for aid, a in ipairs((c and c.classes) or {}) do
					if (a.name and a.name:lower() == targetAsc) or (a.internalId and a.internalId:lower() == targetAsc) then
						matchedAid = aid
						break
					end
				end
				if not matchedAid then
					-- Also allow matching ascendancy directly without passing className first!
					for cid, cls in pairs(tree.classes or {}) do
						if type(cls) == "table" and cls.classes then
							for aid, a in ipairs(cls.classes) do
								if (a.name and a.name:lower() == targetAsc) or (a.internalId and a.internalId:lower() == targetAsc) then
									engine.build.spec:SelectClass(cid)
									matchedAid = aid
									break
								end
							end
						end
						if matchedAid then break end
					end
				end
				if not matchedAid then
					error("Unknown PoE2 ascendancy '" .. tostring(params.ascendancy) .. "'", 0)
				end
				engine.build.spec:SelectAscendClass(matchedAid)
			end
		end
		if params.level ~= nil then
			local lvl = tonumber(params.level)
			if not lvl or lvl < 1 or lvl > 100 then
				error("Invalid character level (must be 1..100)", 0)
			end
			engine.build.characterLevel = math.floor(lvl)
			engine.build.characterLevelAutoMode = false
		end
		if params.name and params.name ~= "" then
			engine.build.buildName = tostring(params.name)
		end
	end

	methods.reset_slot = function(params)
		local slotName = normalizeSlotName(params, "slot")
		if activeSlot ~= slotName and slots[activeSlot] then
			setSlotXml(slots[activeSlot], engine.saveEngineToXML())
		end
		local prevEntry = slots[slotName]
		local undoStack = prevEntry and prevEntry.undoStack or {}
		if prevEntry and prevEntry.packed then
			local curPacked = (activeSlot == slotName) and engine.packXml(engine.saveEngineToXML()) or prevEntry.packed
			table.insert(undoStack, curPacked)
			if #undoStack > MAX_HISTORY then table.remove(undoStack, 1) end
		end
		engine.resetEngineToNewBuild((params and params.name) or slotName)
		activeSlot = slotName
		applyCharacterOptions(params)
		engine.refreshBuild()
		slots[slotName] = {
			name = slotName,
			packed = engine.packXml(engine.saveEngineToXML()),
			rev = (prevEntry and (prevEntry.rev + 1)) or 1,
			undoStack = undoStack,
			redoStack = {},
		}
		collectgarbage("collect")
		return {
			slot = slotName,
			rev = slots[slotName].rev,
			character = stats.extractCharacterInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.delete_slot = function(params)
		if not params or not params.slot then
			error("params.slot is required", 0)
		end
		local slotName = tostring(params.slot)
		if slotName == "main" then
			error("Cannot delete primary 'main' slot; use reset_slot instead", 0)
		end
		if not slots[slotName] then
			error("Unknown slot '" .. slotName .. "'", 0)
		end
		slots[slotName] = nil
		if activeSlot == slotName then
			local mainXml = getSlotXml(slots["main"])
			engine.loadEngineFromXML(mainXml, "main")
			mainXml = nil
			activeSlot = "main"
		end
		collectgarbage("collect")
		return { ok = true, deleted = slotName, activeSlot = activeSlot }
	end

	methods.undo = function(params)
		local slotName = normalizeSlotName(params, "slot")
		local entry = ensureSlot(slotName, false)
		if #entry.undoStack == 0 then
			error("Nothing to undo in slot '" .. slotName .. "'", 0)
		end
		table.insert(entry.redoStack, engine.packXml(engine.saveEngineToXML()))
		if #entry.redoStack > MAX_HISTORY then
			table.remove(entry.redoStack, 1)
		end
		local prevPacked = table.remove(entry.undoStack)
		local prevXml = engine.unpackXml(prevPacked)
		engine.loadEngineFromXML(prevXml, slotName)
		prevXml = nil
		entry.packed = prevPacked
		entry.rev = entry.rev + 1
		collectgarbage("collect")
		return {
			slot = slotName,
			rev = entry.rev,
			undoDepth = #entry.undoStack,
			redoDepth = #entry.redoStack,
			character = stats.extractCharacterInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.redo = function(params)
		local slotName = normalizeSlotName(params, "slot")
		local entry = ensureSlot(slotName, false)
		if #entry.redoStack == 0 then
			error("Nothing to redo in slot '" .. slotName .. "'", 0)
		end
		table.insert(entry.undoStack, engine.packXml(engine.saveEngineToXML()))
		if #entry.undoStack > MAX_HISTORY then
			table.remove(entry.undoStack, 1)
		end
		local nextPacked = table.remove(entry.redoStack)
		local nextXml = engine.unpackXml(nextPacked)
		engine.loadEngineFromXML(nextXml, slotName)
		nextXml = nil
		entry.packed = nextPacked
		entry.rev = entry.rev + 1
		collectgarbage("collect")
		return {
			slot = slotName,
			rev = entry.rev,
			undoDepth = #entry.undoStack,
			redoDepth = #entry.redoStack,
			character = stats.extractCharacterInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	local function replaceSlotBuild(slotName, loadBuild, errorPrefix, syncTag)
		local previousXml, previousName = engine.saveEngineToXML(), engine.build.buildName
		local ok, importedXml = pcall(function()
			loadBuild()
			return engine.saveEngineToXML()
		end)
		if not ok then
			engine.loadEngineFromXML(previousXml, previousName)
			error(errorPrefix .. ": " .. tostring(importedXml), 0)
		end
		if activeSlot ~= slotName then setSlotXml(slots[activeSlot], previousXml, slots[activeSlot] and slots[activeSlot].syncTag) end
		local entry = slots[slotName]
		if entry then
			local prevPacked = (activeSlot == slotName) and engine.packXml(previousXml) or entry.packed
			if prevPacked then
				table.insert(entry.undoStack, prevPacked)
				if #entry.undoStack > MAX_HISTORY then
					table.remove(entry.undoStack, 1)
				end
			end
			entry.redoStack = {}
			entry.rev = (entry.rev or 1) + 1
		else
			entry = {
				name = slotName,
				packed = nil,
				rev = 1,
				undoStack = {},
				redoStack = {},
			}
			slots[slotName] = entry
		end
		activeSlot = slotName
		setSlotXml(entry, importedXml, syncTag)
		collectgarbage("collect")
		return {
			slot = slotName,
			rev = entry.rev,
			character = stats.extractCharacterInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	return {
		MAX_HISTORY = MAX_HISTORY,
		applyCharacterOptions = applyCharacterOptions,
		ensureSlot = ensureSlot,
		finalizeSlotMutation = finalizeSlotMutation,
		getSlotXml = getSlotXml,
		normalizeSlotName = normalizeSlotName,
		pushUndoSnapshot = pushUndoSnapshot,
		replaceSlotBuild = replaceSlotBuild,
		setSlotXml = setSlotXml,
	}
end
