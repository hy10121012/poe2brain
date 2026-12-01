-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(runtime, engine)
	local function safeNum(v, default)
		if type(v) ~= "number" then
			return default or 0
		end
		if v ~= v or v == math.huge or v == -math.huge then
			return default or 0
		end
		return v
	end

	local function minElementalMaxHit(out)
		local f = safeNum(out.FireMaximumHitTaken, 0)
		local c = safeNum(out.ColdMaximumHitTaken, 0)
		local l = safeNum(out.LightningMaximumHitTaken, 0)
		return math.min(f, c, l)
	end

	local CORE_STAT_KEYS = {
		-- Offence
		"FullDPS", "FullDotDPS", "TotalDPS", "CombinedDPS", "TotalDot", "TotalDotDPS",
		"WithBleedDPS", "WithIgniteDPS", "WithPoisonDPS", "AverageDamage", "AverageBurstDamage",
		"Speed", "HitChance", "AccuracyHitChance", "CritChance", "CritMultiplier",
		"ManaCost", "ManaPerSecondCost", "ManaPercentCost", "ManaPercentPerSecondCost", "ManaCostWarning",
		"LifeCost", "LifePerSecondCost", "ESCost", "ESPerSecondCost", "RageCost", "RagePerSecondCost",
		"ActiveTotemLimit", "TotemPlacementTime", "IceCrystalLife",
		-- Pools & Sustain
		"TotalEHP", "Life", "LifeUnreserved", "LifeUnreservedPercent", "LifeReserved", "LifeReservedPercent",
		"LifeRegenRecovery", "LifeLeechGainRate",
		"EnergyShield", "EnergyShieldRecharge", "EnergyShieldRechargeDelay", "EnergyShieldRegenRecovery",
		"Mana", "ManaUnreserved", "ManaUnreservedPercent", "ManaReserved", "ManaReservedPercent",
		"ManaRegenRecovery", "Ward",
		"Rage", "MaximumRage", "RageRegenRecovery", "InherentRageLoss",
		"ChaosInoculation", "EnergyShieldProtectsMana",
		-- Spirit
		"Spirit", "SpiritReserved", "SpiritUnreserved", "SpiritReservedPercent", "SpiritUnreservedPercent",
		-- Resistances
		"MissingFireResist", "MissingColdResist", "MissingLightningResist",
		"FireResist", "FireResistOverCap", "ColdResist", "ColdResistOverCap",
		"LightningResist", "LightningResistOverCap", "ChaosResist", "ChaosResistOverCap",
		-- Mitigation & Avoidance (PoE2 Armour / Evasion / Deflection / Block)
		"Armour", "PhysicalDamageReduction",
		"Evasion", "EvadeChance", "MeleeEvadeChance", "ProjectileEvadeChance", "SpellEvadeChance",
		"DeflectionRating", "DeflectChance", "DeflectEffect",
		"BlockChance", "BlockChanceMax", "BlockChanceOverCap", "EffectiveBlockChance",
		"SpellBlockChance", "SpellBlockChanceMax", "EffectiveSpellBlockChance",
		"ProjectileBlockChance", "EffectiveProjectileBlockChance",
		-- Max Hits & Thresholds
		"PhysicalMaximumHitTaken", "FireMaximumHitTaken", "ColdMaximumHitTaken",
		"LightningMaximumHitTaken", "ChaosMaximumHitTaken", "SecondMinimalMaximumHitTaken",
		"StunThreshold", "AilmentThreshold",
		-- Attributes & Mobility
		"Str", "Dex", "Int", "TotalAttr", "ReqStr", "ReqDex", "ReqInt",
		"ReqStrString", "ReqDexString", "ReqIntString",
		"MovementSpeedMod", "EffectiveMovementSpeedMod", "MovementSpeedWhileUsingSkill",
		"EffectiveLootRarityMod",
	}

	local function actorDpsStat(out)
		-- CalcOffence emits LifeLeechGainPerHit only in showAverage mode, including zero.
		-- In that mode CombinedDPS is based on damage per hit; TotalDPS carries the hit rate.
		return out.LifeLeechGainPerHit == nil and safeNum(out.CombinedDPS, 0) > 0
			and "CombinedDPS" or "TotalDPS"
	end

	local function extractStatsTable(out, extraFields, env)
		if not out then
			env = engine.build.calcsTab.mainEnv
			out = env.player.output
		end
		local res = {}
		if env then
			res.CalculatedSkillGroup = env.mainSocketGroup
			res.CalculatedWeaponSet = env.weaponSet
			if env.player.mainSkill then
				res.CalculatedSkillName = env.player.mainSkill.activeEffect.grantedEffect.name
			end
			res.SpiritCalculated = env.weaponSet ~= nil and type(out.Spirit) == "number"
				and type(out.SpiritReserved) == "number" and type(out.SpiritUnreserved) == "number"
		end
		for _, k in ipairs(CORE_STAT_KEYS) do
			local v = out[k]
			if type(v) == "number" then
				res[k] = safeNum(v, 0)
			elseif type(v) == "boolean" or type(v) == "string" then
				res[k] = v
			else
				res[k] = 0
			end
		end
		-- Upstream PoB2 (`CalcPerform.lua:1950`) applies `GemAttributeRequirementsSatisfiedByHighestAttribute`
		-- (Gemling `Adaptive Capability`) to `source == "Gem"` only and misses `source == "Support Gems"`.
		-- Recompute effective per-attribute requirements when `Adaptive Capability` is active.
		if env and env.modDB and env.requirementsTable and env.modDB:Flag(nil, "GemAttributeRequirementsSatisfiedByHighestAttribute") and not env.modDB:Flag(nil, "IgnoreAttributeRequirements") then
			local highestAttr = math.max(safeNum(out.Str, 0), safeNum(out.Dex, 0), safeNum(out.Int, 0))
			local reqMultItem = safeNum(out.GlobalItemAttributeRequirements, 1)
			local reqMultGem = safeNum(out.GlobalGemAttributeRequirements, 1)
			local reqMultWeapon = safeNum(out.GlobalWeaponAttributeRequirements, 1)
			local strSatisfiesMelee = env.modDB:Flag(nil, "StrengthSatisfiesMeleeWeaponsAndSkills")
			for _, attr in ipairs({"Str", "Dex", "Int"}) do
				local effReq = 0
				for _, reqSource in ipairs(env.requirementsTable) do
					local rawReq = reqSource[attr]
					if rawReq and rawReq > 0 then
						local req = 0
						local isGemSource = (reqSource.source == "Gem" or reqSource.source == "Support Gems")
						if reqSource.source == "Item" then
							req = math.floor(rawReq * (reqSource.sourceItem and reqSource.sourceItem.base and reqSource.sourceItem.base.weapon and reqMultWeapon or reqMultItem))
						elseif reqSource.source == "Gem" then
							req = math.floor(rawReq * reqMultGem)
						elseif reqSource.source == "Support Gems" then
							req = math.floor(rawReq)
						end
						local meleeStrOk = strSatisfiesMelee and attr ~= "Str" and safeNum(out.Str, 0) >= req and (
							(reqSource.source == "Item" and reqSource.sourceItem and reqSource.sourceItem.base and reqSource.sourceItem.base.weapon and env.data and env.data.weaponTypeInfo and env.data.weaponTypeInfo[reqSource.sourceItem.base.type] and env.data.weaponTypeInfo[reqSource.sourceItem.base.type].melee)
							or (reqSource.source == "Gem" and reqSource.sourceGem and reqSource.sourceGem.gemData and reqSource.sourceGem.gemData.tags and reqSource.sourceGem.gemData.tags.melee)
						)
						local highestGemOk = isGemSource and highestAttr >= req
						if not meleeStrOk and not highestGemOk and req > effReq then
							effReq = req
						end
					end
				end
				res["Req" .. attr] = effReq
				res["Req" .. attr .. "String"] = tostring(effReq)
			end
		end
		res.ElementalMaximumHitTaken = minElementalMaxHit(out)
		-- Reconcile SpiritReserved when over-reserved (PoB2 caps SpiritReserved at Spirit while SpiritUnreserved goes negative)
		if res.SpiritUnreserved < 0 and res.Spirit >= 0 then
			res.SpiritReserved = math.max(res.SpiritReserved, res.Spirit - res.SpiritUnreserved)
		end
		-- Effective primary DPS convenience field (FullDPS if > 0 else CombinedDPS/TotalDPS, with Minion fallback)
		local fullDps = safeNum(out.FullDPS, 0)
		local playerEff = safeNum(out[actorDpsStat(out)], 0)
		res.PlayerSkillDPS = playerEff

		local minionEff = 0
		if type(out.Minion) == "table" then
			local mFull = safeNum(out.Minion.FullDPS, 0)
			local mComb = safeNum(out.Minion.CombinedDPS, 0)
			local mTot = safeNum(out.Minion.TotalDPS, 0)
			minionEff = (mFull > 0 and mFull) or safeNum(out.Minion[actorDpsStat(out.Minion)], 0)
			res.MinionSkillDPS = minionEff
			res.Minion = {
				TotalDPS = mTot,
				FullDPS = mFull,
				CombinedDPS = mComb,
				Life = safeNum(out.Minion.Life, 0),
				EnergyShield = safeNum(out.Minion.EnergyShield, 0),
				TotalEHP = safeNum(out.Minion.TotalEHP, 0),
			}
		end
		res.EffectiveDPS = (fullDps > 0 and fullDps) or math.max(playerEff, minionEff)
		res.EffectiveDPSSource = fullDps > 0 and "full_dps"
			or minionEff > playerEff and "minion"
			or playerEff > 0 and "player"
			or "none"

		if type(extraFields) == "table" then
			for _, k in ipairs(extraFields) do
				local v = out[k]
				if type(v) == "number" then
					res[k] = safeNum(v, 0)
				elseif type(v) == "boolean" or type(v) == "string" then
					res[k] = v
				end
			end
		end
		return res
	end

	local function extractCharacterInfo()
		local spec = engine.build.spec
		local usedPoints, ascUsedPoints = 0, 0
		if spec and spec.CountAllocNodes then
			usedPoints, ascUsedPoints = spec:CountAllocNodes()
		end
		local lvl = math.max(1, math.min(100, math.floor(tonumber(engine.build.characterLevel) or 1)))
		local respecTbl = (data and data.goldRespecPrices) or (engine.build.data and engine.build.data.goldRespecPrices) or {}
		local goldPerPt = tonumber(respecTbl[lvl]) or 0
		return {
			name = engine.build.buildName or "Unnamed Build",
			level = engine.build.characterLevel or 1,
			classId = spec and spec.curClassId or 0,
			className = spec and spec.curClassName or "Scion",
			ascendClassId = spec and spec.curAscendClassId or 0,
			ascendancyName = spec and spec.curAscendClassName or "None",
			treeVersion = spec and spec.treeVersion or latestTreeVersion,
			passivePointsUsed = usedPoints or 0,
			ascendancyPointsUsed = ascUsedPoints or 0,
			goldRespecPerPoint = goldPerPt,
			ascendancyRespecPerPoint = goldPerPt * 5,
		}
	end

	local function extractSpiritReservations()
		local entries = {}
		local env = engine.build and engine.build.calcsTab and engine.build.calcsTab.mainEnv
		local activeByGroup = {}
		if env and env.player and env.player.activeSkillList then
			for _, as in ipairs(env.player.activeSkillList) do
				local st = as.skillTypes or {}
				local sd = as.skillData or {}
				local gel = as.activeEffect and as.activeEffect.grantedEffectLevel or {}
				local baseFlat = safeNum(sd.spiritReservationFlat or gel.spiritReservationFlat, 0)
				local basePct = safeNum(sd.spiritReservationPercent or gel.spiritReservationPercent, 0)
				local reserved = math.floor(safeNum(sd.SpiritReservedBase, 0) + 0.5)
				local hasRes = (SkillType and (st[SkillType.HasReservation] or st[SkillType.Persistent] or st[SkillType.Aura] or st[SkillType.Herald] or st[SkillType.Companion]))
					or sd.SupportedByAutoexertion or baseFlat > 0 or basePct > 0 or reserved > 0
				if hasRes and as.socketGroup then
					local activeInSet = (as.actor == env.player) or (sd.reservesInAllWeaponSets == true)
					local skName = (as.activeEffect and as.activeEffect.grantedEffect and as.activeEffect.grantedEffect.name) or "Unknown"
					if as.activeEffect and as.activeEffect.srcInstance and type(as.activeEffect.srcInstance.nameSpec) == "string" then
						local ns = as.activeEffect.srcInstance.nameSpec
						if ns:match("^Spectre:") or ns:match("^Companion:") then
							skName = ns
						end
					end
					local bucket = activeByGroup[as.socketGroup]
					if not bucket then
						bucket = {}
						activeByGroup[as.socketGroup] = bucket
					end
					bucket[#bucket + 1] = {
						skillName = skName,
						activeInWeaponSet = activeInSet,
						baseFlat = baseFlat,
						basePercent = basePct,
						reserved = activeInSet and reserved or 0,
					}
				end
			end
		end
		for idx, group in ipairs(engine.build.skillsTab.socketGroupList or {}) do
			local wsLabel = engine.build.skillsTab:GetSocketGroupWeaponSetLabel(group)
			if wsLabel ~= "Set 1" and wsLabel ~= "Set 2" then
				wsLabel = "Both"
			end
			local srcItem = (group.sourceItem and group.sourceItem.name) or runtime.dkjson.null
			local matched = activeByGroup[group]
			if matched and #matched > 0 then
				for _, m in ipairs(matched) do
					entries[#entries + 1] = {
						groupIndex = idx,
						skillName = m.skillName,
						enabled = group.enabled ~= false,
						weaponSet = wsLabel,
						activeInWeaponSet = m.activeInWeaponSet,
						baseFlat = m.baseFlat,
						basePercent = m.basePercent,
						reserved = m.reserved,
						sourceItemName = srcItem,
					}
				end
			else
				for _, gem in ipairs(group.gemList or {}) do
					local gemData = gem.gemData
					local granted = (gemData and gemData.grantedEffect) or gem.grantedEffect
					if granted and not granted.support then
						local lvl = granted.levels and granted.levels[tonumber(gem.level) or 1] or {}
						local bf = safeNum(lvl.spiritReservationFlat, 0)
						local bp = safeNum(lvl.spiritReservationPercent, 0)
						local st = granted.skillTypes or {}
						local isRes = (SkillType and (st[SkillType.HasReservation] or st[SkillType.Persistent] or st[SkillType.Aura] or st[SkillType.Herald] or st[SkillType.Companion]))
							or bf > 0 or bp > 0
						if isRes then
							entries[#entries + 1] = {
								groupIndex = idx,
								skillName = (gem.nameSpec ~= "" and gem.nameSpec) or granted.name or "Unknown",
								enabled = (group.enabled ~= false) and (gem.enabled ~= false),
								weaponSet = wsLabel,
								activeInWeaponSet = false,
								baseFlat = bf,
								basePercent = bp,
								reserved = 0,
								sourceItemName = srcItem,
							}
						end
					end
				end
			end
		end
		return entries
	end

	local function extractSkillsInfo()
		local groups = {}
		for idx, group in ipairs(engine.build.skillsTab.socketGroupList or {}) do
			local gems = {}
			for gIdx, gem in ipairs(group.gemList or {}) do
				local gemData = gem.gemData
				local granted = gemData and gemData.grantedEffect or gem.grantedEffect
				gems[#gems + 1] = {
					index = gIdx,
					name = (gemData and gemData.name) or (gem.nameSpec ~= "" and gem.nameSpec) or gem.skillId or "Unknown",
					nameSpec = gem.nameSpec or "",
					gemId = gem.gemId or (gemData and gemData.id) or runtime.dkjson.null,
					gameId = (gemData and gemData.gameId) or runtime.dkjson.null,
					skillId = gem.skillId or (granted and granted.id) or runtime.dkjson.null,
					isSupport = (granted and granted.support) == true,
					level = tonumber(gem.level) or 1,
					quality = tonumber(gem.quality) or 0,
					enabled = gem.enabled ~= false,
				}
			end
			local activeName = runtime.dkjson.null
			if group.displaySkillList and group.displaySkillList[group.mainActiveSkill or 1] then
				local ae = group.displaySkillList[group.mainActiveSkill or 1].activeEffect
				if ae and ae.grantedEffect then
					activeName = ae.grantedEffect.name
				end
			end
			local wsLabel = engine.build.skillsTab:GetSocketGroupWeaponSetLabel(group)
			local wsLocked = engine.build.skillsTab:IsSocketGroupWeaponSetLocked(group) == true
			groups[#groups + 1] = {
				index = idx,
				label = group.label or "",
				slot = group.slot or runtime.dkjson.null,
				sourceItemName = (group.sourceItem and group.sourceItem.name) or runtime.dkjson.null,
				enabled = group.enabled ~= false,
				weaponSet = wsLabel,
				weaponSet1 = group.set1 ~= false,
				weaponSet2 = group.set2 ~= false,
				weaponSetLocked = wsLocked,
				includeInFullDPS = group.includeInFullDPS == true,
				isMainSkill = (engine.build.mainSocketGroup == idx),
				mainActiveSkillIndex = group.mainActiveSkill or 1,
				mainActiveSkillName = activeName,
				gems = gems,
			}
		end
		local meta = engine.build.savers.Poe2Brain or {}
		return {
			mainSocketGroup = engine.build.mainSocketGroup or 1,
			skillGroupConfirmed = meta.confirmed or false,
			sourceSocketGroup = meta.sourceSocketGroup or engine.build.mainSocketGroup,
			unresolvedEquipment = meta.unresolvedEquipment or {},
			unplacedChakraRunes = meta.unplacedChakraRunes or {},
			ambiguousGrantedSkills = meta.ambiguousGrantedSkills or {},
			itemTabWeaponSet = engine.build.itemsTab.activeItemSet.useSecondWeaponSet and 2 or 1,
			socketGroups = groups,
			spiritReservations = extractSpiritReservations(),
		}
	end

	local function extractTreeInfo()
		local spec = engine.build.spec
		local allocIds = {}
		local notables = {}
		local keystones = {}
		local ascendancyNodes = {}
		if spec and spec.allocNodes then
			for nodeId, node in pairs(spec.allocNodes) do
				if type(nodeId) == "number" then
					allocIds[#allocIds + 1] = nodeId
					local entry = {
						id = nodeId,
						stringId = node.stringId or runtime.dkjson.null,
						name = node.dn or "",
						type = node.type or "Normal",
						stats = node.sd or {},
						weaponSet = node.allocMode or 0,
					}
					if node.ascendancyName then
						entry.ascendancyName = node.ascendancyName
						entry.isMultipleChoiceOption = node.isMultipleChoiceOption
						ascendancyNodes[#ascendancyNodes + 1] = entry
					elseif node.type == "Keystone" then
						keystones[#keystones + 1] = entry
					elseif node.type == "Notable" then
						notables[#notables + 1] = entry
					end
				end
			end
		end
		table.sort(allocIds)
		table.sort(notables, function(a, b) return a.id < b.id end)
		table.sort(keystones, function(a, b) return a.id < b.id end)
		table.sort(ascendancyNodes, function(a, b) return a.id < b.id end)
		return {
			treeVersion = spec and spec.treeVersion or latestTreeVersion,
			allocatedCount = #allocIds,
			allocatedNodeIds = allocIds,
			notables = notables,
			keystones = keystones,
			ascendancyNodes = ascendancyNodes,
		}
	end

	local function extractItemsInfo(includeRaw)
		local equipped = {}
		for _, slotCtrl in ipairs(engine.build.itemsTab.orderedSlots or {}) do
			local slotName = slotCtrl.slotName
			local itemId = slotCtrl.selItemId or 0
			if itemId ~= 0 and engine.build.itemsTab.items[itemId] then
				local item = engine.build.itemsTab.items[itemId]
				local runesList = {}
				if type(item.runes) == "table" then
					for _, rName in ipairs(item.runes) do
						if type(rName) == "string" and rName ~= "" and rName ~= "None" then
							runesList[#runesList + 1] = rName
						end
					end
				end
				local entry = {
					slot = slotName,
					itemId = itemId,
					name = item.name or "",
					title = item.title or "",
					baseName = item.baseName or "",
					type = item.type or "",
					rarity = item.rarity or "NORMAL",
					active = slotCtrl.active == true,
					corrupted = item.corrupted == true,
					runeSockets = item.itemSocketCount or 0,
					runes = runesList,
				}
				if includeRaw then
					entry.raw = item:BuildRaw()
				end
				equipped[#equipped + 1] = entry
			end
		end
		return equipped
	end

	local function getActiveCustomModsText()
		local ct = engine.build and engine.build.configTab
		local activeSet = ct and ct.configSets and ct.configSets[ct.activeConfigSetId]
		local parts = {}
		if activeSet and type(activeSet.customModsList) == "table" then
			for _, block in ipairs(activeSet.customModsList) do
				if block.enabled ~= false and type(block.text) == "string" then
					local trimmed = block.text:match("^%s*(.-)%s*$")
					if trimmed ~= "" then
						parts[#parts + 1] = trimmed
					end
				end
			end
		end
		if #parts > 0 then
			return table.concat(parts, "\n")
		end
		local legacy = ct and ct.input and ct.input.customMods
		if type(legacy) == "string" then
			return legacy:match("^%s*(.-)%s*$")
		end
		return ""
	end

	local function setActiveCustomModsText(txt)
		local clean = tostring(txt or "")
		local ct = engine.build and engine.build.configTab
		if not ct then return end
		local activeSet = ct.configSets and ct.configSets[ct.activeConfigSetId]
		if activeSet then
			activeSet.customModsList = {
				{ title = "Default", enabled = true, text = clean },
			}
		end
		if ct.input then
			ct.input.customMods = nil
		end
	end

	local function extractQuestRewardsInfo()
		local quests = {}
		local unselected = {}
		local questList = (engine.build and engine.build.data and engine.build.data.questRewards) or (data and data.questRewards) or {}
		local cfgInput = (engine.build and engine.build.configTab and engine.build.configTab.input) or {}
		for _, q in ipairs(questList) do
			if q.useConfig ~= false and (q.Stat or q.Options) then
				local key = "quest" .. tostring(q.Description or "") .. tostring(q.Area or "") .. tostring(q.Info or "")
				local curVal = cfgInput[key]
				if q.Stat then
					local active = (curVal ~= false)
					local row = {
						key = key,
						act = q.Description or "",
						area = q.Area or "",
						source = q.Info or "",
						kind = "fixed",
						selected = active,
						reward = q.Stat,
						options = {},
					}
					quests[#quests + 1] = row
					if not active then
						unselected[#unselected + 1] = row
					end
				elseif q.Options then
					local chosen = (type(curVal) == "string" and curVal ~= "" and curVal ~= "None") and curVal or nil
					local opts = {}
					for i, opt in ipairs(q.Options) do
						opts[i] = opt
					end
					local row = {
						key = key,
						act = q.Description or "",
						area = q.Area or "",
						source = q.Info or "",
						kind = "choice",
						selected = chosen ~= nil,
						reward = chosen or runtime.dkjson.null,
						options = opts,
					}
					quests[#quests + 1] = row
					if not chosen then
						unselected[#unselected + 1] = row
					end
				end
			end
		end
		return quests, unselected
	end

	local function extractConfigInfo()
		local input = {}
		for k, v in pairs(engine.build.configTab.input or {}) do
			if k ~= "customMods" and v ~= nil then
				input[k] = v
			end
		end
		local quests, unselected = extractQuestRewardsInfo()
		return {
			input = runtime.jsonObj(input),
			customMods = getActiveCustomModsText(),
			questRewards = quests,
			unselectedQuestRewards = unselected,
		}
	end

	local function buildStatComparison(baseOut, newOut)
		local before = extractStatsTable(baseOut)
		local after = extractStatsTable(newOut)

		local function pct(before, after)
			if before <= 0 then
				return after > 0 and 100.0 or 0.0
			end
			return ((after - before) / before) * 100.0
		end

		return {
			before = before,
			after = after,
			delta = {
				EffectiveDPS = after.EffectiveDPS - before.EffectiveDPS,
				FullDPS = after.FullDPS - before.FullDPS,
				TotalDPS = after.TotalDPS - before.TotalDPS,
				CombinedDPS = after.CombinedDPS - before.CombinedDPS,
				TotalEHP = after.TotalEHP - before.TotalEHP,
				Life = safeNum(newOut.Life, 0) - safeNum(baseOut.Life, 0),
				EnergyShield = safeNum(newOut.EnergyShield, 0) - safeNum(baseOut.EnergyShield, 0),
				Mana = safeNum(newOut.Mana, 0) - safeNum(baseOut.Mana, 0),
				Spirit = safeNum(newOut.Spirit, 0) - safeNum(baseOut.Spirit, 0),
				SpiritUnreserved = safeNum(newOut.SpiritUnreserved, 0) - safeNum(baseOut.SpiritUnreserved, 0),
				FireResist = safeNum(newOut.FireResist, 0) - safeNum(baseOut.FireResist, 0),
				ColdResist = safeNum(newOut.ColdResist, 0) - safeNum(baseOut.ColdResist, 0),
				LightningResist = safeNum(newOut.LightningResist, 0) - safeNum(baseOut.LightningResist, 0),
				ChaosResist = safeNum(newOut.ChaosResist, 0) - safeNum(baseOut.ChaosResist, 0),
				PhysicalMaximumHitTaken = safeNum(newOut.PhysicalMaximumHitTaken, 0) - safeNum(baseOut.PhysicalMaximumHitTaken, 0),
				ElementalMaximumHitTaken = minElementalMaxHit(newOut) - minElementalMaxHit(baseOut),
				ChaosMaximumHitTaken = safeNum(newOut.ChaosMaximumHitTaken, 0) - safeNum(baseOut.ChaosMaximumHitTaken, 0),
				Armour = safeNum(newOut.Armour, 0) - safeNum(baseOut.Armour, 0),
				Evasion = safeNum(newOut.Evasion, 0) - safeNum(baseOut.Evasion, 0),
				DeflectChance = safeNum(newOut.DeflectChance, 0) - safeNum(baseOut.DeflectChance, 0),
				EffectiveBlockChance = safeNum(newOut.EffectiveBlockChance, 0) - safeNum(baseOut.EffectiveBlockChance, 0),
			},
			pctChange = {
				EffectiveDPS = pct(before.EffectiveDPS, after.EffectiveDPS),
				FullDPS = pct(before.FullDPS, after.FullDPS),
				TotalDPS = pct(before.TotalDPS, after.TotalDPS),
				TotalEHP = pct(before.TotalEHP, after.TotalEHP),
			},
		}
	end

	local function stripPobColorCodes(val)
		if val == nil then return "" end
		local s = tostring(val)
		s = s:gsub("%^x%x%x%x%x%x%x", "")
		s = s:gsub("%^%d", "")
		return s
	end

	return {
		actorDpsStat = actorDpsStat,
		buildStatComparison = buildStatComparison,
		extractCharacterInfo = extractCharacterInfo,
		extractConfigInfo = extractConfigInfo,
		extractItemsInfo = extractItemsInfo,
		extractQuestRewardsInfo = extractQuestRewardsInfo,
		extractSkillsInfo = extractSkillsInfo,
		extractStatsTable = extractStatsTable,
		extractTreeInfo = extractTreeInfo,
		getActiveCustomModsText = getActiveCustomModsText,
		safeNum = safeNum,
		stripPobColorCodes = stripPobColorCodes,
		setActiveCustomModsText = setActiveCustomModsText,
	}
end
