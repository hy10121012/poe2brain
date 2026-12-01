-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(methods, runtime, engine, stats, slots)
	methods.get_build_summary = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, false)
		return {
			slot = slotName,
			rev = entry.rev,
			character = stats.extractCharacterInfo(),
			stats = stats.extractStatsTable(nil, params and params.fields),
			skills = stats.extractSkillsInfo(),
			tree = stats.extractTreeInfo(),
			items = stats.extractItemsInfo(params and params.includeItemRaw == true),
			config = stats.extractConfigInfo(),
		}
	end

	methods.list_classes = function()
		local tree = engine.build.spec.tree
		local out = {}
		for cid, c in pairs(tree.classes or {}) do
			if type(cid) == "number" and type(c) == "table" and c.name then
				local ascs = {}
				for aid, a in ipairs(c.classes or {}) do
					ascs[#ascs + 1] = {
						id = aid,
						name = a.name,
						internalId = a.internalId or runtime.dkjson.null,
					}
				end
				out[#out + 1] = {
					classId = cid,
					name = c.name,
					ascendancies = ascs,
				}
			end
		end
		table.sort(out, function(a, b) return a.classId < b.classId end)
		return { classes = out }
	end

	methods.set_character = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, true)
		slots.pushUndoSnapshot(entry)
		slots.applyCharacterOptions(params)
		slots.finalizeSlotMutation(entry)
		return {
			slot = slotName,
			rev = entry.rev,
			character = stats.extractCharacterInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.equip_item = function(params)
		if not params or type(params.itemText) ~= "string" or params.itemText == "" then
			error("params.itemText is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, true)
		local item = new("Item"):Item(params.itemText)
		if not item or not item.base then
			error("Unrecognized PoE2 item base or malformed item text", 0)
		end
		local targetSlot = engine.resolveCompatibleSlot(item, params.targetSlot)
		if engine.build.itemsTab.slots[targetSlot].nodeId and not engine.build.itemsTab:IsItemValidForSlot(item, targetSlot) then
			error("Item '" .. item.baseName .. "' does not fit passive socket '" .. targetSlot .. "'", 0)
		end
		slots.pushUndoSnapshot(entry)
		engine.build.itemsTab:AddItem(item, true)
		engine.build.itemsTab.slots[targetSlot]:SetSelItemId(item.id)
		if params.active ~= nil then
			engine.build.itemsTab.slots[targetSlot].active = (params.active == true)
		end
		slots.finalizeSlotMutation(entry)
		return {
			ok = true,
			slot = slotName,
			rev = entry.rev,
			equippedSlot = targetSlot,
			itemId = item.id,
			itemName = item.name,
			baseName = item.baseName,
			rarity = item.rarity,
			stats = stats.extractStatsTable(),
		}
	end

	methods.unequip_item = function(params)
		if not params or not params.targetSlot then
			error("params.targetSlot is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, false)
		local ctrl = engine.build.itemsTab.slots[params.targetSlot]
		if not ctrl then
			error("Unknown equipment slot '" .. tostring(params.targetSlot) .. "'", 0)
		end
		slots.pushUndoSnapshot(entry)
		ctrl:SetSelItemId(0)
		slots.finalizeSlotMutation(entry)
		return {
			ok = true,
			slot = slotName,
			rev = entry.rev,
			unequippedSlot = params.targetSlot,
			stats = stats.extractStatsTable(),
		}
	end

	methods.paste_socket_group = function(params)
		if not params or type(params.text) ~= "string" or params.text == "" then
			error("params.text (socket group paste text, e.g. 'Spark 20/20  1\\n') is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, true)
		slots.pushUndoSnapshot(entry)
		engine.build.skillsTab:PasteSocketGroup(params.text)
		local groupIdx = #engine.build.skillsTab.socketGroupList
		local group = engine.build.skillsTab.socketGroupList[groupIdx]
		local unresolvedGems = {}
		if group then
			if params.label then group.label = tostring(params.label) end
			if params.slotName then group.slot = tostring(params.slotName) end
			if params.includeInFullDPS ~= nil then
				group.includeInFullDPS = (params.includeInFullDPS == true)
			elseif groupIdx == 1 then
				group.includeInFullDPS = true
			end
			-- Auto-resolve tiered support names (e.g. "Rapid Casting" -> "Rapid Casting III/II/I")
			local reprocess = false
			for _, gem in ipairs(group.gemList or {}) do
				if not gem.gemData and gem.nameSpec and gem.nameSpec ~= "" then
					local resolved = engine.findGemDataByIdentifier(gem.nameSpec)
					if resolved then
						gem.gemId = resolved.id
						gem.gemData = resolved
						gem.nameSpec = resolved.name or gem.nameSpec
						reprocess = true
					else
						unresolvedGems[#unresolvedGems + 1] = gem.nameSpec
					end
				end
			end
			if reprocess then
				engine.build.skillsTab:ProcessSocketGroup(group)
			end
		end
		if params.setMain or not engine.build.mainSocketGroup or engine.build.mainSocketGroup == 0 then
			engine.build.mainSocketGroup = groupIdx
			engine.build.savers.Poe2Brain = nil
		end
		slots.finalizeSlotMutation(entry)
		return {
			ok = true,
			slot = slotName,
			rev = entry.rev,
			groupIndex = groupIdx,
			unresolvedGems = unresolvedGems,
			skills = stats.extractSkillsInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.set_config = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, true)
		slots.pushUndoSnapshot(entry)
		if params and type(params.values) == "table" then
			for k, v in pairs(params.values) do
				if k == "customMods" then
					local txt = (v == runtime.dkjson.null) and "" or tostring(v)
					stats.setActiveCustomModsText(txt)
				elseif v == runtime.dkjson.null then
					engine.build.configTab.input[k] = nil
				else
					engine.build.configTab.input[k] = v
				end
			end
		end
		if params and type(params.resetKeys) == "table" then
			for _, k in ipairs(params.resetKeys) do
				engine.build.configTab.input[k] = nil
			end
		end
		if params and params.customMods ~= nil then
			local txt = (params.customMods == runtime.dkjson.null) and "" or tostring(params.customMods)
			stats.setActiveCustomModsText(txt)
		end
		engine.build.configTab:BuildModList()
		slots.finalizeSlotMutation(entry)
		return {
			ok = true,
			slot = slotName,
			rev = entry.rev,
			config = stats.extractConfigInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.list_valid_supports = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		local gIdx = tonumber(params and params.groupIndex) or engine.build.mainSocketGroup or 1
		local group = engine.build.skillsTab.socketGroupList[gIdx]
		if not group then
			error("Unknown socket group index " .. tostring(gIdx), 0)
		end
		local activeSkill = group.displaySkillList and group.displaySkillList[group.mainActiveSkill or 1]
		local activeSkillName = (activeSkill and activeSkill.activeEffect and activeSkill.activeEffect.grantedEffect and activeSkill.activeEffect.grantedEffect.name)
			or group.label
			or ("Group " .. tostring(gIdx))
		if not activeSkill then
			return { slot = slotName, groupIndex = gIdx, activeSkillName = activeSkillName, socketedGems = {}, supports = {} }
		end

		local tierFilter = params and params.tier ~= nil and tonumber(params.tier) or nil
		local maxTierFilter = params and params.maxTier ~= nil and tonumber(params.maxTier) or nil
		local includeLineage = (params == nil or params.includeLineage ~= false)
		local excludeLineageConflicts = (params and params.excludeLineageConflicts == true)
		local rankByDps = (params and params.rankByDps == true)
		local topN = params and params.topN ~= nil and tonumber(params.topN) or nil
		local explicitGemSlot = params and params.gemSlot ~= nil and tonumber(params.gemSlot) or nil
		local replaceGemQuery = (params and type(params.replaceGem) == "string" and params.replaceGem ~= "") and params.replaceGem:lower() or nil
		local bestSwap = (params and params.bestSwap == true)
		local warnings = {}

		-- Scan ALL socket groups on character to enforce PoE2 Lineage Support max_copies_per_char = 1
		local lineageElsewhereById = {}
		for otherIdx, otherGrp in ipairs(engine.build.skillsTab.socketGroupList or {}) do
			if otherIdx ~= gIdx and otherGrp.enabled ~= false then
				local otherAct = otherGrp.displaySkillList and otherGrp.displaySkillList[otherGrp.mainActiveSkill or 1]
				local otherLabel = (otherAct and otherAct.activeEffect and otherAct.activeEffect.grantedEffect and otherAct.activeEffect.grantedEffect.name)
					or (otherGrp.label and otherGrp.label ~= "" and otherGrp.label)
					or ("Group " .. tostring(otherIdx))
				for _, g in ipairs(otherGrp.gemList or {}) do
					local gd = g.gemData
					if g.enabled ~= false and gd and gd.id and gd.tags and gd.tags.lineage == true then
						lineageElsewhereById[gd.id] = otherLabel
					end
				end
			end
		end

		local equippedById = {}
		local equippedIdxByFamily = {}
		local socketedGems = {}
		local resolvedReplaceIdx = nil
		local supportOrdinal = 0
		for idx, g in ipairs(group.gemList or {}) do
			local gd = g.gemData
			local isSup = (gd and gd.grantedEffect and gd.grantedEffect.support) and true or false
			local gName = (gd and gd.name) or g.nameSpec or ("Gem " .. tostring(idx))
			if isSup then
				supportOrdinal = supportOrdinal + 1
				if explicitGemSlot and supportOrdinal == explicitGemSlot then
					resolvedReplaceIdx = idx
				end
				if replaceGemQuery and not resolvedReplaceIdx and gName:lower():find(replaceGemQuery, 1, true) then
					resolvedReplaceIdx = idx
				end
			end
			socketedGems[#socketedGems + 1] = {
				gemIndex = idx,
				supportSlot = isSup and supportOrdinal or runtime.dkjson.null,
				name = gName,
				isSupport = isSup,
				supportTier = (gd and tonumber(gd.Tier)) or 0,
				isLineage = (gd and gd.tags and gd.tags.lineage == true) or false,
				enabled = g.enabled ~= false,
			}
			if gd then
				if gd.id then equippedById[gd.id] = idx end
				if gd.gemFamily and isSup then
					equippedIdxByFamily[gd.gemFamily] = idx
				end
			end
		end

		if explicitGemSlot and not resolvedReplaceIdx then
			error("Support slot #" .. tostring(explicitGemSlot) .. " does not exist in socket group " .. tostring(gIdx) .. " (found " .. tostring(supportOrdinal) .. " supports)", 0)
		end

		local supports = {}
		for gemId, gemData in pairs(engine.build.data.gems or {}) do
			if gemData.grantedEffect and gemData.grantedEffect.support then
				local isLineage = (gemData.tags and gemData.tags.lineage == true) or false
				local sTier = tonumber(gemData.Tier) or 0
				local conflictSkill = isLineage and lineageElsewhereById[gemId] or nil
				local keep = true
				if not includeLineage and isLineage then
					keep = false
				elseif excludeLineageConflicts and conflictSkill ~= nil then
					keep = false
				elseif tierFilter ~= nil then
					keep = (sTier == tierFilter) or (includeLineage and isLineage)
				elseif maxTierFilter ~= nil then
					keep = (sTier >= 1 and sTier <= maxTierFilter) or (includeLineage and isLineage)
				end
				if keep then
					local okS, canSup = pcall(calcLib.canGrantedEffectSupportActiveSkill, gemData.grantedEffect, activeSkill)
					if okS and canSup then
						supports[#supports + 1] = {
							_gemData = gemData,
							gemId = gemId,
							gameId = gemData.gameId or runtime.dkjson.null,
							name = gemData.name or gemId,
							supportTier = sTier,
							isLineage = isLineage,
							maxCopiesPerChar = isLineage and 1 or runtime.dkjson.null,
							lineageConflictSkill = conflictSkill or runtime.dkjson.null,
							gemFamily = gemData.gemFamily or runtime.dkjson.null,
							reqStr = tonumber(gemData.reqStr) or 0,
							reqDex = tonumber(gemData.reqDex) or 0,
							reqInt = tonumber(gemData.reqInt) or 0,
							alreadySocketed = equippedById[gemId] ~= nil,
						}
					end
				end
			end
		end

		local baseDpsOut = 0
		local baseManaCost = 0
		local baseSpiritUnres = 0
		if rankByDps and #supports > 0 then
			local calcFunc, calcBase = engine.build.calcsTab:GetMiscCalculator()
			local override = (gIdx ~= (engine.build.mainSocketGroup or 1)) and { mainSocketGroup = gIdx } or nil
			local baseOut = override and calcFunc(override, false) or calcBase
			local baseStats = stats.extractStatsTable(baseOut)
			local useFull = (override == nil) and (stats.safeNum(baseStats.FullDPS, 0) > 0)
			local baseDps = useFull and stats.safeNum(baseStats.FullDPS, 0) or stats.safeNum(baseStats.EffectiveDPS, 0)
			baseDpsOut = baseDps
			baseManaCost = stats.safeNum(baseStats.ManaCost, 0)
			baseSpiritUnres = stats.safeNum(baseStats.SpiritUnreserved, 0)
			local fastOpts = { nodeAlloc = true, requirementsItems = true, skipEHP = true }

			local gemList = group.gemList
			local savedDisplayGemList = group.displayGemList
			local appendIdx = #gemList + 1

			-- If skill already has 5/5 supports and bestSwap is requested (with no explicit target),
			-- find the weakest currently-socketed support (highest remaining DPS when removed) so
			-- every candidate is evaluated as a legal 6-link swap.
			if bestSwap and not resolvedReplaceIdx and supportOrdinal >= 5 then
				local weakestIdx = nil
				local weakestOrdinal = nil
				local weakestName = nil
				local highestRemDps = -1
				local supOrd = 0
				for idxG, g in ipairs(gemList) do
					local ggd = g.gemData
					local isSup = (ggd and ggd.grantedEffect and ggd.grantedEffect.support) and true or false
					if isSup then
						supOrd = supOrd + 1
						local wasEnabled = g.enabled
						local okRem, remOut = pcall(function()
							g.enabled = false
							return calcFunc(override, useFull, fastOpts)
						end)
						g.enabled = wasEnabled
						if okRem and remOut then
							local remStats = stats.extractStatsTable(remOut)
							local remDps = useFull and stats.safeNum(remStats.FullDPS, 0) or stats.safeNum(remStats.EffectiveDPS, 0)
							if remDps > highestRemDps then
								highestRemDps = remDps
								weakestIdx = idxG
								weakestOrdinal = supOrd
								weakestName = (ggd and ggd.name) or g.nameSpec or ("Support #" .. tostring(supOrd))
							end
						end
					end
				end
				if weakestIdx then
					resolvedReplaceIdx = weakestIdx
					explicitGemSlot = weakestOrdinal
					warnings[#warnings + 1] = "Auto-selected weakest socketed support (#"
						.. tostring(weakestOrdinal) .. " " .. tostring(weakestName)
						.. ") for legal 6-link --best-swap replacement."
				end
			elseif supportOrdinal >= 5 and not resolvedReplaceIdx then
				warnings[#warnings + 1] = "Active skill already has " .. tostring(supportOrdinal)
					.. "/5 support sockets filled (PoE2 6-link max); unreplaced candidates simulate "
					.. "a hypothetical extra socket. Pass --replace-slot / --replace-gem or --best-swap "
					.. "for legal 6-link replacements."
			end

			for idxSup, entry in ipairs(supports) do
				if idxSup % 16 == 0 then runtime.checkParentAlive() end
				local gd = entry._gemData
				entry._gemData = nil
				if entry.alreadySocketed then
					entry.dpsBefore = baseDps
					entry.dpsAfter = baseDps
					entry.dpsDelta = 0
					entry.dpsPct = 0
					entry.replacesGem = runtime.dkjson.null
					entry.manaCostBefore = baseManaCost
					entry.manaCostAfter = baseManaCost
					entry.manaSustainableAfter = (stats.safeNum(baseStats.ManaRegenRecovery, 0) >= stats.safeNum(baseStats.ManaPerSecondCost, 0))
						and (stats.safeNum(baseStats.ManaUnreserved, 0) >= baseManaCost)
					entry.spiritUnreservedBefore = baseSpiritUnres
					entry.spiritUnreservedAfter = baseSpiritUnres
					entry.spiritAlreadyOverflowing = (baseSpiritUnres < 0)
					entry.spiritOverflow = false
					entry.attributesMetAfter = (stats.safeNum(baseStats.Str, 0) >= stats.safeNum(baseStats.ReqStr, 0))
						and (stats.safeNum(baseStats.Dex, 0) >= stats.safeNum(baseStats.ReqDex, 0))
						and (stats.safeNum(baseStats.Int, 0) >= stats.safeNum(baseStats.ReqInt, 0))
				else
					local famIdx = (gd.gemFamily and equippedIdxByFamily[gd.gemFamily]) or nil
					local targetIdx = resolvedReplaceIdx or famIdx or appendIdx
					local oldSlot = gemList[targetIdx]
					local replacedName = (oldSlot and oldSlot.gemData and oldSlot.gemData.name) or runtime.dkjson.null
					local lvl = (engine.build.skillsTab.ProcessGemLevel and engine.build.skillsTab:ProcessGemLevel(gd)) or gd.naturalMaxLevel or 1
					local okCalc, out = pcall(function()
						gemList[targetIdx] = {
							level = lvl,
							quality = 0,
							count = 1,
							enabled = true,
							enableGlobal1 = true,
							enableGlobal2 = true,
							gemId = gd.id,
							nameSpec = gd.name,
							skillId = gd.grantedEffectId,
							gemData = gd,
						}
						return calcFunc(override, useFull, fastOpts)
					end)
					gemList[targetIdx] = oldSlot
					group.displayGemList = savedDisplayGemList

					if okCalc and out then
						local afterStats = stats.extractStatsTable(out)
						local newDps = useFull and stats.safeNum(afterStats.FullDPS, 0) or stats.safeNum(afterStats.EffectiveDPS, 0)
						local delta = newDps - baseDps
						local mCost = stats.safeNum(afterStats.ManaCost, 0)
						local mPerSec = stats.safeNum(afterStats.ManaPerSecondCost, 0)
						local mRegen = stats.safeNum(afterStats.ManaRegenRecovery, 0)
						local mUnres = stats.safeNum(afterStats.ManaUnreserved, 0)
						local spUnres = stats.safeNum(afterStats.SpiritUnreserved, 0)
						entry.dpsBefore = baseDps
						entry.dpsAfter = newDps
						entry.dpsDelta = delta
						entry.dpsPct = baseDps > 0 and (delta / baseDps * 100.0) or 0.0
						entry.replacesGem = replacedName
						entry.manaCostBefore = baseManaCost
						entry.manaCostAfter = mCost
						entry.manaPerSecondAfter = mPerSec
						entry.manaRegenAfter = mRegen
						entry.manaSustainableAfter = (mUnres >= mCost) and (mPerSec <= 0 or mRegen >= mPerSec * 0.8)
						entry.spiritUnreservedBefore = baseSpiritUnres
						entry.spiritUnreservedAfter = spUnres
						entry.spiritAlreadyOverflowing = (baseSpiritUnres < 0)
						entry.spiritOverflow = (spUnres < 0) and (spUnres < baseSpiritUnres)
						entry.attributesMetAfter = (stats.safeNum(afterStats.Str, 0) >= stats.safeNum(afterStats.ReqStr, 0))
							and (stats.safeNum(afterStats.Dex, 0) >= stats.safeNum(afterStats.ReqDex, 0))
							and (stats.safeNum(afterStats.Int, 0) >= stats.safeNum(afterStats.ReqInt, 0))
					else
						entry.dpsBefore = baseDps
						entry.dpsAfter = baseDps
						entry.dpsDelta = 0
						entry.dpsPct = 0
						entry.replacesGem = runtime.dkjson.null
						entry.manaCostBefore = baseManaCost
						entry.manaCostAfter = baseManaCost
						entry.manaSustainableAfter = true
						entry.spiritUnreservedBefore = baseSpiritUnres
						entry.spiritUnreservedAfter = baseSpiritUnres
						entry.spiritAlreadyOverflowing = (baseSpiritUnres < 0)
						entry.spiritOverflow = false
						entry.attributesMetAfter = true
					end
				end
			end
			calcFunc, calcBase = nil, nil
			collectgarbage("collect")
			table.sort(supports, function(a, b)
				local aBlocked = a.spiritOverflow == true
				local bBlocked = b.spiritOverflow == true
				if aBlocked ~= bBlocked then
					return not aBlocked
				end
				if math.abs((a.dpsDelta or 0) - (b.dpsDelta or 0)) > 1e-4 then
					return (a.dpsDelta or 0) > (b.dpsDelta or 0)
				end
				return a.name < b.name
			end)
		else
			for _, entry in ipairs(supports) do entry._gemData = nil end
			table.sort(supports, function(a, b) return a.name < b.name end)
		end

		local totalValidSupports = #supports
		if topN and topN > 0 and #supports > topN then
			local trimmed = {}
			for i = 1, topN do trimmed[i] = supports[i] end
			supports = trimmed
		end

		return {
			slot = slotName,
			groupIndex = gIdx,
			activeSkillName = activeSkillName,
			supportCountSocketed = supportOrdinal,
			supportsFull = (supportOrdinal >= 5),
			hypotheticalExtraSocket = (supportOrdinal >= 5 and resolvedReplaceIdx == nil),
			replacedSupportSlot = explicitGemSlot or runtime.dkjson.null,
			baseDps = baseDpsOut,
			baseManaCost = baseManaCost,
			baseSpiritUnreserved = baseSpiritUnres,
			socketedGems = socketedGems,
			totalValid = totalValidSupports,
			count = #supports,
			supports = supports,
			warnings = warnings,
		}
	end
end
