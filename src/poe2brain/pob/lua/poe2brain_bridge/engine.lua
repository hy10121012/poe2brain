-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(runtime)
	local engine = { build = runtime.mainObj.modes["BUILD"] }

	local function closeAllPopups()
		while runtime.mainObj.popups and runtime.mainObj.popups[1] do
			runtime.mainObj:ClosePopup()
		end
	end

	local function packXml(xmlText)
		local raw = tostring(xmlText or "")
		if runtime.hasZlib and #raw > 0 then
			local ok, compressed = pcall(runtime.realDeflate, raw, false)
			if ok and compressed then
				return { z = compressed, len = #raw }
			end
		end
		return { raw = raw, len = #raw }
	end

	local function unpackXml(packed)
		if type(packed) == "string" then
			return packed
		end
		if type(packed) ~= "table" then
			return ""
		end
		if packed.raw ~= nil then
			return packed.raw
		end
		if packed.z ~= nil then
			return runtime.realInflate(packed.z)
		end
		return ""
	end

	local function packedXmlBytes(packed)
		if type(packed) == "table" and type(packed.len) == "number" then
			return packed.len
		end
		if type(packed) == "string" then
			return #packed
		end
		return 0
	end

	local function teardownActiveBuild()
		closeAllPopups()
		if GlobalCache and GlobalCache.cachedData then
			wipeGlobalCache()
		end
		if runtime.mainObj.onFrameFuncs then
			wipeTable(runtime.mainObj.onFrameFuncs)
		end
		local b = runtime.mainObj.modes["BUILD"]
		if b then
			b.unsaved = false
			b.abortSave = true
			pcall(function()
				if b.Shutdown then b:Shutdown() end
			end)
			runtime.mainObj.mode = nil
			if b.controls then wipeTable(b.controls) end
			if b.xmlSectionList then wipeTable(b.xmlSectionList) end
			b.calcsTab = nil
			b.itemsTab = nil
			b.treeTab = nil
			b.skillsTab = nil
			b.configTab = nil
			b.importTab = nil
			b.partyTab = nil
			b.compareTab = nil
			b.notesTab = nil
			b.spec = nil
			b.savers = nil
			b.legacyLoaders = nil
			b.sidebarBreakdownData = nil
			b.breakdownInputs = nil
		end
		engine.build = nil
		collectgarbage("collect")
	end

	local function refreshBuild()
		engine.build = runtime.mainObj.modes["BUILD"]
		-- Keep viewMode off "TREE" so OnFrame skips treeTab:Draw and Calcs:getMiscCalculator
		-- respects useFullDPS == false instead of forcing calcFullDPS on every node pass!
		engine.build.viewMode = "NOTES"
		engine.build.modFlag = true
		engine.build.buildFlag = true
		runCallback("OnFrame")
		closeAllPopups()
	end

	local function resetEngineToNewBuild(buildName)
		teardownActiveBuild()
		runtime.mainObj:SetMode("BUILD", false, buildName or "Unnamed Build")
		runCallback("OnFrame")
		closeAllPopups()
		engine.build = runtime.mainObj.modes["BUILD"]
		engine.build.viewMode = "NOTES"
		collectgarbage("collect")
	end

	local function splitPipeList(raw)
		if not raw or raw == "" then return nil end
		local out = {}
		for part in tostring(raw):gmatch("[^|]+") do
			out[#out + 1] = part
		end
		return #out > 0 and out or nil
	end

	local function joinPipeList(list)
		if type(list) ~= "table" or #list == 0 then return nil end
		return table.concat(list, "|")
	end

	local function setPoe2BrainMeta(fields)
		local cur = engine.build.savers.Poe2Brain or {}
		for k, v in pairs(fields) do
			cur[k] = v
		end
		cur.Save = function(self, node)
			node.attrib = {
				sourceSocketGroup = self.sourceSocketGroup and tostring(self.sourceSocketGroup) or nil,
				confirmed = self.confirmed and "true" or nil,
				unresolvedEquipment = joinPipeList(self.unresolvedEquipment),
				unplacedChakraRunes = joinPipeList(self.unplacedChakraRunes),
				ambiguousGrantedSkills = joinPipeList(self.ambiguousGrantedSkills),
			}
		end
		if cur.sourceSocketGroup or cur.confirmed or cur.unresolvedEquipment or cur.unplacedChakraRunes or cur.ambiguousGrantedSkills then
			engine.build.savers.Poe2Brain = cur
		else
			engine.build.savers.Poe2Brain = nil
		end
	end

	local function rememberSourceSkillGroup(index, confirmed)
		setPoe2BrainMeta({ sourceSocketGroup = index, confirmed = confirmed })
	end

	local function bindImportedGrantedSkills()
		local skills = engine.build.skillsTab
		local groups = skills.socketGroupList
		local grants, claimed, ambiguousNames, ambiguousSeen = {}, {}, {}, {}
		for _, group in ipairs(groups) do
			if group.sourceItem or group.sourceNode then
				local name = group.gemList[1].nameSpec
				grants[name] = grants[name] or {}
				table.insert(grants[name], group)
			end
		end
		local function recordAmbiguous(name)
			if not ambiguousSeen[name] then
				ambiguousSeen[name] = true
				ambiguousNames[#ambiguousNames + 1] = name
			end
		end
		for _, group in ipairs(groups) do
			local gem = group.gemList[1]
			local effect = gem and data.skills[gem.skillId]
			if not group.source and gem and grants[gem.nameSpec] then
				if not gem.skillId or (effect and (effect.fromItem or effect.fromTree)) then
					local matched, isAmbiguous = nil, false
					for _, source in ipairs(grants[gem.nameSpec]) do
						if (not gem.skillId or gem.skillId == source.gemList[1].skillId) and (not group.slot or group.slot == source.slot)
							and ((group.set1 ~= false and source.set1 ~= false) or (group.set2 ~= false and source.set2 ~= false)) then
							if matched then
								isAmbiguous = true
								break
							end
							matched = source
						end
					end
					if matched and not isAmbiguous then
						if not gem.skillId then
							for _, entry in pairs(data.gems) do
								if entry.name == gem.nameSpec and not (entry.grantedEffect.fromItem or entry.grantedEffect.fromTree) then
									isAmbiguous = true
									break
								end
							end
						end
						if isAmbiguous or claimed[matched] or #matched.gemList ~= 1 then
							recordAmbiguous(gem.nameSpec)
						else
							claimed[matched] = group
						end
					elseif isAmbiguous then
						recordAmbiguous(gem.nameSpec)
					end
				else
					recordAmbiguous(gem.nameSpec)
				end
			end
		end
		if #ambiguousNames > 0 then
			setPoe2BrainMeta({ ambiguousGrantedSkills = ambiguousNames })
		end
		if not next(claimed) then return end
		local originals = {}
		for i, group in ipairs(groups) do originals[i] = claimed[group] or group end
		for source, group in pairs(claimed) do
			group.source, group.slot = source.source, source.slot
			group.gemList[1].skillId = source.gemList[1].skillId
			group.gemList[1].level = source.gemList[1].level
			skills:ProcessSocketGroup(group)
		end
		for i = #groups, 1, -1 do
			if claimed[groups[i]] then table.remove(groups, i) end
		end
		local remap = {}
		for i, group in ipairs(originals) do remap[i] = isValueInArray(groups, group) end
		engine.build.mainSocketGroup = remap[engine.build.mainSocketGroup]
		engine.build.calcsTab.input.skill_number = remap[engine.build.calcsTab.input.skill_number]
		skills.displayGroup = claimed[skills.displayGroup] or skills.displayGroup
		refreshBuild()
		return remap
	end

	local function loadEngineFromXML(xmlText, buildName)
		teardownActiveBuild()
		runtime.mainObj:SetMode("BUILD", false, buildName or "Imported Build", xmlText)
		runCallback("OnFrame")
		closeAllPopups()
		engine.build = runtime.mainObj.modes["BUILD"]
		engine.build.viewMode = "NOTES"
		local remap = bindImportedGrantedSkills()
		local savedGroup, sourceGroup, confirmed, unresolvedEq, unplacedChakra, ambiguousGrants
		for _, node in ipairs(engine.build.xmlSectionList) do
			if node.elem == "Build" then
				savedGroup = tonumber(node.attrib.mainSkillIndex) or tonumber(node.attrib.mainSocketGroup)
			elseif node.elem == "Poe2Brain" then
				sourceGroup = tonumber(node.attrib.sourceSocketGroup)
				confirmed = node.attrib.confirmed == "true"
				unresolvedEq = splitPipeList(node.attrib.unresolvedEquipment)
				unplacedChakra = splitPipeList(node.attrib.unplacedChakraRunes)
				ambiguousGrants = splitPipeList(node.attrib.ambiguousGrantedSkills)
			end
		end
		sourceGroup = sourceGroup or savedGroup
		if remap and sourceGroup then sourceGroup = remap[sourceGroup] end
		local keepSource = (sourceGroup and (confirmed or sourceGroup ~= engine.build.mainSocketGroup)) and sourceGroup or nil
		if keepSource or unresolvedEq or unplacedChakra or ambiguousGrants then
			local cur = engine.build.savers.Poe2Brain or {}
			setPoe2BrainMeta({
				sourceSocketGroup = keepSource,
				confirmed = confirmed or nil,
				unresolvedEquipment = unresolvedEq or cur.unresolvedEquipment,
				unplacedChakraRunes = unplacedChakra or cur.unplacedChakraRunes,
				ambiguousGrantedSkills = ambiguousGrants or cur.ambiguousGrantedSkills,
			})
		end
		collectgarbage("collect")
	end

	local function saveEngineToXML()
		engine.build = runtime.mainObj.modes["BUILD"]
		return engine.build:SaveDB("slot-snapshot")
	end

	local function resolveCompatibleSlot(item, explicitSlot)
		if explicitSlot and explicitSlot ~= "" then
			if not engine.build.itemsTab.slots[explicitSlot] then
				error("Unknown equipment slot '" .. tostring(explicitSlot) .. "'", 0)
			end
			return explicitSlot
		end
		local okP, primary = pcall(function() return item:GetPrimarySlot() end)
		if okP and primary and engine.build.itemsTab.slots[primary] then
			return primary
		end
		for _, slotCtrl in ipairs(engine.build.itemsTab.orderedSlots or {}) do
			if engine.build.itemsTab:IsItemValidForSlot(item, slotCtrl.slotName) then
				return slotCtrl.slotName
			end
		end
		error("Could not auto-detect compatible slot for item base '" .. tostring(item.baseName) .. "'", 0)
	end

	-- Build reverse map for GGG .build gem gameId/name -> gemData
	local gemLookupCache
	local function findGemDataByIdentifier(ident)
		if not ident or ident == "" then
			return nil
		end
		if not gemLookupCache then
			gemLookupCache = { byGameId = {}, byName = {}, byId = {} }
			for gemId, gemData in pairs(engine.build.data.gems or {}) do
				gemLookupCache.byId[gemId] = gemData
				gemLookupCache.byId[gemId:lower()] = gemData
				if gemData.gameId then
					gemLookupCache.byGameId[gemData.gameId] = gemData
					gemLookupCache.byGameId[gemData.gameId:lower()] = gemData
				end
				if gemData.name then
					gemLookupCache.byName[gemData.name:lower()] = gemData
				end
			end
		end
		local low = tostring(ident):lower()
		return gemLookupCache.byGameId[ident]
			or gemLookupCache.byGameId[low]
			or gemLookupCache.byId[ident]
			or gemLookupCache.byId[low]
			or gemLookupCache.byName[low]
			or gemLookupCache.byName[low .. " iii"]
			or gemLookupCache.byName[low .. " ii"]
			or gemLookupCache.byName[low .. " i"]
	end

	local function measureEquippedReplacement(slotName, item)
		local saved, name = saveEngineToXML(), engine.build.buildName
		local ok, result = pcall(function()
			engine.build.itemsTab:AddItem(item, true)
			engine.build.itemsTab.slots[slotName]:SetSelItemId(item.id)
			refreshBuild()
			return engine.build.calcsTab.mainOutput
		end)
		loadEngineFromXML(saved, name)
		if not ok then error(result, 0) end
		return result
	end

	engine.closeAllPopups = closeAllPopups
	engine.findGemDataByIdentifier = findGemDataByIdentifier
	engine.loadEngineFromXML = loadEngineFromXML
	engine.measureEquippedReplacement = measureEquippedReplacement
	engine.packedXmlBytes = packedXmlBytes
	engine.packXml = packXml
	engine.refreshBuild = refreshBuild
	engine.rememberSourceSkillGroup = rememberSourceSkillGroup
	engine.resetEngineToNewBuild = resetEngineToNewBuild
	engine.resolveCompatibleSlot = resolveCompatibleSlot
	engine.saveEngineToXML = saveEngineToXML
	engine.setPoe2BrainMeta = setPoe2BrainMeta
	engine.unpackXml = unpackXml
	return engine
end
