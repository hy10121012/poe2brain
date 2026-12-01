-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(methods, runtime, engine, stats, slots)
	-- Build lookup of ConfigOptions metadata by var name.
	local configMetaByVar = {}
	do
		local curSection = "General"
		for _, opt in ipairs(runtime.configOptionsList) do
			if opt.section then
				curSection = opt.section
			elseif opt.var then
				local cleanLabel = tostring(opt.label or opt.var):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", "")
				configMetaByVar[opt.var] = {
					var = opt.var,
					section = curSection,
					type = opt.type,
					label = cleanLabel,
					defaultState = opt.defaultState,
					defaultIndex = opt.defaultIndex,
					list = opt.list,
				}
			end
		end
	end
	runtime.configOptionsList = nil

	-- Config variables that are permanent character state and should NOT be stripped
	-- unless overridden in a PoB-warrior direction (handled explicitly below).
	local PERMANENT_CONFIG_VARS = {
		resistancePenalty = true,
		enemyIsBoss = true,
		enemyLevel = true,
		detonateDeadCorpseLife = true,
		ailmentMode = true,
		cooldownMode = true,
		physMode = true,
		lifeRegenMode = true,
		resourceGainMode = true,
		EHPUnluckyWorstOf = true,
		DisableEHPGainOnBlock = true,
		armourCalculationMode = true,
		warcryMode = true,
		enemySizePreset = true,
		presetBossSkills = true,
	}

	local ENEMY_FAVORABLE_OVERRIDE_VARS = {
		enemyPhysicalReduction = true,
		enemyLightningResist = true,
		enemyColdResist = true,
		enemyFireResist = true,
		enemyChaosResist = true,
		enemyArmour = true,
		enemyEvasion = true,
		enemyDamageRollRange = true,
	}

	local function isQuestVar(varName)
		if type(varName) ~= "string" then return false end
		if varName:sub(1, 5) == "quest" then return true end
		local meta = configMetaByVar[varName]
		return meta and meta.section == "Quest Rewards"
	end

	local function computeChargeSkipPct(chargeKind)
		local env = engine.build and engine.build.calcsTab and engine.build.calcsTab.mainEnv
		if not env or not engine.build then return 0 end
		local total = 0
		local kindLow = tostring(chargeKind or ""):lower()

		local function accumulateLine(line)
			local l = tostring(line or ""):lower()
			local pct = l:match("(%d+)%%%s+chance to not remove charges")
			if pct then
				total = total + (tonumber(pct) or 0)
				return
			end
			if kindLow ~= "" then
				local kpct = l:match("(%d+)%%%s+chance to not remove a?n?%s*" .. kindLow .. " charges?")
				if kpct then
					total = total + (tonumber(kpct) or 0)
				end
			end
		end

		local activeSet = (engine.build.itemsTab and engine.build.itemsTab.activeItemSet and engine.build.itemsTab.activeItemSet.useSecondWeaponSet) and 2 or 1
		local unparsedBondedSkillQual = 0
		for _, slot in ipairs((engine.build.itemsTab and engine.build.itemsTab.orderedSlots) or {}) do
			local sName = tostring(slot.slotName or "")
			local inactiveWeapon = (activeSet == 1 and sName:find("Swap")) or (activeSet == 2 and (sName == "Weapon 1" or sName == "Weapon 2"))
			if not inactiveWeapon and (slot.selItemId or 0) ~= 0 then
				local item = engine.build.itemsTab.items[slot.selItemId]
				if item and item.raw then
					local rawStr = tostring(item.raw)
					local unlocksIdolBonded = rawStr:lower():find("idols socketed in this item gain the benefits of their bonded modifiers", 1, true) ~= nil
					for ln in rawStr:gmatch("[^\r\n]+") do
						accumulateLine(ln)
						if unlocksIdolBonded then
							local bq = ln:lower():match("bonded:%s*%+(%d+)%%%s+to quality of all skills")
							if bq then
								unparsedBondedSkillQual = unparsedBondedSkillQual + (tonumber(bq) or 0)
							end
						end
					end
				end
			end
		end

		for _, node in pairs((engine.build.spec and engine.build.spec.allocNodes) or {}) do
			for _, sd in ipairs(node.sd or {}) do
				accumulateLine(sd)
			end
		end

		local hasGemlingQual = env.modDB and env.modDB:Flag(nil, "GemlingQuality")
		local function addActiveSkillSkip(actSkill)
			if not actSkill or not actSkill.activeEffect then return 0 end
			local bonus = 0
			local ge = actSkill.activeEffect.grantedEffect
			local qual = stats.safeNum(actSkill.activeEffect.quality, 0) + unparsedBondedSkillQual
			if ge then
				for _, qrow in ipairs(ge.qualityStats or {}) do
					if qrow[1] == "charge_skip_consume_chance_%" or (kindLow ~= "" and qrow[1] == ("base_" .. kindLow .. "_charge_skip_consume_chance_%")) then
						bonus = bonus + math.floor((tonumber(qrow[2]) or 0) * qual)
					end
				end
				if hasGemlingQual then
					for _, aqrow in ipairs(ge.altQualityStats or {}) do
						if aqrow[1] == "charge_skip_consume_chance_%" or (kindLow ~= "" and aqrow[1] == ("base_" .. kindLow .. "_charge_skip_consume_chance_%")) then
							bonus = bonus + math.floor((tonumber(aqrow[2]) or 0) * qual)
						end
					end
				end
			end
			for _, eff in ipairs(actSkill.effectList or {}) do
				local sge = eff.grantedEffect
				if sge and sge.support and sge.statSets then
					for _, sset in pairs(sge.statSets) do
						for _, cs in ipairs(sset.constantStats or {}) do
							if cs[1] == "charge_skip_consume_chance_%" then
								bonus = bonus + (tonumber(cs[2]) or 0)
							end
						end
					end
				end
			end
			return bonus
		end

		local bestSkillBonus = addActiveSkillSkip(env.player and env.player.mainSkill)
		if kindLow == "frenzy" and env.player and env.player.activeSkillList then
			for _, sk in ipairs(env.player.activeSkillList) do
				if sk.activeEffect and sk.activeEffect.grantedEffect and sk.activeEffect.grantedEffect.name == "Barrage" then
					bestSkillBonus = math.max(bestSkillBonus, addActiveSkillSkip(sk))
				end
			end
		end
		return total + bestSkillBonus
	end

	local function isSuspectConfigEntry(varName, val, rawOut)
		if val == nil or val == false or val == "" or val == "None" then
			return false
		end
		if ENEMY_FAVORABLE_OVERRIDE_VARS[varName] then
			return true
		end
		if val == 0 then return false end
		if isQuestVar(varName) or PERMANENT_CONFIG_VARS[varName] then
			return false
		end
		-- Keep conditionLowLife if character genuinely reserves >= 65% life; keep conditionFullLife if CI!
		if varName == "conditionLowLife" and stats.safeNum(rawOut.LifeUnreservedPercent, 100) <= stats.safeNum(rawOut.LowLifePercentage, 35) then
			return false
		end
		if varName == "conditionFullLife" and stats.safeNum(rawOut.ChaosResist, 0) >= 100 and stats.safeNum(rawOut.Life, 100) == 1 then
			return false
		end
		-- Keep multiplierRage when unconditional Rage regeneration (`Eternal Rage` / passive RageRegen) exceeds spend
		if varName == "multiplierRage" and stats.safeNum(rawOut.RageRegenRecovery, 0) > stats.safeNum(rawOut.RagePerSecondCost, 0) then
			return false
		end
		-- Keep Power/Frenzy/Endurance charges when skill + gear + Gemling quality reach >= 100% chance not to remove Charges
		if (varName == "usePowerCharges" or varName == "overridePowerCharges") and computeChargeSkipPct("power") >= 100 then
			return false
		end
		if (varName == "useFrenzyCharges" or varName == "overrideFrenzyCharges") and computeChargeSkipPct("frenzy") >= 100 then
			return false
		end
		if (varName == "useEnduranceCharges" or varName == "overrideEnduranceCharges") and computeChargeSkipPct("endurance") >= 100 then
			return false
		end
		local ct = engine.build and engine.build.configTab
		if ct and ct.defaultState and ct.defaultState[varName] ~= nil and val == ct.defaultState[varName] then
			return false
		end
		local meta = configMetaByVar[varName]
		if meta then
			-- Skip neutral defaults (e.g. multiplierCurrentManaPercentage=100, companionInPresence=true)
			if meta.defaultState ~= nil and val == meta.defaultState then
				return false
			end
			if meta.defaultIndex ~= nil and meta.list and meta.list[meta.defaultIndex] and val == meta.list[meta.defaultIndex].val then
				return false
			end
			-- Use PoB2's own ConfigTab visibility predicate (`ifNode`/`ifCond`/`ifMult`/`ifSkill`/`ifFlag`/`ifMod`)
			-- to skip stale/exported config keys that have zero active modifiers on this build!
			local varCtrl = ct and ct.varControls and ct.varControls[varName]
			if varCtrl and type(varCtrl.IsShown) == "function" then
				local showAllCtrl = ct.controls and ct.controls.showAllConfigurations
				local savedShowAll = showAllCtrl and showAllCtrl.state
				if showAllCtrl then showAllCtrl.state = false end
				local okShown, isShown = pcall(varCtrl.IsShown, varCtrl)
				if showAllCtrl then showAllCtrl.state = savedShowAll end
				if okShown and not isShown then
					return false
				end
			end
			if meta.section == "When In Combat" or meta.section == "For Effective DPS" or meta.section == "Skill Options" or meta.section == "General" then
				return true
			end
		end
		return true
	end

	local function unparsedBuildModifiers()
		local lines = {}
		for _, slot in ipairs(engine.build.itemsTab.orderedSlots) do
			local item = engine.build.itemsTab.items[slot.selItemId]
			if item then
				local groups = {
					item.buffModLines, item.enchantModLines, item.runeModLines,
					item.implicitModLines, item.explicitModLines,
				}
				for _, group in ipairs(groups) do
					for _, mod in ipairs(group) do
						if mod.extra and not mod.disabled and item:CheckModLineVariant(mod) then
							lines[#lines + 1] = {source = slot.slotName, item_name = item.name, line = mod.line}
						end
					end
				end
			end
		end
		local meta = engine.build.savers.Poe2Brain
		if meta and meta.unplacedChakraRunes then
			for _, runeName in ipairs(meta.unplacedChakraRunes) do
				lines[#lines + 1] = {source = "Chakra", line = runeName}
			end
		end
		for line in stats.getActiveCustomModsText():gmatch("[^\r\n]+") do
			local trimmed = StripEscapes(line):match("^%s*(.-)%s*$")
			if trimmed ~= "" then
				local mods, extra = modLib.parseMod(trimmed)
				if not mods or extra then
					lines[#lines + 1] = {source = "Custom modifiers", line = trimmed}
				end
			end
		end
		return lines
	end

	local function evalCalculatorBuildStats()
		runtime.checkParentAlive()
		local env = engine.build.calcsTab.calcs.buildOutput(engine.build, "CALCULATOR")
		local out = env.player.output
		out.EnergyShieldProtectsMana = env.modDB:Flag(nil, "EnergyShieldProtectsMana")
		local manaCost = stats.safeNum(out.ManaCost, 0)
		if manaCost > 0 then
			local pool = stats.safeNum(out.ManaUnreserved, 0) + (out.EnergyShieldProtectsMana and stats.safeNum(out.EnergyShield, 0) or 0)
			if pool < manaCost then
				out.ManaCostWarning = true
			end
		end
		return stats.extractStatsTable(out, nil, env)
	end

	methods.audit_build = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		local slotEntry = slots.ensureSlot(slotName, false)
		local applyDewater = (params and params.apply) == true

		local keepSet = {}
		for _, k in ipairs((params and params.keep) or {}) do
			keepSet[tostring(k)] = true
		end
		local enforcePinnacle = (params == nil or params.pinnacleBoss ~= false)
		local origPacked = applyDewater and engine.packXml(engine.saveEngineToXML()) or nil

		-- 1. Snapshot original state
		local origInput = copyTable(engine.build.configTab.input)
		local origPlaceholder = copyTable(engine.build.configTab.placeholder)
		local activeConfigSet = engine.build.configTab.configSets and engine.build.configTab.configSets[engine.build.configTab.activeConfigSetId]
		local origCustomModsList = (activeConfigSet and activeConfigSet.customModsList)
			and copyTable(activeConfigSet.customModsList)
			or nil
		local origSlotActive = {}
		for sName, sCtrl in pairs(engine.build.itemsTab.slots or {}) do
			origSlotActive[sName] = sCtrl.active
		end

		local function resetStateTablesOnly()
			wipeTable(engine.build.configTab.input)
			for k, v in pairs(origInput) do engine.build.configTab.input[k] = v end
			wipeTable(engine.build.configTab.placeholder)
			for k, v in pairs(origPlaceholder) do engine.build.configTab.placeholder[k] = v end
			local curSet = engine.build.configTab.configSets and engine.build.configTab.configSets[engine.build.configTab.activeConfigSetId]
			if curSet then
				curSet.customModsList = origCustomModsList
					and copyTable(origCustomModsList)
					or { { title = "Default", enabled = true, text = "" } }
			end
			for sName, wasActive in pairs(origSlotActive) do
				if engine.build.itemsTab.slots[sName] then
					engine.build.itemsTab.slots[sName].active = wasActive
				end
			end
		end

		local function restoreOriginalState(fullRefresh)
			resetStateTablesOnly()
			engine.build.configTab:BuildModList()
			if fullRefresh then
				engine.refreshBuild()
			end
		end

		local rawStats = stats.extractStatsTable()
		local unparsed = unparsedBuildModifiers()
		local rawEffDps = rawStats.EffectiveDPS
		local rawEhp = rawStats.TotalEHP

		local auditOk, auditResult = pcall(function()
			-- Gather candidate unsustainable levers (filtered to active/non-default options on this build)
			local actions = {}

			-- A. Non-Pinnacle boss setting
			local curBoss = origInput.enemyIsBoss
			if enforcePinnacle and not keepSet["enemyIsBoss"] and curBoss ~= "Pinnacle" and curBoss ~= "Uber" then
				actions[#actions + 1] = {
					id = "config:enemyIsBoss",
					category = "boss_preset",
					key = "enemyIsBoss",
					label = "Enemy Boss Preset -> Pinnacle Boss",
					originalValue = curBoss or "None",
					sustainableValue = "Pinnacle",
					apply = function()
						engine.build.configTab.input.enemyIsBoss = "Pinnacle"
					end,
				}
			end

			-- B. Lenient resistance penalty on endgame characters (level >= 65)
			local curResPen = tonumber(origInput.resistancePenalty)
			if (engine.build.characterLevel or 1) >= 65 and not keepSet["resistancePenalty"] and curResPen ~= nil and curResPen > -60 then
				actions[#actions + 1] = {
					id = "config:resistancePenalty",
					category = "resistance_penalty",
					key = "resistancePenalty",
					label = "Endgame Resistance Penalty (-60%)",
					originalValue = curResPen,
					sustainableValue = -60,
					apply = function()
						engine.build.configTab.input.resistancePenalty = -60
					end,
				}
			end

			-- C. Arbitrary customMods text (both ConfigTab customModsList blocks & legacy input.customMods)
			local customTxt = stats.getActiveCustomModsText()
			if customTxt ~= "" and not keepSet["customMods"] then
				actions[#actions + 1] = {
					id = "config:customMods",
					category = "custom_mods",
					key = "customMods",
					label = "Custom Modifiers (" .. customTxt:gsub("\n", "; ") .. ")",
					originalValue = customTxt,
					sustainableValue = "",
					apply = function()
						stats.setActiveCustomModsText("")
					end,
				}
			end

			-- D. Suspect ConfigOptions flags / overrides (only active/shown on this build!)
			for k, v in pairs(origInput) do
				if k ~= "customMods" and not keepSet[k] and isSuspectConfigEntry(k, v, rawStats) then
					local meta = configMetaByVar[k]
					actions[#actions + 1] = {
						id = "config:" .. tostring(k),
						category = ENEMY_FAVORABLE_OVERRIDE_VARS[k] and "enemy_override" or ((meta and meta.section) or "config"),
						key = tostring(k),
						label = (meta and meta.label) or tostring(k),
						originalValue = v,
						sustainableValue = runtime.dkjson.null,
						apply = function()
							engine.build.configTab.input[k] = nil
						end,
					}
				end
			end

			-- E. Active Flasks & Charms
			if not keepSet["flasks"] or not keepSet["charms"] then
				for _, slotCtrl in ipairs(engine.build.itemsTab.orderedSlots or {}) do
					local sName = slotCtrl.slotName
					if slotCtrl.active and (slotCtrl.selItemId or 0) ~= 0 and not keepSet[sName] then
						local isFlask = sName:find("^Flask") ~= nil
						local isCharm = sName:find("^Charm") ~= nil
						if (isFlask and not keepSet["flasks"]) or (isCharm and not keepSet["charms"]) then
							local it = engine.build.itemsTab.items[slotCtrl.selItemId]
							local rawIt = tostring((it and it.raw) or ""):lower()
							local isConstantFlask = isFlask and rawIt:find("applies its effect constantly", 1, true) ~= nil
							if not isConstantFlask then
								actions[#actions + 1] = {
									id = "slot:" .. sName,
									category = isFlask and "flask" or "charm",
									key = sName,
									label = sName .. ": " .. tostring((it and it.name) or "Active"),
									originalValue = true,
									sustainableValue = false,
									apply = function()
										engine.build.itemsTab.slots[sName].active = false
									end,
								}
							end
						end
					end
				end
			end

			-- Evaluate marginal impact of each active culprit via single CALCULATOR pass (no OnFrame!)
			local culprits = {}
			for _, act in ipairs(actions) do
				runtime.checkParentAlive()
				resetStateTablesOnly()
				act.apply()
				engine.build.configTab:BuildModList()
				local stepStats = evalCalculatorBuildStats()
				local stepDps = stepStats.EffectiveDPS
				local stepEhp = stepStats.TotalEHP
				local dpsDropPct = rawEffDps > 0 and ((rawEffDps - stepDps) / rawEffDps * 100.0) or 0.0
				local dpsInflationPct = stepDps > 0 and ((rawEffDps - stepDps) / stepDps * 100.0) or (rawEffDps > 0 and 100.0 or 0.0)
				local ehpDropPct = rawEhp > 0 and ((rawEhp - stepEhp) / rawEhp * 100.0) or 0.0
				local ehpInflationPct = stepEhp > 0 and ((rawEhp - stepEhp) / stepEhp * 100.0) or (rawEhp > 0 and 100.0 or 0.0)

				culprits[#culprits + 1] = {
					id = act.id,
					category = act.category,
					key = act.key,
					label = act.label,
					originalValue = act.originalValue,
					sustainableValue = act.sustainableValue,
					dpsWithout = stepDps,
					ehpWithout = stepEhp,
					dpsDropPct = dpsDropPct,
					dpsInflationPct = dpsInflationPct,
					ehpDropPct = ehpDropPct,
					ehpInflationPct = ehpInflationPct,
				}
			end

			table.sort(culprits, function(a, b)
				local ma = math.max(math.abs(a.dpsInflationPct), math.abs(a.ehpInflationPct))
				local mb = math.max(math.abs(b.dpsInflationPct), math.abs(b.ehpInflationPct))
				if ma == mb then return a.id < b.id end
				return ma > mb
			end)

			-- Apply ALL dewatering actions together for true sustainable Pinnacle Boss stats
			runtime.checkParentAlive()
			resetStateTablesOnly()
			for _, act in ipairs(actions) do
				act.apply()
			end
			engine.build.configTab:BuildModList()
			local sustainableStats
			if applyDewater then
				engine.refreshBuild()
				sustainableStats = stats.extractStatsTable()
			else
				sustainableStats = evalCalculatorBuildStats()
			end

			-- Evaluate alternate Weapon Set (Weapon Swap safety check) when swap weapons or passives exist
			local weaponSwap = nil
			local activeItemSet = engine.build.itemsTab and engine.build.itemsTab.activeItemSet
			if activeItemSet and sustainableStats.CalculatedWeaponSet then
				local swap1 = engine.build.itemsTab.slots["Weapon 1 Swap"]
				local swap2 = engine.build.itemsTab.slots["Weapon 2 Swap"]
				local hasSwapItem = ((swap1 and (swap1.selItemId or 0) ~= 0) or (swap2 and (swap2.selItemId or 0) ~= 0))
				local ws1Used, ws2Used = 0, 0
				if engine.build.spec and engine.build.spec.CountAllocNodes then
					local okCnt, _, _, _, _, c1, c2 = pcall(function() return engine.build.spec:CountAllocNodes() end)
					if okCnt then
						ws1Used = tonumber(c1) or 0
						ws2Used = tonumber(c2) or 0
					end
				end
				if hasSwapItem or ws1Used > 0 or ws2Used > 0 then
					local origUseSecond = activeItemSet.useSecondWeaponSet == true
					local okSwap, altStats = pcall(function()
						activeItemSet.useSecondWeaponSet = sustainableStats.CalculatedWeaponSet == 1
						if engine.build.itemsTab.BuildModList then
							engine.build.itemsTab:BuildModList()
						end
						return evalCalculatorBuildStats()
					end)
					activeItemSet.useSecondWeaponSet = origUseSecond
					if engine.build.itemsTab.BuildModList then
						pcall(function() engine.build.itemsTab:BuildModList() end)
					end
					if okSwap and type(altStats) == "table" then
						weaponSwap = {
							hasWeaponSwap = true,
							activeSet = sustainableStats.CalculatedWeaponSet,
							alternateSet = sustainableStats.CalculatedWeaponSet == 1 and 2 or 1,
							weaponSet1Passives = ws1Used,
							weaponSet2Passives = ws2Used,
							alternateStats = altStats.CalculatedWeaponSet ~= sustainableStats.CalculatedWeaponSet and altStats or nil,
						}
					end
				end
			end

			-- Inspect combo / multi-skill interactions under dewatered Pinnacle config
			local comboDiagnostics = {
				verglasActive = false,
				maxIceCrystalLife = 0,
				iceCrystalSkill = runtime.dkjson.null,
				verglasExtraColdPct = 0,
				mirrorOfRefractionActive = false,
				higherDpsGroups = {},
			}
			pcall(function()
				local groups = (engine.build.skillsTab and engine.build.skillsTab.socketGroupList) or {}
				local origMainSG = engine.build.mainSocketGroup
				local origCalcsSG = engine.build.calcsTab and engine.build.calcsTab.input and engine.build.calcsTab.input.skill_number or origMainSG
				local curMainGroup = groups[origMainSG]
				if curMainGroup and curMainGroup.gemList then
					for _, g in ipairs(curMainGroup.gemList) do
						if g.enabled and (g.skillId == "SupportVerglasPlayer" or g.nameSpec == "Verglas") then
							comboDiagnostics.verglasActive = true
						end
					end
				end
				for gIdx, sg in ipairs(groups) do
					if sg.enabled and sg.gemList and #sg.gemList > 0 then
						local hasMirror, hasIceCrystal, activeGem = false, false, nil
						for _, g in ipairs(sg.gemList) do
							if g.enabled then
								if g.skillId == "MirrorOfRefractionPlayer" or g.nameSpec == "Mirror of Refraction" then
									hasMirror = true
								end
								local sk = g.skillId and data.skills and data.skills[g.skillId]
								if sk and not sk.support then
									if not activeGem and not (sk.skillTypes and (sk.skillTypes[SkillType.Meta] or sk.skillTypes[SkillType.SummonTotem])) then
										activeGem = { gem = g, skill = sk }
									end
									if sk.skillTypes and sk.skillTypes[SkillType.IceCrystal] then
										hasIceCrystal = true
									end
								end
							end
						end
						if hasMirror then
							comboDiagnostics.mirrorOfRefractionActive = true
						end
						local isNonDamageBuff = activeGem and activeGem.skill.skillTypes and (
							activeGem.skill.skillTypes[SkillType.Aura]
							or activeGem.skill.skillTypes[SkillType.Herald]
							or activeGem.skill.skillTypes[SkillType.Buff]
							or activeGem.skill.skillTypes[SkillType.Hex]
							or activeGem.skill.skillTypes[SkillType.Mark]
							or activeGem.skill.skillTypes[SkillType.Warcry]
						)
						local isDefaultAttack = (sg.source == "Default Attack" or sg.source == "Thorns")
						if gIdx ~= origMainSG and not isDefaultAttack and (hasIceCrystal or (activeGem and not isNonDamageBuff)) then
							engine.build.mainSocketGroup = gIdx
							if engine.build.calcsTab and engine.build.calcsTab.input then
								engine.build.calcsTab.input.skill_number = gIdx
							end
							local gStats = evalCalculatorBuildStats()
							local icl = stats.safeNum(gStats.IceCrystalLife, 0)
							if icl > comboDiagnostics.maxIceCrystalLife then
								comboDiagnostics.maxIceCrystalLife = icl
								comboDiagnostics.iceCrystalSkill = tostring(gStats.CalculatedSkillName or (activeGem and activeGem.gem.nameSpec) or "Frost Wall")
							end
							local gDps = stats.safeNum(gStats.EffectiveDPS, 0)
							local baseSustDps = stats.safeNum(sustainableStats.EffectiveDPS, 0)
							if gDps >= 20000 and gDps > math.max(baseSustDps * 2.5, baseSustDps + 25000) then
								comboDiagnostics.higherDpsGroups[#comboDiagnostics.higherDpsGroups + 1] = {
									groupIndex = gIdx,
									skillName = tostring(gStats.CalculatedSkillName or (activeGem and activeGem.gem.nameSpec) or ("Group #" .. tostring(gIdx))),
									sustainableDps = gDps,
								}
							end
						end
					end
				end
				engine.build.mainSocketGroup = origMainSG
				if engine.build.calcsTab and engine.build.calcsTab.input then
					engine.build.calcsTab.input.skill_number = origCalcsSG
				end
				if comboDiagnostics.verglasActive and comboDiagnostics.maxIceCrystalLife > 0 then
					comboDiagnostics.verglasExtraColdPct = math.floor(comboDiagnostics.maxIceCrystalLife / 2000)
				end
				table.sort(comboDiagnostics.higherDpsGroups, function(a, b)
					return a.sustainableDps > b.sustainableDps
				end)
			end)

			local activeSkillTelemetry = nil
			local buffProvenance = {}
			pcall(function()
				local env = engine.build.calcsTab.calcs.buildOutput(engine.build, "CALCULATOR")
				local out = env and env.player and env.player.output or {}
				local ms = env and env.player and env.player.mainSkill or nil
				local ge = ms and ms.activeEffect and ms.activeEffect.grantedEffect or nil
				local parts = {}
				local groups = (engine.build.skillsTab and engine.build.skillsTab.socketGroupList) or {}
				local mainGroup = groups[engine.build.mainSocketGroup]
				if ge and type(ge.statSets) == "table" and #ge.statSets >= 1 and mainGroup then
					local origPart = mainGroup.mainActiveSkillCalcs
					for pIdx, sSet in ipairs(ge.statSets) do
						mainGroup.mainActiveSkillCalcs = pIdx
						local pEnv = engine.build.calcsTab.calcs.buildOutput(engine.build, "CALCULATOR")
						local pOut = pEnv and pEnv.player and pEnv.player.output or {}
						parts[#parts + 1] = {
							partIndex = pIdx,
							label = tostring(sSet.label or ge.name or ("Part " .. tostring(pIdx))),
							combinedDps = stats.safeNum(pOut.CombinedDPS, stats.safeNum(pOut.TotalDPS, 0)),
							averageDamage = stats.safeNum(pOut.AverageDamage, 0),
							speed = stats.safeNum(pOut.Speed, 0),
							hitChance = stats.safeNum(pOut.HitChance, 100),
						}
					end
					mainGroup.mainActiveSkillCalcs = origPart
				end
				local trigBy = ms and ms.triggeredBy and ms.triggeredBy.grantedEffect and ms.triggeredBy.grantedEffect.name or runtime.dkjson.null
				activeSkillTelemetry = {
					skillName = tostring((ge and ge.name) or sustainableStats.CalculatedSkillName or ""),
					totemLimit = math.floor(stats.safeNum(out.ActiveTotemLimit, 0)),
					triggeredBy = trigBy,
					triggerRateCap = stats.safeNum(out.TriggerRateCap, 0),
					skillTriggerRate = stats.safeNum(out.SkillTriggerRate, 0),
					parts = parts,
				}

				local function addProv(bucket, label)
					buffProvenance[bucket] = buffProvenance[bucket] or {}
					for _, ex in ipairs(buffProvenance[bucket]) do
						if ex == label then return end
					end
					table.insert(buffProvenance[bucket], label)
				end
				if env and env.modDB then
					for _, m in ipairs(env.modDB.mods["RageOnHit"] or {}) do
						addProv("Rage", tostring(m.source or "ModDB:RageOnHit"))
					end
					for _, m in ipairs(env.modDB.mods["MinimumRage"] or {}) do
						addProv("Rage", tostring(m.source or "ModDB:MinimumRage"))
					end
					for _, m in ipairs(env.modDB.mods["PowerChargeOnCrit"] or {}) do
						addProv("PowerCharges", tostring(m.source or "ModDB:PowerChargeOnCrit"))
					end
				end
				for gIdx, sg in ipairs(groups) do
					if sg.enabled ~= false and sg.gemList then
						local sSlot = tostring(sg.slot or "")
						local setLbl = "Both"
						if sSlot == "Weapon 1 Swap" or sSlot == "Weapon 2 Swap" or (sg.set1 == false and sg.set2 ~= false) then
							setLbl = "Set 2"
						elseif sSlot == "Weapon 1" or sSlot == "Weapon 2" or (sg.set2 == false and sg.set1 ~= false) then
							setLbl = "Set 1"
						end
						for _, g in ipairs(sg.gemList) do
							if g.enabled ~= false and g.nameSpec then
								local nm = tostring(g.nameSpec)
								local tag = nm .. " (Group #" .. tostring(gIdx) .. ", " .. setLbl .. ")"
								if nm == "Malice" or nm == "Eye of Winter" or nm == "Effigy of Cruelty" then
									addProv("CriticalWeakness", tag)
								elseif nm == "Combat Frenzy" or nm == "Sniper's Mark" then
									addProv("FrenzyCharges", tag)
								elseif nm == "Profane Ritual" or nm == "Lingering Illusion" then
									addProv("PowerCharges", tag)
								elseif nm == "Font of Rage" or nm == "Berserk" then
									addProv("Rage", tag)
								elseif nm == "Frost Bomb" or nm == "Conductivity" or nm == "Hypothermia" or nm == "Flammability" then
									addProv("Exposure", tag)
								end
							end
						end
					end
				end
			end)

			return {
				sustainableStats = sustainableStats,
				boss = engine.build.configTab.input.enemyIsBoss or "None",
				weaponSwap = weaponSwap,
				comboDiagnostics = comboDiagnostics,
				activeSkillTelemetry = activeSkillTelemetry,
				buffProvenance = buffProvenance,
				culprits = culprits,
				checkedLevers = #actions,
			}
		end)

		if not auditOk then
			restoreOriginalState(false)
			collectgarbage("collect")
			error("audit_build failed: " .. tostring(auditResult), 0)
		end

		local restoredVerified = true
		if applyDewater then
			if origPacked then
				table.insert(slotEntry.undoStack, origPacked)
				if #slotEntry.undoStack > slots.MAX_HISTORY then
					table.remove(slotEntry.undoStack, 1)
				end
				slotEntry.redoStack = {}
			end
			slotEntry.rev = (slotEntry.rev or 1) + 1
			slots.setSlotXml(slotEntry, engine.saveEngineToXML())
		else
			restoreOriginalState(false)
			local restoredStats = stats.extractStatsTable()
			restoredVerified = (math.abs(restoredStats.EffectiveDPS - rawStats.EffectiveDPS) < 1e-3)
				and (math.abs(restoredStats.TotalEHP - rawStats.TotalEHP) < 1e-3)
		end
		collectgarbage("collect")

		local sustDps = auditResult.sustainableStats.EffectiveDPS
		local sustEhp = auditResult.sustainableStats.TotalEHP
		local totalDpsInflationPct = sustDps > 0 and ((rawEffDps - sustDps) / sustDps * 100.0) or 0.0
		local totalEhpInflationPct = sustEhp > 0 and ((rawEhp - sustEhp) / sustEhp * 100.0) or 0.0

		local _, unselectedQuestRewards = stats.extractQuestRewardsInfo()

		return {
			slot = slotName,
			applied = applyDewater,
			character = stats.extractCharacterInfo(),
			skills = stats.extractSkillsInfo(),
			tree = stats.extractTreeInfo(),
			items = stats.extractItemsInfo(false),
			unselectedQuestRewards = unselectedQuestRewards,
			rawStats = rawStats,
			configuredBoss = origInput.enemyIsBoss or "None",
			auditedBoss = auditResult.boss,
			sustainableStats = auditResult.sustainableStats,
			weaponSwap = auditResult.weaponSwap,
			comboDiagnostics = auditResult.comboDiagnostics,
			activeSkillTelemetry = auditResult.activeSkillTelemetry,
			buffProvenance = auditResult.buffProvenance,
			totalDpsInflationPct = totalDpsInflationPct,
			totalEhpInflationPct = totalEhpInflationPct,
			checkedLevers = auditResult.checkedLevers,
			unparsedModifiers = unparsed,
			culprits = auditResult.culprits,
			restoredVerified = restoredVerified,
		}
	end
end
