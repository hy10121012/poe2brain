-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(methods, runtime, engine, stats, slots)
	local function padBase64(b64)
		local rem = #b64 % 4
		if rem > 0 then
			b64 = b64 .. string.rep("=", 4 - rem)
		end
		return b64
	end

	-- Build reverse map for GGG .build passive stringId -> nodeId on a spec
	local function buildStringIdMap(spec)
		local map = {}
		for nodeId, node in pairs(spec.nodes or {}) do
			if type(node) == "table" and node.stringId and type(nodeId) == "number" and nodeId < 65536 then
				map[node.stringId] = nodeId
				map[node.stringId:lower()] = nodeId
			end
		end
		return map
	end

	local function parseAdditionalTextLevelQuality(text, isSupport)
		local lvl = isSupport and 1 or 20
		local qual = 0
		if type(text) == "string" and text ~= "" then
			local lMatch = text:match("[Ll]evel%s+(%d+)")
			if lMatch then lvl = tonumber(lMatch) or lvl end
			local qMatch = text:match("(%d+)%%%s+[Qq]uality")
			if qMatch then qual = tonumber(qMatch) or qual end
		end
		return lvl, qual
	end

	local function reconstructItemRawFromBuildNote(noteText)
		if type(noteText) ~= "string" or noteText == "" then
			return nil
		end
		if noteText:match("^%s*Rarity:%s*%a+") or noteText:match("\nRarity:%s*%a+") then
			return noteText
		end
		-- Reconstruct from BuildExportPoE2.ItemAdditionalText PoE2 markup:
		-- e.g. "<rare>{<b>{Storm Spire\nAttuned Wand}}\n<crafted>{+80 to maximum Mana}..."
		local rarity = "RARE"
		local firstTag = noteText:match("^<([^>]+)>")
		if firstTag then
			local low = firstTag:lower()
			if low:find("unique") or low:find("af6025") or low:find("175,96,37") then
				rarity = "UNIQUE"
			elseif low:find("magic") or low:find("8888ff") or low:find("136,136,255") then
				rarity = "MAGIC"
			elseif low:find("normal") or low:find("c8c8c8") then
				rarity = "NORMAL"
			end
		end
		local cleaned = noteText
		-- Repeatedly unwrap <tag>{inner} from innermost braces outward.
		local changed = true
		local guard = 0
		while changed and guard < 20 do
			local nextStr, count = cleaned:gsub("<[^>]+>{([^{}]*)}", "%1")
			changed = (count > 0)
			cleaned = nextStr
			guard = guard + 1
		end
		cleaned = cleaned:gsub("<[^>]+>", ""):gsub("[{}]", "")
		local lines = {}
		for line in cleaned:gmatch("[^\r\n]+") do
			local trimmed = line:match("^%s*(.-)%s*$")
			if trimmed ~= "" then
				lines[#lines + 1] = trimmed
			end
		end
		if #lines == 0 then
			return nil
		end
		-- Check whether line 1 or line 2 is a known PoE2 base item
		local baseIdx = nil
		for i = 1, math.min(3, #lines) do
			if engine.build.data.itemBases[lines[i]] then
				baseIdx = i
				break
			end
		end
		if not baseIdx then
			return nil
		end
		local outLines = { "Rarity: " .. rarity }
		if baseIdx == 1 then
			if rarity == "RARE" or rarity == "UNIQUE" then
				outLines[#outLines + 1] = "Imported Item"
			end
			outLines[#outLines + 1] = lines[1]
		else
			outLines[#outLines + 1] = lines[1]
			outLines[#outLines + 1] = lines[baseIdx]
		end
		outLines[#outLines + 1] = "Implicits: 0"
		for i = baseIdx + 1, #lines do
			outLines[#outLines + 1] = lines[i]
		end
		return table.concat(outLines, "\n")
	end

	local function selectImportedSkillGroup(index)
		local group = engine.build.skillsTab.socketGroupList[index]
		if not group or group.enabled == false or not group.displaySkillList or #group.displaySkillList == 0 then
			error("Choose an enabled skill group from skill_groups (requested " .. tostring(index) .. ")", 0)
		end
		local saved = engine.build.savers.Poe2Brain
		engine.rememberSourceSkillGroup(saved and saved.sourceSocketGroup or engine.build.mainSocketGroup, true)
		engine.build.mainSocketGroup = index
		engine.refreshBuild()
		if (stats.extractStatsTable().EffectiveDPS or 0) <= 0 and #group.displaySkillList > 1 then
			local origMainActive = group.mainActiveSkill or 1
			local bestSub, bestSubDps = origMainActive, 0
			for subIdx = 1, #group.displaySkillList do
				group.mainActiveSkill = subIdx
				group.mainActiveSkillCalcs = subIdx
				engine.refreshBuild()
				local subDps = stats.safeNum(stats.extractStatsTable().EffectiveDPS, 0)
				if subDps > bestSubDps then
					bestSubDps = subDps
					bestSub = subIdx
				end
			end
			group.mainActiveSkill = bestSub
			group.mainActiveSkillCalcs = bestSub
			engine.refreshBuild()
		end
		if engine.build.calcsTab.mainEnv.mainSocketGroup ~= index then
			error("PoB2 could not calculate the requested skill group " .. tostring(index), 0)
		end
	end

	local function autoResolveMainSocketGroupIfZeroDps()
		if not engine.build or not engine.build.skillsTab or not engine.build.calcsTab then
			return
		end
		local curStats = stats.extractStatsTable()
		if (curStats.EffectiveDPS or 0) > 0 then
			return
		end
		local groups = engine.build.skillsTab.socketGroupList or {}
		if #groups <= 1 then
			return
		end
		local okCalc, calcFunc = pcall(function()
			return engine.build.calcsTab:GetMiscCalculator()
		end)
		if not okCalc or type(calcFunc) ~= "function" then
			return
		end
		local bestIdx = nil
		local bestDps = 0
		for idx, grp in ipairs(groups) do
			if grp and grp.enabled ~= false and grp.source ~= "Explode" and type(grp.gemList) == "table" and #grp.gemList > 0 then
				local okRun, candOut = pcall(calcFunc, { mainSocketGroup = idx })
				if okRun and type(candOut) == "table" then
					local st = stats.extractStatsTable(candOut)
					local d = tonumber(st.EffectiveDPS) or 0
					if d > bestDps then
						bestDps = d
						bestIdx = idx
					end
				end
			end
		end
		if bestIdx and bestIdx ~= engine.build.mainSocketGroup then
			if not (engine.build.savers.Poe2Brain and engine.build.savers.Poe2Brain.sourceSocketGroup) then
				engine.rememberSourceSkillGroup(engine.build.mainSocketGroup)
			end
			engine.build.mainSocketGroup = bestIdx
			engine.refreshBuild()
		end
	end

	-- Some character exporters retain the rune item IDs but omit the Chakra coordinates.
	-- Recover native RuneSlots when every legal placement gives the same modifiers; otherwise
	-- preserve the character import and surface the unplaced Chakra runes for confirmation.
	local function restoreChakraRunes(itemSet, items, runeItems, itemsTab)
		local runes, occupied = {}, {}
		for index = #itemSet, 1, -1 do
			local node = itemSet[index]
			local attr = node.attrib
			if node.elem == "Slot" and attr.name == "Chakra" and attr.itemId ~= "0" then
				local item = items[attr.itemId]
				local runeName
				if item and item[1] then
					for line in item[1]:gmatch("[^\r\n]+") do
						local name = line:match("^%s*(.-)%s*$")
						if data.itemMods.Runes[name] then runeName = name break end
					end
				end
				table.insert(runes, 1, runeName or ("Chakra item #" .. tostring(attr.itemId)))
				if item then runeItems[item] = true end
				table.remove(itemSet, index)
			elseif node.elem == "RuneSlot" and itemsTab.runeSlots[attr.slotName] then
				occupied[attr.slotName] = (attr.runeName or "None") ~= "None"
			end
		end
		if #runes == 0 then return false, nil end

		for _, name in ipairs(runes) do
			if not data.itemMods.Runes[name] then
				return true, runes
			end
		end

		local assignment, effects = {}, {}
		local solution, signature, ambiguous = nil, nil, false
		local function place(index)
			if ambiguous then return end
			if index > #runes then
				local sorted = { unpack(effects) }
				table.sort(sorted)
				local key = table.concat(sorted, "\n")
				if signature and signature ~= key then
					ambiguous = true
					return
				end
				if not solution then solution, signature = { unpack(assignment) }, key end
				return
			end
			local triedGroup = {}
			for _, slotName in ipairs(itemsTab.runeSlotOrder) do
				local slotGroup = slotName:gsub(" #%d+$", "")
				if not occupied[slotName] and not triedGroup[slotGroup] then
					for _, rune in ipairs(itemsTab.runeSlots[slotName].list) do
						if rune.name == runes[index] then
							triedGroup[slotGroup] = true
							assignment[index], effects[index] = slotName, rune.name .. ":" .. rune.slot
							occupied[slotName] = true
							place(index + 1)
							occupied[slotName] = nil
							if ambiguous then return end
						end
					end
				end
			end
		end
		place(1)
		if ambiguous or not solution then
			return true, runes
		end
		for index, name in ipairs(runes) do
			table.insert(itemSet, { elem = "RuneSlot", attrib = { slotName = solution[index], runeName = name } })
		end
		return true, nil
	end

	local function normalizeCharacterRunes(document)
		local changed = false
		local unplaced = {}
		for _, section in ipairs(document[1]) do
			if section.elem == "Items" then
				local items, runeItems = {}, {}
				for _, node in ipairs(section) do
					if node.elem == "Item" then items[node.attrib.id] = node end
				end
				for _, node in ipairs(section) do
					if node.elem == "ItemSet" then
						local didChange, skipped = restoreChakraRunes(node, items, runeItems, engine.build.itemsTab)
						if didChange then changed = true end
						if skipped then
							for _, r in ipairs(skipped) do unplaced[#unplaced + 1] = r end
						end
					end
				end
				for index = #section, 1, -1 do
					if runeItems[section[index]] then table.remove(section, index) end
				end
			end
		end
		return changed, (#unplaced > 0 and unplaced or nil)
	end

	methods.load_build_xml = function(params)
		if not params or type(params.xml) ~= "string" or params.xml == "" then
			error("params.xml (non-empty XML string) is required", 0)
		end
		local document, err = common.xml.ParseXML(params.xml)
		if err then
			error("Invalid PoB2 XML: " .. err, 0)
		end
		if not document[1] or document[1].elem ~= "PathOfBuilding2" then
			error("Expected a Path of Exile 2 build with a <PathOfBuilding2> root element.", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		local xml = params.xml
		local didNormalize, unplacedChakra = normalizeCharacterRunes(document)
		if didNormalize then xml = assert(common.xml.ComposeXML(document[1])) end
		return slots.replaceSlotBuild(slotName, function()
			engine.loadEngineFromXML(xml, params.name or slotName)
			if unplacedChakra then
				engine.setPoe2BrainMeta({ unplacedChakraRunes = unplacedChakra })
			end
			if params.skillGroup then
				selectImportedSkillGroup(params.skillGroup)
			elseif not (engine.build.savers.Poe2Brain and engine.build.savers.Poe2Brain.confirmed) then
				autoResolveMainSocketGroupIfZeroDps()
			end
		end, "Could not load PoB2 build", params.syncTag)
	end

	methods.export_build_xml = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		local xml = engine.build:SaveDB("xml-export")
		return { slot = slotName, xml = xml, xmlBytes = #xml }
	end

	methods.load_build_code = function(params)
		if not params or type(params.code) ~= "string" or params.code == "" then
			error("params.code (PoB2 share code) is required", 0)
		end
		local cleaned = params.code:gsub("%s+", "")
		if cleaned:match("^https?://") then
			error("params.code looks like a URL; fetch the raw share code first and pass the base64url string", 0)
		end
		local stdB64 = padBase64(cleaned:gsub("%-", "+"):gsub("_", "/"))
		local compressed = runtime.base64.decode(stdB64)
		if not compressed or #compressed == 0 then
			error("Failed to base64-decode PoB2 share code", 0)
		end
		local xmlText, infErr = runtime.realInflate(compressed)
		if not xmlText then
			error("Failed to inflate PoB2 share code into valid XML: " .. tostring(infErr), 0)
		end
		return methods.load_build_xml({
			slot = params.slot,
			xml = xmlText,
			name = params.name,
			skillGroup = params.skillGroup,
		})
	end

	methods.export_build_code = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		local xmlText = engine.build:SaveDB("code")
		local compressed = runtime.realDeflate(xmlText, false)
		local code = runtime.base64.encode(compressed):gsub("%+", "-"):gsub("/", "_")
		return {
			slot = slotName,
			code = code,
			codeLength = #code,
			xmlBytes = #xmlText,
		}
	end

	methods.export_ggg_build = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		local metadata = {
			name = (params and params.name) or engine.build.buildName or "Unnamed Build",
			author = (params and params.author) or "poe2brain",
			description = (params and params.description) or "",
			useGeneratedItemText = (params == nil or params.useGeneratedItemText ~= false),
		}
		local selection = {
			specIndex = engine.build.treeTab.activeSpec,
			skillSetId = engine.build.skillsTab.activeSkillSetId,
			itemSetId = engine.build.itemsTab.activeItemSetId,
		}
		-- Guard against upstream BuildExportPoE2.lua:155 `gem.gemData?.grantedEffect.support`
		-- nil-deref when a legacy/unresolved gem has gem.gemData == nil.
		local savedGemLists = {}
		local skillSet = engine.build.skillsTab.skillSets[selection.skillSetId]
		if skillSet and skillSet.socketGroupList then
			for gIdx, grp in ipairs(skillSet.socketGroupList) do
				if grp.gemList then
					savedGemLists[gIdx] = grp.gemList
					local filtered = {}
					for _, g in ipairs(grp.gemList) do
						if g.gemData and g.gemData.grantedEffect then
							filtered[#filtered + 1] = g
						end
					end
					grp.gemList = filtered
				end
			end
		end
		local okExp, jsonStr, exportErr = pcall(runtime.BuildExportPoE2.Export, engine.build, metadata, selection)
		local tbl = okExp and jsonStr and runtime.BuildExportPoE2.BuildTable(engine.build, metadata, selection) or nil
		if skillSet and skillSet.socketGroupList then
			for gIdx, origList in pairs(savedGemLists) do
				skillSet.socketGroupList[gIdx].gemList = origList
			end
		end
		if not okExp then
			error("BuildExportPoE2 threw error: " .. tostring(jsonStr), 0)
		end
		if not jsonStr then
			error("BuildExportPoE2 failed: " .. tostring(exportErr), 0)
		end
		return {
			slot = slotName,
			json = jsonStr,
			build = tbl,
		}
	end

	local function parsePlannerEquipment(doc)
		local slotMap = {}
		for slotName, mapping in pairs(engine.build.data.buildFileInventorySlotMap) do
			local key = mapping.id .. ":" .. (mapping.slot_x or 0) .. ":" .. (mapping.slot_y or 0)
			slotMap[key] = slotName
		end
		local gear, occupied, unresolved = {}, {}, {}
		for _, field in ipairs({ "inventory_slots", "items" }) do
			local hints = doc[field] or {}
			if type(hints) ~= "table" or (#hints == 0 and next(hints)) then
				error("Expected an array of equipment slots in .build field " .. field, 0)
			end
			for index, hint in ipairs(hints) do
				local id = hint.inventory_id or (field .. "[" .. index .. "]")
				local key = id .. ":" .. (hint.slot_x or 0) .. ":" .. (hint.slot_y or 0)
				local slotName = slotMap[key]
				local text = reconstructItemRawFromBuildNote(hint.additional_text)
				local item = text and new("Item"):Item(text)
				if not (slotName and engine.build.itemsTab.slots[slotName] and item and item.base) or occupied[slotName] then
					table.insert(unresolved, id)
				else
					occupied[slotName] = true
					table.insert(gear, { slot = slotName, item = item, note = hint.additional_text })
				end
			end
		end
		return gear, unresolved
	end

	local function loadPlannerBuild(doc, params, slotName, gear)
		engine.resetEngineToNewBuild(doc.name or slotName)

		if doc.ascendancy and doc.ascendancy ~= "" then
			pcall(slots.applyCharacterOptions, { ascendancy = doc.ascendancy })
		end
		if params.className or params.level then
			slots.applyCharacterOptions({ className = params.className, level = params.level, name = doc.name })
		elseif doc.name and doc.name ~= "" then
			engine.build.buildName = tostring(doc.name)
		end

		-- 1. Allocate passives
		local importedPassives = 0
		if type(doc.passives) == "table" then
			local stringMap = buildStringIdMap(engine.build.spec)
			for _, p in ipairs(doc.passives) do
				local sid = type(p) == "string" and p or (type(p) == "table" and p.id)
				local wset = type(p) == "table" and tonumber(p.weapon_set) or nil
				local nodeId = sid and (stringMap[sid] or stringMap[tostring(sid):lower()])
				if nodeId and engine.build.spec.nodes[nodeId] then
					local node = engine.build.spec.nodes[nodeId]
					node.alloc = true
					if wset and wset > 0 then
						node.allocMode = wset
					end
					engine.build.spec.allocNodes[nodeId] = node
					importedPassives = importedPassives + 1
				end
			end
			engine.build.spec:BuildAllDependsAndPaths()
		end

		-- 2. Populate skills & support_skills
		local importedSkills = 0
		if type(doc.skills) == "table" then
			engine.build.skillsTab.socketGroupList = {}
			for sIdx, sk in ipairs(doc.skills) do
				if type(sk) == "table" and sk.id then
					local activeData = engine.findGemDataByIdentifier(sk.id)
					if activeData then
						local actLvl, actQual = parseAdditionalTextLevelQuality(sk.additional_text, false)
						local gemList = {
							{
								nameSpec = activeData.name or "",
								gemId = activeData.id,
								gemData = activeData,
								level = actLvl,
								quality = actQual,
								enabled = true,
							},
						}
						for _, sup in ipairs(sk.support_skills or {}) do
							local supId = type(sup) == "string" and sup or (type(sup) == "table" and sup.id)
							local supText = type(sup) == "table" and sup.additional_text or nil
							local supData = engine.findGemDataByIdentifier(supId)
							if supData then
								local supLvl, supQual = parseAdditionalTextLevelQuality(supText, true)
								gemList[#gemList + 1] = {
									nameSpec = supData.name or "",
									gemId = supData.id,
									gemData = supData,
									level = supLvl,
									quality = supQual,
									enabled = true,
								}
							end
						end
						local group = {
							label = activeData.name or "",
							enabled = true,
							includeInFullDPS = (sIdx == 1),
							mainActiveSkill = 1,
							gemList = gemList,
						}
						table.insert(engine.build.skillsTab.socketGroupList, group)
						engine.build.skillsTab:ProcessSocketGroup(group)
						importedSkills = importedSkills + 1
					end
				end
			end
			if #engine.build.skillsTab.socketGroupList > 0 then
				engine.build.mainSocketGroup = 1
			end
		end

		for _, entry in ipairs(gear) do
			engine.build.itemsTab.activeItemSet[entry.slot].note = entry.note
			engine.build.itemsTab:AddItem(entry.item, true)
			engine.build.itemsTab.slots[entry.slot]:SetSelItemId(entry.item.id)
		end
		engine.refreshBuild()
		for _, entry in ipairs(gear) do
			local tab = engine.build.itemsTab
			if tab.slots[entry.slot].selItemId ~= entry.item.id or not tab:IsItemValidForSlot(entry.item, entry.slot) then
				error("Planner item '" .. entry.item.name .. "' cannot be equipped in " .. entry.slot, 0)
			end
		end
		return importedPassives, importedSkills
	end

	methods.load_ggg_build = function(params)
		if not params or (not params.json and not params.build) then
			error("params.json (GGG .build JSON string) or params.build (object) is required", 0)
		end
		local doc = params.build
		if type(doc) ~= "table" then
			local decoded, _, decErr = runtime.dkjson.decode(tostring(params.json))
			if not decoded or type(decoded) ~= "table" then
				error("Invalid GGG .build JSON: " .. tostring(decErr or "expected JSON object"), 0)
			end
			doc = decoded
		end

		local gear, unresolved = parsePlannerEquipment(doc)
		local slotName = slots.normalizeSlotName(params, "slot")
		local importedPassives, importedSkills
		local result = slots.replaceSlotBuild(slotName, function()
			importedPassives, importedSkills = loadPlannerBuild(doc, params, slotName, gear)
			if #unresolved > 0 then
				engine.setPoe2BrainMeta({ unresolvedEquipment = unresolved })
			end
			if params.skillGroup then selectImportedSkillGroup(params.skillGroup) end
		end, "Could not load planner build")
		result.importedPassives = importedPassives
		result.importedSkills = importedSkills
		result.importedItems = #gear
		result.unresolvedEquipment = unresolved
		return result
	end

	methods.import_ggg_character_json = function(params)
		if type(params) ~= "table" or type(params.characterJson) ~= "string" or params.characterJson == "" then
			error("params.characterJson is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		local decoded, _, decErr = runtime.dkjson.decode(params.characterJson)
		if type(decoded) ~= "table" then
			error("Invalid GGG character JSON: " .. tostring(decErr or "decode failed"), 0)
		end
		local charData = type(decoded.character) == "table" and decoded.character or decoded
		if type(charData.class) ~= "string" or type(charData.level) ~= "number" then
			error("GGG character JSON is missing its class or level", 0)
		end
		-- GGG omits empty character sections; the native importer iterates those tables.
		charData.jewels = charData.jewels or {}
		charData.equipment = charData.equipment or {}
		charData.skills = charData.skills or {}
		charData.league = charData.league or ""
		charData.passives = charData.passives or { hashes = {}, specialisations = {}, skill_overrides = {}, jewel_data = {} }
		charData.passives.quest_stats = charData.passives.quest_stats or {}
		-- PoB's ImportItem consumes the deprecated numeric frame, including for socketed jewels.
		local frameTypes = { Normal = 0, Magic = 1, Rare = 2, Unique = 3, Relic = 9 }
		local function setItemFrames(items)
			for _, item in ipairs(items) do
				item.frameType = item.frameType or frameTypes[item.frameTypeId] or frameTypes[item.rarity]
				if item.socketedItems then setItemFrames(item.socketedItems) end
			end
		end
		setItemFrames(charData.equipment)
		setItemFrames(charData.jewels)
		local result = slots.replaceSlotBuild(slotName, function()
			engine.resetEngineToNewBuild(params.name or charData.name or slotName)
			engine.build.importTab:ImportPassiveTreeAndJewels(charData)
			engine.build.calcsTab:BuildOutput()
			engine.build.importTab:ImportItemsAndSkills(charData)
			engine.refreshBuild()
		end, "Could not import GGG character")
		return result.stats
	end
end
