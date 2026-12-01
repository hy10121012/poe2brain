-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(methods, runtime, engine, stats, slots)
	local CONTROLLED_METAMORPHOSIS_RINGS = {
		{ radiusIndex = 5, ringIndex = 1, label = "Very Small Ring (650-950)" },
		{ radiusIndex = 6, ringIndex = 2, label = "Small Ring (800-1100)" },
		{ radiusIndex = 7, ringIndex = 3, label = "Medium-Small Ring (950-1250)" },
		{ radiusIndex = 8, ringIndex = 4, label = "Medium Ring (1100-1400)" },
		{ radiusIndex = 9, ringIndex = 5, label = "Medium-Large Ring (1250-1550)" },
		{ radiusIndex = 10, ringIndex = 6, label = "Large Ring (1400-1700)" },
		{ radiusIndex = 11, ringIndex = 7, label = "Very Large Ring (1650-1950)" },
		{ radiusIndex = 12, ringIndex = 8, label = "Massive Ring (1800-2100)" },
	}

	methods.rank_radius_jewel_sockets = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		engine.build.spec:BuildAllDependsAndPaths()

		local statName = (params and params.stat) or "FullDPS"
		local topN = math.max(1, math.min(30, tonumber(params and params.topN) or 10))
		local maxSocketDist = tonumber(params and params.maxPathDist) or 10
		local jewelQuery = tostring((params and params.jewelName) or "Controlled Metamorphosis")
		local jLow = jewelQuery:lower()
		local isAgainstDarkness = jLow == "against the darkness" or jLow == "darkness" or jLow == "against"
		local isHeroicTragedy = jLow == "heroic tragedy"
		local isUndyingHate = jLow == "undying hate"
		local isTimeless = isHeroicTragedy or isUndyingHate
		if not isAgainstDarkness and not isTimeless and jLow ~= "controlled metamorphosis" then
			error("Unsupported radius jewel '" .. jewelQuery .. "'. Choose Controlled Metamorphosis, Against the Darkness, Heroic Tragedy, or Undying Hate.", 0)
		end
		local sampleRolls = nil
		local sampleJewel, sampleText
		local timelessVariants = nil
		if isAgainstDarkness then
			sampleRolls = {
				"Small Passive Skills in Radius also grant 1% increased maximum Life",
				"Notable Passive Skills in Radius also grant Gain 4% of Damage as Extra Lightning Damage",
			}
			sampleText = "Rarity: UNIQUE\nAgainst the Darkness\nTime-Lost Diamond\nRadius: Small\nImplicits: 0\n" .. table.concat(sampleRolls, "\n")
			sampleJewel = new("Item"):Item(sampleText)
		elseif isHeroicTragedy then
			sampleRolls = { "Vorana (Circular Teachings)", "Medved (Vorana/Medved/Olroth Kalguuran Conquest)", "Olroth (Knightly Tenets)" }
			timelessVariants = {}
			for vIdx, leader in ipairs({ "Vorana", "Medved", "Olroth" }) do
				local txt = string.format(
					"Rarity: UNIQUE\nHeroic Tragedy\nTimeless Jewel\nRadius: Very Large\nImplicits: 0\nRemembrancing 1000 songworthy deeds by the line of %s\nPassives in radius are Conquered by the Kalguur",
					leader
				)
				timelessVariants[#timelessVariants + 1] = { index = vIdx, leader = leader, text = txt, item = new("Item"):Item(txt) }
			end
		elseif isUndyingHate then
			sampleRolls = { "Amanamu", "Kulemak", "Kurgal", "Tecrod", "Ulaman" }
			timelessVariants = {}
			for vIdx, leader in ipairs({ "Amanamu", "Kulemak", "Kurgal", "Tecrod", "Ulaman" }) do
				local txt = string.format(
					"Rarity: UNIQUE\nUndying Hate\nTimeless Jewel\nRadius: Very Large\nImplicits: 0\nGlorifying the defilement of 1000 souls in tribute to %s\nPassives in radius are Conquered by the Abyssals",
					leader
				)
				timelessVariants[#timelessVariants + 1] = { index = vIdx, leader = leader, text = txt, item = new("Item"):Item(txt) }
			end
		end

		local calcFunc, baseOut = engine.build.calcsTab:GetMiscCalculator()
		local baseStats = stats.extractStatsTable(baseOut)
		if (statName == "FullDPS" or statName == "EffectiveDPS") and stats.safeNum(baseStats.FullDPS, 0) <= 0 and stats.safeNum(baseStats.EffectiveDPS, 0) > 0 then
			statName = "EffectiveDPS"
		end
		if type(baseStats[statName]) ~= "number" then error("Unknown PoB2 stat: " .. statName, 0) end
		local baseVal = baseStats[statName]
		local useFullDPS = (statName == "FullDPS") and (stats.safeNum(baseStats.FullDPS, 0) > 0)
		local prepassStat = (useFullDPS and stats.safeNum(baseStats.CombinedDPS, 0) > 0) and "CombinedDPS" or statName
		local basePrepassVal = stats.safeNum(baseStats[prepassStat], baseVal)
		local isOffenceOnly = (statName == "FullDPS" or statName == "EffectiveDPS" or statName == "CombinedDPS" or statName == "TotalDPS")
		local fastOpts = {
			requirementsItems = true,
			requirementsGems = true,
			skills = true,
			skipEHP = isOffenceOnly,
		}

		local singleCache = {}
		local candidates = {}

		for nodeId, sockNode in pairs(engine.build.spec.nodes or {}) do
			local isSocket = (sockNode.type == "Socket" or sockNode.isJewelSocket == true) and not sockNode.ascendancyName
			if isSocket and type(sockNode.nodesInRadius) == "table" then
				local sockAlloc = sockNode.alloc == true
				local sockDist = sockAlloc and 0 or (tonumber(sockNode.pathDist) or 1000)
				if sockDist <= maxSocketDist then
					runtime.checkParentAlive()
					if isAgainstDarkness then
						local inRadius = sockNode.nodesInRadius[sampleJewel.jewelRadiusIndex] or {}
						local pathNodeIds = {}
						if not sockAlloc and sockNode.path then
							for _, pNode in ipairs(sockNode.path) do
								if pNode.id then pathNodeIds[pNode.id] = true end
							end
						end
						local allocNotables = {}
						local pathNotables = {}
						local allocSmalls = 0
						local nearUnallocNotables = {}
						for rId, rawNode in pairs(inRadius) do
							local rNode = (engine.build.spec.nodes and engine.build.spec.nodes[rId]) or rawNode
							if not rNode.ascendancyName then
								if rNode.alloc then
									if rNode.type == "Notable" then
										allocNotables[#allocNotables + 1] = stats.stripPobColorCodes(rNode.dn or tostring(rNode.id))
									elseif rNode.type == "Normal" then
										allocSmalls = allocSmalls + 1
									end
								elseif pathNodeIds[rNode.id] then
									if rNode.type == "Notable" then
										pathNotables[#pathNotables + 1] = stats.stripPobColorCodes(rNode.dn or tostring(rNode.id))
									elseif rNode.type == "Normal" then
										allocSmalls = allocSmalls + 1
									end
								elseif rNode.type == "Notable" then
									nearUnallocNotables[#nearUnallocNotables + 1] = stats.stripPobColorCodes(rNode.dn or tostring(rNode.id))
								end
							end
						end
						table.sort(allocNotables)
						table.sort(pathNotables)
						table.sort(nearUnallocNotables)
						local effectiveNotables = #allocNotables + #pathNotables
						if effectiveNotables > 0 or allocSmalls > 0 then
							local addSet = {}
							if not sockAlloc and sockNode.path then
								for _, pNode in ipairs(sockNode.path) do
									if not pNode.alloc then addSet[pNode] = true end
								end
							end
							local calcArgs = { addNodes = addSet, repSlotName = "Jewel " .. tostring(nodeId), repItem = sampleJewel }
							local simStats = stats.extractStatsTable(calcFunc(calcArgs, useFullDPS))
							local newVal = stats.safeNum(simStats[statName], simStats.EffectiveDPS)
							local delta = newVal - baseVal
							local pct = baseVal > 0 and (delta / baseVal * 100.0) or 0.0
							local totalSpent = sockDist
							local pts = math.max(1, totalSpent)
							local activeRingNotables = {}
							for _, nm in ipairs(allocNotables) do activeRingNotables[#activeRingNotables + 1] = nm end
							for _, nm in ipairs(pathNotables) do activeRingNotables[#activeRingNotables + 1] = nm end
							candidates[#candidates + 1] = {
								jewelName = "Against the Darkness",
								socketNodeId = nodeId,
								socketName = stats.stripPobColorCodes(sockNode.dn or ("Jewel Socket #" .. tostring(nodeId))),
								socketAllocated = sockAlloc,
								socketPathDist = sockDist,
								ringIndex = sampleJewel.jewelRadiusIndex,
								ringLabel = "Small Radius",
								allocatedNotablesInRadius = #allocNotables + #pathNotables,
								allocatedSmallsInRadius = allocSmalls,
								ringNotables = activeRingNotables,
								nearbyUnallocatedNotables = nearUnallocNotables,
								totalPointsSpent = totalSpent,
								normalPointsSaved = 0,
								stat = statName,
								before = baseVal,
								after = newVal,
								delta = delta,
								pct = pct,
								perPointDelta = delta / pts,
								perPointPct = pct / pts,
							}
						end
					elseif isTimeless and timelessVariants then
						local rIndex = timelessVariants[1].item.jewelRadiusIndex or 4
						local inRadius = sockNode.nodesInRadius[rIndex] or {}
						local keystonesInRad = {}
						local allocNotables = {}
						local allocSmalls = 0
						for rId, rawNode in pairs(inRadius) do
							local rNode = (engine.build.spec.nodes and engine.build.spec.nodes[rId]) or rawNode
							if not rNode.ascendancyName then
								if rNode.type == "Keystone" then
									keystonesInRad[#keystonesInRad + 1] = rNode
								elseif rNode.alloc then
									if rNode.type == "Notable" then
										allocNotables[#allocNotables + 1] = stats.stripPobColorCodes(rNode.dn or tostring(rNode.id))
									elseif rNode.type == "Normal" then
										allocSmalls = allocSmalls + 1
									end
								end
							end
						end
						if #keystonesInRad > 0 or #allocNotables > 0 or allocSmalls > 0 then
							local baseAddSet = {}
							if not sockAlloc and sockNode.path then
								for _, pNode in ipairs(sockNode.path) do
									if not pNode.alloc then baseAddSet[pNode] = true end
								end
							end
							local ksTargets = { { ks = nil, extraPts = 0 } }
							for _, ksNode in ipairs(keystonesInRad) do
								if not ksNode.alloc and ksNode.path and (tonumber(ksNode.pathDist) or 100) <= 6 then
									ksTargets[#ksTargets + 1] = { ks = ksNode, extraPts = tonumber(ksNode.pathDist) or 1 }
								end
							end
							for _, vInfo in ipairs(timelessVariants) do
								for _, kt in ipairs(ksTargets) do
									local addSet = {}
									for nRef, _ in pairs(baseAddSet) do addSet[nRef] = true end
									local extraCnt = 0
									if kt.ks and kt.ks.path then
										for _, pNode in ipairs(kt.ks.path) do
											if not pNode.alloc and not addSet[pNode] then
												addSet[pNode] = true
												extraCnt = extraCnt + 1
											end
										end
									end
									local calcArgs = {
										addNodes = addSet,
										repSlotName = "Jewel " .. tostring(nodeId),
										repItem = vInfo.item,
									}
									local simStats = stats.extractStatsTable(calcFunc(calcArgs, useFullDPS))
									local newVal = stats.safeNum(simStats[statName], simStats.EffectiveDPS)
									local delta = newVal - baseVal
									local pct = baseVal > 0 and (delta / baseVal * 100.0) or 0.0
									local spent = sockDist + extraCnt
									local pts = math.max(1, spent)
									local ksSuffix = kt.ks and (" + Keystone: " .. stats.stripPobColorCodes(kt.ks.dn or "")) or ""
									candidates[#candidates + 1] = {
										jewelName = isHeroicTragedy and "Heroic Tragedy" or "Undying Hate",
										socketNodeId = nodeId,
										socketName = stats.stripPobColorCodes(sockNode.dn or ("Jewel Socket #" .. tostring(nodeId))),
										socketAllocated = sockAlloc,
										socketPathDist = sockDist,
										ringIndex = vInfo.index,
										ringLabel = "Tribute: " .. vInfo.leader .. ksSuffix,
										allocatedNotablesInRadius = #allocNotables,
										allocatedSmallsInRadius = allocSmalls,
										ringNotables = allocNotables,
										nearbyUnallocatedNotables = {},
										totalPointsSpent = spent,
										normalPointsSaved = 0,
										stat = statName,
										before = baseVal,
										after = newVal,
										delta = delta,
										pct = pct,
										perPointDelta = delta / pts,
										perPointPct = pct / pts,
									}
								end
							end
						end
					else
						for _, ringInfo in ipairs(CONTROLLED_METAMORPHOSIS_RINGS) do
							local inRing = sockNode.nodesInRadius[ringInfo.radiusIndex] or {}
							local posNodes = {}
							local notableNames = {}
							local sumSingleDelta = 0
							local savedTravelPts = 0
							for rId, rawNode in pairs(inRing) do
								local rNode = (engine.build.spec.nodes and engine.build.spec.nodes[rId]) or rawNode
								if rNode.type == "Notable" and not rNode.ascendancyName and not rNode.alloc and rNode.modKey and rNode.modKey ~= "" then
									if not singleCache[rNode.modKey] then
										singleCache[rNode.modKey] = stats.extractStatsTable(calcFunc({ addNodes = { [rNode] = true } }, false, fastOpts))
									end
									local sStats = singleCache[rNode.modKey]
									local sDelta = stats.safeNum(sStats[prepassStat], sStats.EffectiveDPS) - basePrepassVal
									if sDelta > 0 then
										posNodes[#posNodes + 1] = { node = rNode, delta = sDelta }
										sumSingleDelta = sumSingleDelta + sDelta
										local normalDist = tonumber(rNode.pathDist) or 4
										if normalDist < 500 and normalDist > 1 then
											savedTravelPts = savedTravelPts + (normalDist - 1)
										end
									end
								end
							end
							if #posNodes > 0 then
								table.sort(posNodes, function(a, b) return a.delta > b.delta end)
								for _, pn in ipairs(posNodes) do
									notableNames[#notableNames + 1] = stats.stripPobColorCodes(pn.node.dn or tostring(pn.node.id))
								end
								local totalPts = sockDist + #posNodes
								candidates[#candidates + 1] = {
									_posNodes = posNodes,
									_sockNode = sockNode,
									jewelName = "Controlled Metamorphosis",
									socketNodeId = nodeId,
									socketName = stats.stripPobColorCodes(sockNode.dn or ("Jewel Socket #" .. tostring(nodeId))),
									socketAllocated = sockAlloc,
									socketPathDist = sockDist,
									ringIndex = ringInfo.ringIndex,
									ringLabel = ringInfo.label,
									allocatedNotablesInRadius = 0,
									allocatedSmallsInRadius = 0,
									ringNotables = notableNames,
									nearbyUnallocatedNotables = notableNames,
									totalPointsSpent = totalPts,
									normalPointsSaved = math.max(0, savedTravelPts - sockDist),
									stat = statName,
									before = baseVal,
									after = baseVal + sumSingleDelta,
									delta = sumSingleDelta,
									pct = baseVal > 0 and (sumSingleDelta / baseVal * 100.0) or 0.0,
									perPointDelta = sumSingleDelta / math.max(1, totalPts),
									perPointPct = (baseVal > 0 and (sumSingleDelta / baseVal * 100.0) or 0.0) / math.max(1, totalPts),
								}
							end
						end
					end
				end
			end
		end

		if isAgainstDarkness then
			for _, c in ipairs(candidates) do
				local slotName = "Jewel " .. tostring(c.socketNodeId)
				local slot = engine.build.itemsTab.slots[slotName]
				if c.socketAllocated and slot.selItemId ~= 0 then
					-- Replacing a socketed jewel can change passive connectivity and conquered nodes.
					local measured = stats.extractStatsTable(engine.measureEquippedReplacement(slotName, new("Item"):Item(sampleText)))
					c.after = measured[statName]
					c.delta = c.after - baseVal
					c.pct = baseVal > 0 and c.delta / baseVal * 100 or 0
					c.perPointDelta, c.perPointPct = c.delta, c.pct
				end
			end
		end
		table.sort(candidates, function(a, b)
			if math.abs(a.perPointDelta - b.perPointDelta) > 1e-4 then
				return a.perPointDelta > b.perPointDelta
			end
			return a.delta > b.delta
		end)

		local trimmed = {}
		for i = 1, math.min(#candidates, topN) do
			local c = candidates[i]
			if c._posNodes then
				local addSet = {}
				if not c.socketAllocated and c._sockNode.path then
					for _, pNode in ipairs(c._sockNode.path) do
						if not pNode.alloc then addSet[pNode] = true end
					end
				end
				for _, pn in ipairs(c._posNodes) do
					addSet[pn.node] = true
				end
				local exactStats = stats.extractStatsTable(calcFunc({ addNodes = addSet }, useFullDPS))
				local exactAfter = stats.safeNum(exactStats[statName], exactStats.EffectiveDPS)
				local exactDelta = exactAfter - baseVal
				local exactPct = baseVal > 0 and (exactDelta / baseVal * 100.0) or 0.0
				local pts = math.max(1, c.totalPointsSpent)
				c.after = exactAfter
				c.delta = exactDelta
				c.pct = exactPct
				c.perPointDelta = exactDelta / pts
				c.perPointPct = exactPct / pts
				c._posNodes = nil
				c._sockNode = nil
			end
			trimmed[i] = c
		end

		table.sort(trimmed, function(a, b)
			if math.abs(a.perPointDelta - b.perPointDelta) > 1e-4 then
				return a.perPointDelta > b.perPointDelta
			end
			return a.delta > b.delta
		end)

		calcFunc, baseOut = nil, nil
		collectgarbage("collect")

		local canonicalJewelName = "Controlled Metamorphosis"
		if isAgainstDarkness then
			canonicalJewelName = "Against the Darkness"
		elseif isHeroicTragedy then
			canonicalJewelName = "Heroic Tragedy"
		elseif isUndyingHate then
			canonicalJewelName = "Undying Hate"
		end

		return {
			slot = slotName,
			jewelName = canonicalJewelName,
			stat = statName,
			baseValue = baseVal,
			sampleRolls = (isAgainstDarkness or isTimeless) and sampleRolls or nil,
			count = #trimmed,
			candidates = trimmed,
		}
	end
end
