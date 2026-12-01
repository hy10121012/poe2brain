-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.

return function(methods, runtime, engine, stats, slots)
	methods.diff_passive_nodes = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		engine.build.spec:BuildAllDependsAndPaths()
		local calcFunc, baseOut = engine.build.calcsTab:GetMiscCalculator()

		local addSet = {}
		local remSet = {}
		local addedDetails = {}
		local removedDetails = {}

		for _, rawId in ipairs((params and params.addNodeIds) or {}) do
			local nid = tonumber(rawId)
			local node = nid and engine.build.spec.nodes[nid]
			if not node then
				error("Unknown passive nodeId " .. tostring(rawId), 0)
			end
			if params.includePath and node.path and not node.alloc then
				for _, pNode in ipairs(node.path) do
					if not pNode.alloc and not addSet[pNode] then
						addSet[pNode] = true
						addedDetails[#addedDetails + 1] = { id = pNode.id, name = pNode.dn or "", type = pNode.type or "Normal" }
					end
				end
			elseif not addSet[node] then
				addSet[node] = true
				addedDetails[#addedDetails + 1] = { id = node.id, name = node.dn or "", type = node.type or "Normal" }
			end
		end

		for _, rawId in ipairs((params and params.removeNodeIds) or {}) do
			local nid = tonumber(rawId)
			local node = nid and engine.build.spec.nodes[nid]
			if not node then
				error("Unknown passive nodeId " .. tostring(rawId), 0)
			end
			if params.includeDependents and node.depends and node.alloc then
				for _, dNode in ipairs(node.depends) do
					if dNode.alloc and not remSet[dNode] then
						remSet[dNode] = true
						removedDetails[#removedDetails + 1] = { id = dNode.id, name = dNode.dn or "", type = dNode.type or "Normal" }
					end
				end
			elseif not remSet[node] then
				remSet[node] = true
				removedDetails[#removedDetails + 1] = { id = node.id, name = node.dn or "", type = node.type or "Normal" }
			end
		end

		local calcParams = {}
		if next(addSet) ~= nil then calcParams.addNodes = addSet end
		if next(remSet) ~= nil then calcParams.removeNodes = remSet end

		local newOut = calcFunc(calcParams, true)
		local comp = stats.buildStatComparison(baseOut, newOut)
		return {
			slot = slotName,
			addedNodes = addedDetails,
			removedNodes = removedDetails,
			netPointDelta = #addedDetails - #removedDetails,
			before = comp.before,
			after = comp.after,
			delta = comp.delta,
			pctChange = comp.pctChange,
		}
	end

	methods.rank_passive_notables = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		engine.build.spec:BuildAllDependsAndPaths()

		local statName = (params and params.stat) or "EffectiveDPS"
		local maxPathDist = tonumber(params and params.maxPathDist) or 8
		local topN = tonumber(params and params.topN) or 15
		local includeKeystones = (params and params.includeKeystones) == true
		local sortBy = (params and params.sortBy) or "perPoint" -- "perPoint" | "total" | "anoint"

		local calcFunc, baseOut = engine.build.calcsTab:GetMiscCalculator()
		local baseStats = stats.extractStatsTable(baseOut)
		if (statName == "FullDPS" or statName == "EffectiveDPS") and stats.safeNum(baseStats.FullDPS, 0) <= 0 and stats.safeNum(baseStats.EffectiveDPS, 0) > 0 then
			statName = "EffectiveDPS"
		end
		local baseVal = stats.safeNum(baseStats[statName], baseStats.EffectiveDPS)
		local useFullDPS = (statName == "FullDPS") and (stats.safeNum(baseStats.FullDPS, 0) > 0)

		local t0 = os.clock()
		local singleCache = {}
		local candidates = {}
		local fastAnointPrepass = (sortBy == "anoint" and useFullDPS)
		local prepassStat = fastAnointPrepass and "CombinedDPS" or statName
		local basePrepassVal = stats.safeNum(baseStats[prepassStat], baseVal)
		local isOffenceOnly = (
			statName == "FullDPS"
			or statName == "EffectiveDPS"
			or statName == "CombinedDPS"
			or statName == "TotalDPS"
		)
		local fastNodeFastSkillsOpts = {
			requirementsItems = true,
			requirementsGems = true,
			skills = true,
			skipEHP = isOffenceOnly,
		}
		local fastNodeRebuildSkillsOpts = {
			requirementsItems = true,
			requirementsGems = true,
			skipEHP = isOffenceOnly,
		}
		local fastFullDpsOnlyOpts = {
			requirementsItems = true,
			requirementsGems = true,
			skills = true,
			skipEHP = true,
			fullDPSOnly = true,
		}
		local grantedPassives = (engine.build.calcsTab and engine.build.calcsTab.mainEnv and engine.build.calcsTab.mainEnv.grantedPassives) or {}
		local loopCounter = 0

		for nodeId, node in pairs(engine.build.spec.nodes or {}) do
			loopCounter = loopCounter + 1
			if loopCounter % 32 == 0 then runtime.checkParentAlive() end
			local isTargetType = (node.type == "Notable") or (includeKeystones and node.type == "Keystone")
			local canAnoint = (sortBy ~= "anoint") or (type(node.recipe) == "table" and #node.recipe > 0 and not grantedPassives[nodeId])
			if isTargetType and canAnoint and not node.ascendancyName and not node.alloc and node.modKey and node.modKey ~= "" then
				local dist = tonumber(node.pathDist) or 1000
				if sortBy == "anoint" or dist <= maxPathDist then
					if not singleCache[node.modKey] then
						runtime.checkParentAlive()
						local nOpts = node.grantedSkills and fastNodeRebuildSkillsOpts or fastNodeFastSkillsOpts
						singleCache[node.modKey] = stats.extractStatsTable(calcFunc({ addNodes = { [node] = true } }, not fastAnointPrepass and useFullDPS, nOpts))
					end
					local singleStats = singleCache[node.modKey]
					local singleVal = stats.safeNum(singleStats[prepassStat], singleStats.EffectiveDPS)
					local singleDelta = singleVal - basePrepassVal

					local fullPathDelta = singleDelta
					local pathIds = {}
					if singleDelta > 0.001 and sortBy ~= "anoint" and dist <= maxPathDist and node.path and #node.path > 0 then
						local pathSet = {}
						local pathHasGrantedSkill = false
						for _, pNode in ipairs(node.path) do
							if not pNode.alloc then
								pathSet[pNode] = true
								pathIds[#pathIds + 1] = pNode.id
								if pNode.grantedSkills then pathHasGrantedSkill = true end
							end
						end
						if dist > 1 and next(pathSet) ~= nil then
							runtime.checkParentAlive()
							local pOpts = pathHasGrantedSkill and fastNodeRebuildSkillsOpts or fastNodeFastSkillsOpts
							local pathStats = stats.extractStatsTable(calcFunc({ addNodes = pathSet }, useFullDPS, pOpts))
							fullPathDelta = stats.safeNum(pathStats[statName], pathStats.EffectiveDPS) - baseVal
						end
					end

					local effectiveDist = (dist > 0 and dist < 1000) and dist or 1
					local perPointDelta = (dist < 1000) and (fullPathDelta / effectiveDist) or 0

					if singleDelta > 0.001 or fullPathDelta > 0.001 then
						candidates[#candidates + 1] = {
							_nodeRef = node,
							nodeId = nodeId,
							stringId = node.stringId or runtime.dkjson.null,
							name = node.dn or "",
							type = node.type or "Notable",
							stats = node.sd or {},
							recipe = node.recipe or {},
							pathDist = dist < 1000 and dist or runtime.dkjson.null,
							pathNodeIds = pathIds,
							singleNodeDelta = singleDelta,
							singleNodePct = basePrepassVal > 0 and (singleDelta / basePrepassVal * 100.0) or 0.0,
							fullPathDelta = fullPathDelta,
							fullPathPct = baseVal > 0 and (fullPathDelta / baseVal * 100.0) or 0.0,
							perPointDelta = perPointDelta,
							perPointPct = baseVal > 0 and (perPointDelta / baseVal * 100.0) or 0.0,
						}
					end
				end
			end
		end

		-- Refine top anoint candidates with exact FullDPS multi-skill pass
		if fastAnointPrepass and #candidates > 0 then
			table.sort(candidates, function(a, b) return a.singleNodeDelta > b.singleNodeDelta end)
			local refineLimit = math.min(#candidates, math.max(topN * 2, 16))
			local refined = {}
			local exactCache = {}
			for i = 1, refineLimit do
				runtime.checkParentAlive()
				local c = candidates[i]
				local nd = c._nodeRef
				if not exactCache[nd.modKey] then
					local rOpts = nd.grantedSkills and fastNodeRebuildSkillsOpts or fastFullDpsOnlyOpts
					exactCache[nd.modKey] = stats.extractStatsTable(calcFunc({ addNodes = { [nd] = true } }, true, rOpts))
				end
				local exVal = stats.safeNum(exactCache[nd.modKey][statName], exactCache[nd.modKey].EffectiveDPS)
				local exDelta = exVal - baseVal
				c.singleNodeDelta = exDelta
				c.singleNodePct = baseVal > 0 and (exDelta / baseVal * 100.0) or 0.0
				c.fullPathDelta = exDelta
				c.fullPathPct = c.singleNodePct
				c._nodeRef = nil
				if exDelta > 0.001 then
					refined[#refined + 1] = c
				end
			end
			candidates = refined
		else
			for _, c in ipairs(candidates) do c._nodeRef = nil end
		end
		singleCache, calcFunc, baseOut = nil, nil, nil
		collectgarbage("collect")

		table.sort(candidates, function(a, b)
			if sortBy == "anoint" then
				return a.singleNodeDelta > b.singleNodeDelta
			elseif sortBy == "total" then
				return a.fullPathDelta > b.fullPathDelta
			end
			if math.abs(a.perPointDelta - b.perPointDelta) > 1e-6 then
				return a.perPointDelta > b.perPointDelta
			end
			return a.singleNodeDelta > b.singleNodeDelta
		end)

		local top = {}
		for i = 1, math.min(topN, #candidates) do
			top[i] = candidates[i]
		end

		return {
			slot = slotName,
			stat = statName,
			baseValue = baseVal,
			maxPathDist = maxPathDist,
			sortBy = sortBy,
			evaluatedCount = #candidates,
			elapsedMs = (os.clock() - t0) * 1000.0,
			notables = top,
		}
	end

	methods.alloc_nodes = function(params)
		if not params or type(params.nodeIds) ~= "table" or #params.nodeIds == 0 then
			error("params.nodeIds (non-empty array of passive node IDs) is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, true)
		slots.pushUndoSnapshot(entry)
		engine.build.spec:BuildAllDependsAndPaths()
		local allocated = {}
		for _, rawId in ipairs(params.nodeIds) do
			local nid = tonumber(rawId)
			local node = nid and engine.build.spec.nodes[nid]
			if not node then
				error("Unknown passive nodeId " .. tostring(rawId), 0)
			end
			if params.connectPath ~= false and node.path and #node.path > 0 then
				engine.build.spec:AllocNode(node)
			else
				node.alloc = true
				engine.build.spec.allocNodes[nid] = node
				engine.build.spec:BuildAllDependsAndPaths()
			end
			allocated[#allocated + 1] = nid
		end
		slots.finalizeSlotMutation(entry)
		return {
			ok = true,
			slot = slotName,
			rev = entry.rev,
			allocated = allocated,
			tree = stats.extractTreeInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.dealloc_nodes = function(params)
		if not params or type(params.nodeIds) ~= "table" or #params.nodeIds == 0 then
			error("params.nodeIds (non-empty array of passive node IDs) is required", 0)
		end
		local slotName = slots.normalizeSlotName(params, "slot")
		local entry = slots.ensureSlot(slotName, false)
		slots.pushUndoSnapshot(entry)
		for _, rawId in ipairs(params.nodeIds) do
			local nid = tonumber(rawId)
			local node = nid and engine.build.spec.nodes[nid]
			if node and node.alloc then
				engine.build.spec:DeallocNode(node)
			end
		end
		slots.finalizeSlotMutation(entry)
		return {
			ok = true,
			slot = slotName,
			rev = entry.rev,
			tree = stats.extractTreeInfo(),
			stats = stats.extractStatsTable(),
		}
	end

	methods.search_nodes = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		engine.build.spec:BuildAllDependsAndPaths()
		local q = tostring((params and params.query) or ""):lower()
		local onlyType = params and params.nodeType -- "Notable" | "Keystone" | "Normal"
		local limit = tonumber(params and params.limit) or 25
		local matches = {}
		for nodeId, node in pairs(engine.build.spec.nodes or {}) do
			if type(nodeId) == "number" and node.dn and node.dn ~= "" then
				if not onlyType or node.type == onlyType then
					local hit = (q == "") or (node.dn:lower():find(q, 1, true) ~= nil)
					if not hit and node.sd then
						for _, line in ipairs(node.sd) do
							if line:lower():find(q, 1, true) then
								hit = true
								break
							end
						end
					end
					if hit then
						matches[#matches + 1] = {
							id = nodeId,
							stringId = node.stringId or runtime.dkjson.null,
							name = node.dn,
							type = node.type or "Normal",
							ascendancyName = node.ascendancyName or runtime.dkjson.null,
							allocated = node.alloc == true,
							pathDist = node.pathDist or runtime.dkjson.null,
							stats = node.sd or {},
							recipe = node.recipe or {},
						}
					end
				end
			end
		end
		table.sort(matches, function(a, b)
			if a.allocated ~= b.allocated then return a.allocated end
			local da = type(a.pathDist) == "number" and a.pathDist or 9999
			local db = type(b.pathDist) == "number" and b.pathDist or 9999
			if da ~= db then return da < db end
			return a.id < b.id
		end)
		local out = {}
		for i = 1, math.min(limit, #matches) do out[i] = matches[i] end
		return { slot = slotName, total = #matches, nodes = out }
	end

	methods.search_passive_tree = function(params)
		local slotName = slots.normalizeSlotName(params, "slot")
		slots.ensureSlot(slotName, false)
		engine.build.spec:BuildAllDependsAndPaths()

		local rawQuery = tostring((params and params.query) or ""):lower()
		if rawQuery == "" then
			error("params.query is required for search_passive_tree", 0)
		end
		local maxDist = tonumber(params and params.maxPathDist) or 30
		local topN = math.max(1, math.min(30, tonumber(params and params.topN) or 12))
		local budgetPoints = tonumber(params and params.budgetPoints) or 0

		local calcFunc, baseOut = engine.build.calcsTab:GetMiscCalculator()
		local baseStats = stats.extractStatsTable(baseOut)
		local baseDps = stats.safeNum(baseStats.EffectiveDPS, 0)
		local baseEhp = stats.safeNum(baseStats.TotalEHP, 0)

		local qTokens = {}
		for tok in rawQuery:gmatch("%S+") do
			qTokens[#qTokens + 1] = tok
		end

		local matches = {}
		for nodeId, node in pairs(engine.build.spec.nodes or {}) do
			if (node.type == "Notable" or node.type == "Keystone") and not node.ascendancyName and not node.alloc then
				local dist = tonumber(node.pathDist) or 1000
				if dist <= maxDist then
					local hay = ((node.dn or "") .. "\n" .. table.concat(node.sd or {}, "\n")):lower()
					local okMatch = true
					for _, tok in ipairs(qTokens) do
						if not hay:find(tok, 1, true) then
							okMatch = false
							break
						end
					end
					if okMatch then
						runtime.checkParentAlive()
						local pathIds = {}
						local pathSet = {}
						for _, pNode in ipairs(node.path or {}) do
							if not pNode.alloc then
								pathSet[pNode] = true
								pathIds[#pathIds + 1] = pNode.id
							end
						end
						local pStats = next(pathSet) and stats.extractStatsTable(calcFunc({ addNodes = pathSet }, false)) or baseStats
						local dpsDelta = stats.safeNum(pStats.EffectiveDPS, 0) - baseDps
						local ehpDelta = stats.safeNum(pStats.TotalEHP, 0) - baseEhp
						local effDist = math.max(1, dist)
						matches[#matches + 1] = {
							_node = node,
							nodeId = nodeId,
							stringId = node.stringId or runtime.dkjson.null,
							name = node.dn or "",
							type = node.type or "Notable",
							stats = node.sd or {},
							recipe = node.recipe or {},
							pathDist = dist,
							pathNodeIds = pathIds,
							singleNodeDelta = dpsDelta,
							singleNodePct = baseDps > 0 and (dpsDelta / baseDps * 100.0) or 0.0,
							fullPathDelta = dpsDelta,
							fullPathPct = baseDps > 0 and (dpsDelta / baseDps * 100.0) or 0.0,
							ehpPathDelta = ehpDelta,
							perPointDelta = dpsDelta / effDist,
							perPointPct = baseDps > 0 and ((dpsDelta / effDist) / baseDps * 100.0) or 0.0,
						}
					end
				end
			end
		end

		table.sort(matches, function(a, b)
			if a.pathDist ~= b.pathDist then return a.pathDist < b.pathDist end
			return (a.fullPathDelta + a.ehpPathDelta) > (b.fullPathDelta + b.ehpPathDelta)
		end)

		local plannedNotables, plannedIds = {}, {}
		local planDpsDelta, planEhpDelta, pointsUsed = 0, 0, 0
		if budgetPoints > 0 and #matches > 0 then
			local chosenSet = {}
			for _, m in ipairs(matches) do
				local addList = {}
				for _, pNode in ipairs(m._node.path or {}) do
					if not pNode.alloc and not chosenSet[pNode] then
						addList[#addList + 1] = pNode
					end
				end
				if #addList > 0 and (pointsUsed + #addList) <= budgetPoints then
					for _, pNode in ipairs(addList) do
						chosenSet[pNode] = true
						plannedIds[#plannedIds + 1] = pNode.id
					end
					pointsUsed = pointsUsed + #addList
					plannedNotables[#plannedNotables + 1] = m.name
				end
			end
			if next(chosenSet) then
				local finStats = stats.extractStatsTable(calcFunc({ addNodes = chosenSet }, false))
				planDpsDelta = stats.safeNum(finStats.EffectiveDPS, 0) - baseDps
				planEhpDelta = stats.safeNum(finStats.TotalEHP, 0) - baseEhp
			end
		end

		local outMatches = {}
		for i = 1, math.min(#matches, topN) do
			matches[i]._node = nil
			outMatches[i] = matches[i]
		end
		calcFunc, baseOut = nil, nil
		collectgarbage("collect")

		return {
			slot = slotName,
			query = rawQuery,
			matches = outMatches,
			plannedNotables = plannedNotables,
			plannedPathNodeIds = plannedIds,
			pointsUsed = pointsUsed,
			dpsDelta = planDpsDelta,
			ehpDelta = planEhpDelta,
		}
	end
end
