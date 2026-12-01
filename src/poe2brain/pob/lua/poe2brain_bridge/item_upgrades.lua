-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(methods, runtime, engine, stats, slots)
	-- Build lookup of TradeSiteStats id -> text for human-readable stat weight output.
	local tradeStatTextById
	local function getTradeStatTextMap()
		if tradeStatTextById then
			return tradeStatTextById
		end
		tradeStatTextById = {}
		local stats = runtime.tradeHelpers.getTradeStats() or {}
		for _, cat in ipairs(stats) do
			for _, entry in ipairs(cat.entries or {}) do
				if entry.id and entry.text then
					tradeStatTextById[entry.id] = entry.text
				end
			end
		end
		return tradeStatTextById
	end

	-- Default blank PoE2 base item per slot so empty slots still support TradeQueryGenerator.
	local DEFAULT_SLOT_BASES = {
		["Weapon 1"] = "Attuned Wand",
		["Weapon 2"] = "Hallowed Focus",
		["Weapon 1 Swap"] = "Attuned Wand",
		["Weapon 2 Swap"] = "Hallowed Focus",
		["Helmet"] = "Twig Circlet",
		["Body Armour"] = "Hexer's Robe",
		["Gloves"] = "Torn Gloves",
		["Boots"] = "Straw Sandals",
		["Amulet"] = "Amber Amulet",
		["Ring 1"] = "Gold Ring",
		["Ring 2"] = "Gold Ring",
		["Ring 3"] = "Gold Ring",
		["Belt"] = "Rawhide Belt",
		["Flask 1"] = "Lesser Life Flask",
		["Flask 2"] = "Lesser Mana Flask",
		["Charm 1"] = "Thawing Charm",
		["Charm 2"] = "Staunching Charm",
		["Charm 3"] = "Grounding Charm",
	}

	local function collectSwapWarnings(newOut, item)
		local warnings = {}
		if stats.safeNum(newOut.SpiritUnreserved, 0) < 0 then
			warnings[#warnings + 1] = string.format("Insufficient Spirit after swap (SpiritUnreserved = %.0f)", stats.safeNum(newOut.SpiritUnreserved, 0))
		end
		if item and item.requirements then
			local reqStr = tonumber(item.requirements.strMod or item.requirements.str) or 0
			local reqDex = tonumber(item.requirements.dexMod or item.requirements.dex) or 0
			local reqInt = tonumber(item.requirements.intMod or item.requirements.int) or 0
			if reqStr > stats.safeNum(newOut.Str, 0) then
				warnings[#warnings + 1] = string.format("Unmet Strength requirement (%d required, %.0f available)", reqStr, stats.safeNum(newOut.Str, 0))
			end
			if reqDex > stats.safeNum(newOut.Dex, 0) then
				warnings[#warnings + 1] = string.format("Unmet Dexterity requirement (%d required, %.0f available)", reqDex, stats.safeNum(newOut.Dex, 0))
			end
			if reqInt > stats.safeNum(newOut.Int, 0) then
				warnings[#warnings + 1] = string.format("Unmet Intelligence requirement (%d required, %.0f available)", reqInt, stats.safeNum(newOut.Int, 0))
			end
		end
		for _, elem in ipairs({ "Fire", "Cold", "Lightning" }) do
			local r = stats.safeNum(newOut[elem .. "Resist"], 0)
			if r < 75 then
				warnings[#warnings + 1] = string.format("%s Resistance uncapped (%.0f%% < 75%%)", elem, r)
			end
		end
		return warnings
	end

	methods.measure_budget_combination = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, false)
		local original = slots.getSlotXml(entry)
		local ok, result = pcall(function()
			local tabs = engine.build.itemsTab
			local expected, purchased, details = {}, {}, {}
			for _, ctrl in ipairs(tabs.orderedSlots) do
				if ctrl.selItemId ~= 0 then expected[ctrl.slotName] = ctrl.selItemId end
			end
			for _, offer in ipairs(params.items) do
				local ctrl = tabs.slots[offer.slot]
				if not ctrl then return { rejection = "incompatible_slot" } end
				local parsed, item = pcall(function() return new("Item"):Item(offer.itemText) end)
				if not parsed or not item.base then return { rejection = "invalid_item" } end
				local level = math.max(item.requirements.level or 0, offer.requiredLevel or 0)
				if level > engine.build.characterLevel then return { rejection = "level_requirement" } end
				tabs:AddItem(item, true)
				ctrl:SetSelItemId(item.id)
				expected[offer.slot], purchased[offer.slot] = item.id, item
				details[offer.slot] = { requiredLevel = level, label = item.name }
			end
			engine.refreshBuild()
			local env = engine.build.calcsTab.mainEnv
			for name, item in pairs(purchased) do
				local ctrl = tabs.slots[name]
				if not ctrl or not tabs:IsItemValidForSlot(item, name) then
					return { rejection = "incompatible_slot" }
				end
				local utility = item.type == "Flask" or item.type == "Charm"
				if (ctrl.weaponSet and ctrl.weaponSet ~= env.weaponSet)
					or (utility and not env.itemSlotIndex[item])
					or (not utility and not env.player.itemList[(name:gsub(" Swap", ""))]) then
					return { rejection = "inactive_slot" }
				end
			end
			for name, id in pairs(expected) do
				local ctrl = tabs.slots[name]
				if not ctrl or ctrl.selItemId ~= id then return { rejection = "displaced_equipment" } end
			end
			return { items = details, stats = stats.extractStatsTable(), character = stats.extractCharacterInfo(),
				skills = stats.extractSkillsInfo(), tree = stats.extractTreeInfo() }
		end)
		engine.loadEngineFromXML(original, slotName)
		if not ok then error(result, 0) end
		return result
	end

	local function evalSingleCandidateItem(entry, index)
		if type(entry) ~= "table" or type(entry.itemText) ~= "string" or entry.itemText == "" then
			return {
				ok = false,
				index = index,
				id = (type(entry) == "table" and entry.id) or tostring(index),
				error = "itemText is required",
			}
		end
		local okParse, item = pcall(function() return new("Item"):Item(entry.itemText) end)
		if not okParse or not item or not item.base then
			return {
				ok = false,
				index = index,
				id = entry.id or tostring(index),
				label = entry.label or runtime.dkjson.null,
				error = "Could not parse PoE2 item base or text: " .. tostring(not okParse and item or "unknown base"),
			}
		end
		local okSlot, targetSlot = pcall(engine.resolveCompatibleSlot, item, entry.targetSlot)
		if not okSlot then
			return {
				ok = false,
				index = index,
				id = entry.id or tostring(index),
				label = entry.label or runtime.dkjson.null,
				itemName = item.name,
				baseName = item.baseName,
				error = tostring(targetSlot),
			}
		end

		local slotCtrl = engine.build.itemsTab.slots[targetSlot]
		local curItem = (slotCtrl and slotCtrl.selItemId and slotCtrl.selItemId ~= 0) and engine.build.itemsTab.items[slotCtrl.selItemId] or nil

		local calcFunc, baseOut = engine.build.calcsTab:GetMiscCalculator()
		local newOut
		-- The tooltip treats unlisted weapon types as two-handed, including one-handed sceptres.
		local weaponType = data.weaponTypeInfo[item.type]
		local losesOffhand = targetSlot:match("^Weapon 1") and item.base.tags.onehand and not (weaponType and weaponType.oneHand)
		if (slotCtrl.nodeId and curItem) or losesOffhand then
			newOut = engine.measureEquippedReplacement(targetSlot, item)
		else
			newOut = calcFunc({ repSlotName = targetSlot, repItem = item }, true)
		end
		local comp = stats.buildStatComparison(baseOut, newOut)
		local warnings = collectSwapWarnings(newOut, item)

		return {
			ok = true,
			index = index,
			id = entry.id or tostring(index),
			label = entry.label or item.name or tostring(index),
			targetSlot = targetSlot,
			candidate = {
				name = item.name or "",
				baseName = item.baseName or "",
				type = item.type or "",
				rarity = item.rarity or "RARE",
			},
			equipped = curItem and {
				name = curItem.name or "",
				baseName = curItem.baseName or "",
				rarity = curItem.rarity or "NORMAL",
			} or runtime.dkjson.null,
			before = comp.before,
			after = comp.after,
			delta = comp.delta,
			pctChange = comp.pctChange,
			warnings = warnings,
		}
	end

	methods.diff_item = function(params)
		if not params or type(params.itemText) ~= "string" then
			error("params.itemText is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		runtime.checkParentAlive()
		local res = evalSingleCandidateItem(params, 1)
		if not res.ok then
			error(res.error, 0)
		end
		res.slot = slotName
		return res
	end

	methods.diff_items_batch = function(params)
		if not params or type(params.items) ~= "table" then
			error("params.items (array of {id?, label?, targetSlot?, itemText}) is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		local t0 = os.clock()
		local results = {}
		local validRanked = {}
		local sortMetric = (params.sortBy and tostring(params.sortBy)) or "EffectiveDPS"

		for i, entry in ipairs(params.items) do
			runtime.checkParentAlive()
			local r = evalSingleCandidateItem(entry, i)
			results[#results + 1] = r
			if r.ok then
				validRanked[#validRanked + 1] = {
					id = r.id,
					index = r.index,
					label = r.label,
					targetSlot = r.targetSlot,
					score = stats.safeNum(r.delta[sortMetric], stats.safeNum(r.delta.EffectiveDPS, 0)),
					effectiveDpsDelta = r.delta.EffectiveDPS,
					effectiveDpsPct = r.pctChange.EffectiveDPS,
					totalEhpDelta = r.delta.TotalEHP,
					totalEhpPct = r.pctChange.TotalEHP,
					warningCount = #r.warnings,
				}
			end
		end
		collectgarbage("collect")

		table.sort(validRanked, function(a, b) return a.score > b.score end)
		local elapsedMs = (os.clock() - t0) * 1000.0
		return {
			slot = slotName,
			count = #results,
			sortBy = sortMetric,
			elapsedMs = elapsedMs,
			results = results,
			ranking = validRanked,
		}
	end

	methods.slot_resistance_floors = function(params)
		slots.ensureSlot(slots.normalizeSlotName(params, "slot"), false)
		local calc, equipped = engine.build.calcsTab:GetMiscCalculator()
		local empty = calc({ repSlotName = params.targetSlot })
		local floors = {}
		for _, element in ipairs({ "Fire", "Cold", "Lightning", "Chaos" }) do
			local stat = element .. "Resist"
			local floor = empty[stat] < equipped[stat] and equipped[stat] - empty[stat .. "Total"] or 0
			floors[element:lower()] = math.max(0, floor)
		end
		return floors
	end

	methods.slot_stat_weights = function(params)
		if not params or not params.targetSlot then
			error("params.targetSlot (e.g. 'Weapon 1', 'Ring 1', 'Body Armour', 'Amulet') is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)

		local targetSlot = tostring(params.targetSlot)
		local slotCtrl = engine.build.itemsTab.slots[targetSlot]
		if not slotCtrl then
			error("Unknown equipment slot '" .. targetSlot .. "'", 0)
		end

		-- Normalize statWeights list
		local mainOut = engine.build.calcsTab and engine.build.calcsTab.mainOutput
		local hasFullDps = stats.safeNum(mainOut and mainOut.FullDPS, 0) > 0
		local getStat = data.powerStatList.GetFromOutput
		local mainStats = stats.extractStatsTable(mainOut)
		local actor = mainStats.EffectiveDPSSource == "minion" and mainOut.Minion or mainOut
		local fallbackDpsStat = stats.actorDpsStat(actor)
		local dpsStat = { stat = hasFullDps and "FullDPS" or fallbackDpsStat }
		local statWeights = {}
		if type(params.statWeights) == "table" and #params.statWeights > 0 then
			for _, sw in ipairs(params.statWeights) do
				local st = tostring(sw.stat or "FullDPS")
				if st == "EffectiveDPS" then st = "FullDPS" end
				if st == "FullDPS" and not hasFullDps then st = fallbackDpsStat end
				statWeights[#statWeights + 1] = {
					stat = st,
					weightMult = tonumber(sw.weightMult or sw.weight) or 1.0,
				}
			end
		else
			statWeights[1] = { stat = hasFullDps and "FullDPS" or fallbackDpsStat, weightMult = 1.0 }
		end

		-- If targetSlot is currently empty, temporarily insert a zero-mod white item so
		-- TradeQueryGenerator:StartQuery resolves itemCategory cleanly, then remove it after!
		local tempItemObj = nil
		local origSelItemId = slotCtrl.selItemId or 0
		if origSelItemId == 0 and not targetSlot:find("^Jewel") then
			local baseName = params.baseName or DEFAULT_SLOT_BASES[targetSlot]
			if not baseName then
				error("Slot '" .. targetSlot .. "' is empty; pass params.baseName (e.g. 'Gold Ring')", 0)
			end
			local tempItem = new("Item"):Item("Rarity: NORMAL\nSlot Probe\n" .. baseName .. "\nImplicits: 0")
			if not tempItem or not tempItem.base then
				error("Invalid params.baseName '" .. tostring(baseName) .. "'", 0)
			end
			engine.build.itemsTab:AddItem(tempItem, true)
			tempItemObj = tempItem
			slotCtrl.selItemId = tempItem.id
		end

		local t0 = os.clock()
		local capturedQuery, capturedErr
		local qg

		local okRun, runErr = pcall(function()
			qg = new("TradeQueryGenerator"):TradeQueryGenerator({ itemsTab = engine.build.itemsTab })
			local statusMap = { securable = 1, available = 2, onlineleague = 3, online = 4, any = 5 }
			qg.tradeTypeIndex = statusMap[tostring(params.statusOption or "available")] or 2
			qg.requesterCallback = function(_, qTable, errMsg)
				capturedQuery = qTable
				capturedErr = errMsg
			end

			local options = {
				statWeights = statWeights,
				jewelType = params.jewelType or "Base",
				includeCorrupted = params.includeCorrupted == true,
				includeRunes = params.includeRunes == true,
				includeMirrored = params.includeMirrored == true,
				sockets = tonumber(params.sockets) or 0,
				maxLevel = tonumber(params.maxLevel) or nil,
				maxPrice = tonumber(params.maxPrice) or nil,
				maxPriceType = (type(params.maxPriceType) == "string" and params.maxPriceType ~= "") and params.maxPriceType or nil,
			}
			qg:StartQuery(slotCtrl, options)
			if qg.calcContext and type(qg.calcContext.calcFunc) == "function" then
				local context = qg.calcContext
				local rawCalcFunc = context.calcFunc
				local blank = rawCalcFunc({ repSlotName = slotCtrl.slotName, repItem = context.testItem })
				local blankDps, blankEhp = getStat(blank, dpsStat, true), blank.TotalEHP
				local buildDps, buildEhp = getStat(context.baseOutput, dpsStat, true), context.baseOutput.TotalEHP
				local dpsDelta, ehpDelta
				-- PoB marks a trade ID immediately after probing it and appending its accepted weight.
				setmetatable(qg.alreadyWeightedMods, { __newindex = function(marked, id, value)
					local weight = qg.modWeights[#qg.modWeights]
					if weight and weight.tradeModId == id then
						local roll = weight.meanStatDiff / weight.weight
						weight.dpsPerUnit = dpsDelta / roll
						weight.ehpPerUnit = ehpDelta / roll
					end
					rawset(marked, id, value)
				end })
				local fastAmuletNodeOpts = { requirementsItems = true, requirementsGems = true, skills = true }
				qg.calcContext.calcFunc = function(override, useFullDPS, fastOpts)
					if fastOpts == nil and type(override) == "table" and override.addNodes and not override.repSlotName then
						local anyGrantedSkill = false
						for nd, _ in pairs(override.addNodes) do
							if type(nd) == "table" and nd.grantedSkills then
								anyGrantedSkill = true
								break
							end
						end
						if not anyGrantedSkill then
							fastOpts = fastAmuletNodeOpts
						end
					end
					local output = rawCalcFunc(override, useFullDPS, fastOpts)
					dpsDelta = getStat(output, dpsStat, true) - (override.addNodes and buildDps or blankDps)
					ehpDelta = stats.safeNum(output.TotalEHP) - stats.safeNum(override.addNodes and buildEhp or blankEhp)
					return output
				end
			end
			while qg.calcContext and qg.calcContext.co do
				runtime.checkParentAlive()
				qg:OnFrame()
			end
			engine.closeAllPopups()
		end)

		-- Clean up temporary probe item if we inserted one
		if tempItemObj then
			slotCtrl.selItemId = origSelItemId
			engine.build.itemsTab:DeleteItem(tempItemObj, true)
			engine.closeAllPopups()
		end

		if not okRun then
			qg = nil
			collectgarbage("collect")
			error("TradeQueryGenerator failed: " .. tostring(runErr), 0)
		end

		local statTextMap = getTradeStatTextMap()
		local topN = tonumber(params.topN) or 35
		local weightsOut = {}
		local rawWeights = (qg and qg.modWeights) or {}
		local totalWeightedMods = #rawWeights
		local itemCategoryStr = qg and qg.calcContext and qg.calcContext.itemCategoryQueryStr or runtime.dkjson.null
		for i = 1, math.min(topN, totalWeightedMods) do
			local w = rawWeights[i]
			local signedWeight = (w.invert == true) and (-1 * w.weight) or w.weight
			local hash = w.tradeModId:match("^explicit%.stat_(%d+)$")
			local explicitMod = hash and qg.modData.Explicit[hash]
			local roll = explicitMod and explicitMod[qg.calcContext.itemCategory]
			weightsOut[#weightsOut + 1] = {
				rank = i,
				tradeModId = w.tradeModId,
				text = statTextMap[w.tradeModId] or w.tradeModId,
				weight = signedWeight,
				meanStatDiff = w.meanStatDiff,
				rollMin = roll and roll.min,
				rollMax = roll and roll.max,
				dpsPerUnit = w.dpsPerUnit,
				ehpPerUnit = w.ehpPerUnit,
			}
		end
		qg, rawWeights = nil, nil
		collectgarbage("collect")

		local tradePayload = capturedQuery and {
			query = capturedQuery,
			sort = { ["statgroup.0"] = "desc" },
		} or runtime.dkjson.null
		local equipped = engine.build.itemsTab.items[origSelItemId]
		local weapon = equipped and equipped.base.weapon and equipped.weaponData[slotCtrl.slotNum]

		return {
			slot = slotName,
			targetSlot = targetSlot,
			itemCategory = itemCategoryStr,
			equippedPhysicalDps = weapon and weapon.PhysicalDPS,
			totalWeightedMods = totalWeightedMods,
			elapsedMs = (os.clock() - t0) * 1000.0,
			warning = capturedErr or runtime.dkjson.null,
			weights = weightsOut,
			trade2Payload = tradePayload,
		}
	end
end
