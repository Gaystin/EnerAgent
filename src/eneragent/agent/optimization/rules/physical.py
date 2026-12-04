from __future__ import annotations

import os

from eppy.modeleditor import IDF


class PhysicalRules:
    def _enforce_no_reverse_energy_updates(self, target_updates):
        """强制纠正会导致反优化方向的数值修改，确保关键负荷参数不被增大。

        规则（遵循物理节能常识）：
        - 不允许增大：人员/照明/设备功率密度、渗透率、导热系数、SHGC、新风量参数
        - 若检测到增大，自动改为“小幅下降”而非直接丢弃，减少空计划风险
        """
        if not target_updates:
            return target_updates

        def _to_float(v):
            try:
                return float(v)
            except Exception:
                return None

        def _norm(s):
            return str(s or "").upper().replace(" ", "").replace("_", "")

        def _is_forbidden_increase(obj_type, field_name, obj_name=None):
            obj_u = str(obj_type or "").upper()
            fld_n = _norm(field_name)

            # 新风两参数：必须下降或保持，不允许上升
            if "OUTDOORAIR" in obj_u or "DESIGNSPECIFICATION:OUTDOORAIR" in obj_u:
                try:
                    sample_obj = None
                    if isinstance(obj_name, str) and obj_name:
                        sample_obj = base_obj_lookup.get((obj_u, str(obj_name).upper()))
                except Exception:
                    sample_obj = None

                # 若能找到实例并解析出 method 对应的生效字段，则仅当当前修改字段
                # 等于该生效字段时，才认定为“禁止增大”的关键字段；否则不视为该约束范围。
                if sample_obj is not None:
                    method_target = None
                    try:
                        method_target = self._get_method_target_field(obj_type, sample_obj)
                    except Exception:
                        method_target = None

                    if method_target:
                        # 比较规范化后字段名
                        norm_method_target = _norm(method_target)
                        if norm_method_target and norm_method_target == fld_n:
                            return True
                        return False

                # 无法基于实例判断时退回到宽松的字段名子串匹配，保证向后兼容
                if "PERPERSON" in fld_n or ("PERZONE" in fld_n and "AREA" in fld_n):
                    return True

            # 人员密度/照明/设备功率不应上升
            if "PEOPLE" in obj_u and "PEOPLE" in fld_n:
                return True
            if "LIGHTS" in obj_u and ("WATTS" in fld_n or "LIGHTINGLEVEL" in fld_n):
                return True
            if ("ELECTRICEQUIPMENT" in obj_u or "EQUIPMENT" in obj_u) and ("WATTS" in fld_n or "DESIGNLEVEL" in fld_n or "POWER" in fld_n):
                return True

            # 围护与渗透关键参数不应上升
            if "INFILTRATION" in obj_u and ("FLOW" in fld_n or "AIRCHANGES" in fld_n):
                return True
            if ("WINDOW" in obj_u or "GLAZING" in obj_u) and ("SHGC" in fld_n or "SOLARHEATGAIN" in fld_n):
                return True

            return False

        corrected = 0
        # 先构建对象实例查找表，按 (OBJTYPE, OBJNAME) -> instance
        base_obj_lookup = {}
        try:
            for ot, objs in self.base_idf.idfobjects.items():
                ot_u = str(ot).upper()
                for obj in objs:
                    try:
                        oname = self._get_object_identifier(obj).upper()
                    except Exception:
                        oname = ""
                    base_obj_lookup[(ot_u, oname)] = obj
        except Exception:
            base_obj_lookup = {}

        for upd in target_updates:
            coef = upd.get('coefficient')
            old_num = _to_float(upd.get('old_value'))
            new_num = _to_float(upd.get('value'))

            if coef is None or old_num is None or new_num is None:
                continue
            if coef <= 1.0:
                continue
            # 传入对象名以便按实例的 Method 做精确判断
            obj_name_for_check = str(upd.get('name', '')).upper()
            if not _is_forbidden_increase(upd.get('type', ''), upd.get('field', '' ), obj_name_for_check):
                continue

            # 动态回调：增幅越大，回调下降幅度越大（2%~15%）
            proposed_drop = min(0.15, max(0.02, (coef - 1.0) * 0.5))
            fixed_new = old_num * (1.0 - proposed_drop)
            upd['value'] = round(fixed_new, 6)
            upd['coefficient'] = (upd['value'] / old_num) if old_num != 0 else None
            upd['expression'] = f"{upd.get('expression', '')} | auto_non_reverse_fix".strip()
            corrected += 1

            self.logger.info(
                f"  [物理约束修正] {upd.get('type')} ({upd.get('name')}): {upd.get('field')} "
                f"检测到增大({coef:.1%})，已自动修正为下降({proposed_drop:.1%})"
            )

        if corrected > 0:
            self.logger.info(f"[物理约束修正汇总] 共修正 {corrected} 项潜在反优化增大修改")

        return target_updates

    def _enforce_physical_constraints(self, target_updates):
        """对计划修改进行物理约束修正，避免生成非法 IDF。"""
        if not target_updates:
            return target_updates

        def _to_float(v):
            try:
                return float(v)
            except Exception:
                return None

        def _clamp(v, lo, hi):
            return max(lo, min(hi, v))

        def _norm(s):
            return str(s).upper().replace(" ", "")

        def _find_field_name(obj, candidate):
            candidate_norm = _norm(candidate)
            for fn in getattr(obj, 'fieldnames', []):
                if _norm(fn) == candidate_norm:
                    return fn
            return candidate

        # 基础对象索引：用于读取未被修改字段的现值
        base_obj_lookup = {}
        for obj_type, objs in self.base_idf.idfobjects.items():
            obj_type_u = str(obj_type).upper()
            for obj in objs:
                obj_name_u = self._get_object_identifier(obj).upper()
                base_obj_lookup[(obj_type_u, obj_name_u)] = obj

        updates_by_key = {}
        for upd in target_updates:
            key = (str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper(), str(upd.get('field', '')).upper())
            updates_by_key[key] = upd

        # ========== 预扫描：过滤零功率 ElectricEquipment 的无效 fraction 字段（避免被纳入优化候选） ==========
        try:
            ee_zero_blacklist = set()
            for (obj_type_u, obj_name_u), base_obj in list(base_obj_lookup.items()):
                if obj_type_u != 'ELECTRICEQUIPMENT':
                    continue
                # 读取关键功率字段，优先使用基准对象值
                def _read_base_field(o, fld):
                    fn = _find_field_name(o, fld)
                    return getattr(o, fn, None)

                dl = _read_base_field(base_obj, 'Design_Level')
                warea = _read_base_field(base_obj, 'Watts_per_Floor_Area')
                wperson = _read_base_field(base_obj, 'Watts_per_Person')

                try:
                    dlv = _to_float(dl) if dl is not None else None
                    warea_v = _to_float(warea) if warea is not None else None
                    wperson_v = _to_float(wperson) if wperson is not None else None
                except Exception:
                    dlv = warea_v = wperson_v = None

                if (dlv == 0.0 or dlv is None) and (warea_v == 0.0 or warea_v is None) and (wperson_v == 0.0 or wperson_v is None):
                    # 将常见的非功率 Fraction 字段加入黑名单
                    for fld in ('Fraction_Radiant', 'Fraction_Latent', 'Fraction_Lost'):
                        ee_zero_blacklist.add((obj_type_u, obj_name_u, fld.upper()))

            if ee_zero_blacklist:
                new_target_updates = []
                for upd in target_updates:
                    keyt = (str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper(), str(upd.get('field', '')).upper())
                    if keyt in ee_zero_blacklist:
                        self.logger.info(f"  [过滤无效字段] {keyt[0]} ({keyt[1]}): {keyt[2]} - 设备为零功率，排除优化候选")
                        # 从 updates_by_key 中删除，以免后续约束误处理
                        if keyt in updates_by_key:
                            updates_by_key.pop(keyt, None)
                        continue
                    new_target_updates.append(upd)
                target_updates = new_target_updates
        except Exception:
            # 预扫描非关键，不阻塞主流程
            pass

        def _get_value(obj_type_u, obj_name_u, field_name):
            key = (obj_type_u, obj_name_u, field_name.upper())
            if key in updates_by_key:
                return updates_by_key[key].get('value'), True

            obj = base_obj_lookup.get((obj_type_u, obj_name_u))
            if obj is None:
                return None, False

            resolved = _find_field_name(obj, field_name)
            return getattr(obj, resolved, None), False

        def _set_value(obj_type_u, obj_name_u, field_name, new_value, reason):
            key = (obj_type_u, obj_name_u, field_name.upper())
            if key in updates_by_key:
                upd = updates_by_key[key]
                old_plan_val = upd.get('value')
                upd['value'] = new_value
                old_num = _to_float(upd.get('old_value'))
                new_num = _to_float(new_value)
                upd['coefficient'] = (new_num / old_num) if (old_num not in (None, 0.0) and new_num is not None) else None
                upd['expression'] = f"{upd.get('expression', '')} | auto_constraint: {reason}".strip()
                self.logger.debug(
                    f"  [约束修正] {obj_type_u} ({obj_name_u}) {field_name}: {old_plan_val} -> {new_value} ({reason})"
                )
                return

            # 未在计划中但需要补充修正，追加一条自动修正更新
            base_obj = base_obj_lookup.get((obj_type_u, obj_name_u))
            if base_obj is None:
                return
            resolved = _find_field_name(base_obj, field_name)
            old_value = getattr(base_obj, resolved, None)
            old_num = _to_float(old_value)
            new_num = _to_float(new_value)
            coefficient = (new_num / old_num) if (old_num not in (None, 0.0) and new_num is not None) else None
            upd = {
                'type': obj_type_u,
                'name': obj_name_u,
                'field': resolved,
                'old_value': old_value,
                'value': new_value,
                'coefficient': coefficient,
                'expression': f"auto_constraint: {reason}"
            }
            target_updates.append(upd)
            updates_by_key[(obj_type_u, obj_name_u, resolved.upper())] = upd
            self.logger.debug(
                f"  [约束补充] {obj_type_u} ({obj_name_u}) {resolved}: {old_value} -> {new_value} ({reason})"
            )

        # ========== 新增约束：区域豁免与渗透率/材料单轮与累计修改上限 ==========
        try:
            # 载入第0轮基准IDF以获取累计基准值（如果存在）
            baseline_obj_lookup = {}
            if getattr(self, 'iteration_history', None) and len(self.iteration_history) > 0:
                baseline_path = self.iteration_history[0].get('idf_path')
                if baseline_path and os.path.exists(baseline_path):
                    try:
                        IDF.setiddname(self.idd_path)
                        baseline_idf = IDF(baseline_path)
                        for ot, objs in baseline_idf.idfobjects.items():
                            ot_u = str(ot).upper()
                            for obj in objs:
                                try:
                                    oname = self._get_object_identifier(obj).upper()
                                except Exception:
                                    oname = ""
                                baseline_obj_lookup[(ot_u, oname)] = obj
                    except Exception:
                        baseline_obj_lookup = {}
        except Exception:
            baseline_obj_lookup = {}

        # 豁免关键词（匹配区域名称，命中则跳过渗透率修改）
        exempt_zone_keywords = [
            'ELEVATOR', 'ELECTRICAL', 'IT ROOM', 'IT HALL', 'IT', 'MRI', 'MECHANICAL', 'PUMP ROOM', 'PUMP'
        ]

        def _is_exempt_zone(zone_name_u: str) -> bool:
            if not zone_name_u:
                return False
            for kw in exempt_zone_keywords:
                # 宽松匹配：关键词出现在区域名中即视为命中
                if kw.replace(' ', '') in zone_name_u.replace(' ', ''):
                    return True
                if kw in zone_name_u:
                    return True
            return False

        # 对已经被锁定的字段，强制保持原值
        for upd in list(target_updates):
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            field_u = str(upd.get('field', '')).upper()
            lock_key = f"{obj_type_u}.{obj_name_u}.{field_u}"
            if lock_key in (getattr(self, 'field_locks', {}) or {}):
                # 恢复为旧值并标记原因
                _set_value(obj_type_u, obj_name_u, upd.get('field'), upd.get('old_value'), 'locked_field_no_further_changes')

        # Lights 与 ElectricEquipment 各种功率表示累计最多降低50%，以第0轮原始值为基准。
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            field_name = upd.get('field', '')
            if obj_type_u not in ('LIGHTS', 'ELECTRICEQUIPMENT') or str(field_name).upper() not in (
                'WATTS_PER_FLOOR_AREA', 'LIGHTING_LEVEL', 'DESIGN_LEVEL', 'WATTS_PER_PERSON'
            ):
                continue
            obj_name_u = str(upd.get('name', '')).upper()
            baseline_obj = baseline_obj_lookup.get((obj_type_u, obj_name_u))
            if baseline_obj is None:
                continue
            baseline_field = _find_field_name(baseline_obj, field_name)
            min_allowed = float(getattr(baseline_obj, baseline_field)) * 0.50
            if float(upd['value']) < min_allowed:
                _set_value(obj_type_u, obj_name_u, field_name, min_allowed,
                           f'{obj_type_u.lower()}_{str(field_name).lower()}_cumulative_min_50pct')

        # 处理 ZoneInfiltration 相关累计与豁免约束
        infiltration_fields = set([
            'FLOW_RATE_PER_EXTERIOR_SURFACE_AREA',
            'AIR_CHANGES_PER_HOUR',
            'FLOW_RATE_PER_FLOOR_AREA',
            'FLOW_RATE_PER_EXTERIOR_SURFACE_AREA'.replace('_', ''),
        ])

        for upd in list(target_updates):
            try:
                obj_type_u = str(upd.get('type', '')).upper()
                obj_name_u = str(upd.get('name', '')).upper()
                field_name = upd.get('field', '')
                field_u = str(field_name).upper()
                if obj_type_u == 'ZONEINFILTRATION:DESIGNFLOWRATE':
                    # 豁免区域检查：若命中关键词，则禁止修改渗透率相关字段
                    if _is_exempt_zone(obj_name_u):
                        _set_value(obj_type_u, obj_name_u, field_name, upd.get('old_value'), 'exempt_zone_skip_infiltration')
                        continue

                    # 对关键渗透率字段执行累计下限检查（相对第0轮基准值）
                    # 支持几种常见字段名形式
                    candidate_field_names = [
                        'Flow_Rate_per_Exterior_Surface_Area',
                        'Air_Changes_per_Hour',
                        'Flow_Rate_per_Floor_Area'
                    ]
                    if any(cf.upper() == field_u or cf.upper().replace('_','') == field_u.replace('_','') for cf in candidate_field_names):
                        # 获取基准值
                        base_val = None
                        try:
                            bobj = baseline_obj_lookup.get((obj_type_u, obj_name_u))
                            if bobj is not None:
                                # 尝试解析基准对象的字段名
                                for fn in getattr(bobj, 'fieldnames', []):
                                    if str(fn).upper().replace(' ', '').replace('_','') == field_u.replace(' ', '').replace('_',''):
                                        base_val = getattr(bobj, fn, None)
                                        break
                        except Exception:
                            base_val = None

                        try:
                            base_num = float(base_val) if base_val is not None else None
                        except Exception:
                            base_num = None

                        # 若能获取到基准值，则计算累计下限（>= 基准 * 0.40）
                        if base_num is not None:
                            min_allowed = base_num * 0.40
                            new_num = None
                            try:
                                new_num = float(upd.get('value'))
                            except Exception:
                                new_num = None

                            if new_num is not None and new_num < min_allowed:
                                # 设置为累计下限并锁定该字段以防后续轮次继续降低
                                _set_value(obj_type_u, obj_name_u, field_name, round(min_allowed, 8), 'infiltration_cumulative_min_40pct')
                                # 记录字段锁
                                if not hasattr(self, 'field_locks'):
                                    self.field_locks = {}
                                lock_key = f"{obj_type_u}.{obj_name_u}.{str(field_name).upper()}"
                                self.field_locks[lock_key] = 'cumulative_reduction_exceeded_60%_locked'
            except Exception:
                continue
        # ========== 结束新增约束 ==========

        # 自动修正：对所有包含 'FRACTION' 的字段进行强制 [0,1] 限制，防止 EnergyPlus 报错
        for upd in list(target_updates):
            try:
                fld_norm = _norm(upd.get('field', ''))
                if 'FRACTION' in fld_norm:
                    val = _to_float(upd.get('value'))
                    if val is None:
                        continue
                    clamped = _clamp(val, 0.0, 1.0)
                    if clamped != val:
                        # 使用约束设置函数统一记录修改来源
                        _set_value(str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper(), upd.get('field', ''), clamped, 'auto_clamp_fraction_[0,1]')
            except Exception:
                continue

        # 仅处理本次涉及的 WindowMaterial:Glazing 对象
        glazing_keys = set()
        for upd in target_updates:
            if str(upd.get('type', '')).upper() == 'WINDOWMATERIAL:GLAZING':
                glazing_keys.add((str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper()))

        for obj_type_u, obj_name_u in glazing_keys:
            # 针对玻璃材料执行完整物理约束，避免 GetMaterialData 报错导致模拟终止。
            field_defs = {
                'SOLAR_T': 'Solar_Transmittance_at_Normal_Incidence',
                'SOLAR_RF': 'Front_Side_Solar_Reflectance_at_Normal_Incidence',
                'SOLAR_RB': 'Back_Side_Solar_Reflectance_at_Normal_Incidence',
                'VIS_T': 'Visible_Transmittance_at_Normal_Incidence',
                'VIS_RF': 'Front_Side_Visible_Reflectance_at_Normal_Incidence',
                'VIS_RB': 'Back_Side_Visible_Reflectance_at_Normal_Incidence',
                'IR_T': 'Infrared_Transmittance_at_Normal_Incidence',
                'IR_EF': 'Front_Side_Infrared_Hemispherical_Emissivity',
                'IR_EB': 'Back_Side_Infrared_Hemispherical_Emissivity',
                'DIRT': 'Dirt_Correction_Factor_for_Solar_and_Visible_Transmittance',
                'THICKNESS': 'Thickness',
                'COND': 'Conductivity',
            }

            values = {}
            modified = {}
            for key, f_name in field_defs.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, f_name)
                values[key] = _to_float(val)
                modified[key] = was_modified

            # 如果关键光学字段读取失败，则跳过该对象修正，避免误改。
            if values['SOLAR_T'] is None or values['SOLAR_RF'] is None or values['SOLAR_RB'] is None:
                continue

            # 单字段取值约束
            for key in ['SOLAR_T', 'SOLAR_RF', 'SOLAR_RB', 'VIS_T', 'VIS_RF', 'VIS_RB', 'IR_T', 'IR_EF', 'IR_EB', 'DIRT']:
                if values[key] is None:
                    continue
                clamped = _clamp(values[key], 0.0, 1.0)
                if clamped != values[key]:
                    _set_value(obj_type_u, obj_name_u, field_defs[key], clamped, f'{field_defs[key]}_clamp_[0,1]')
                    values[key] = clamped

            # 厚度和导热系数必须为正值
            if values['THICKNESS'] is not None and values['THICKNESS'] <= 0:
                new_thickness = 0.001
                _set_value(obj_type_u, obj_name_u, field_defs['THICKNESS'], new_thickness, 'Thickness_must_be_positive')
                values['THICKNESS'] = new_thickness

            if values['COND'] is not None and values['COND'] <= 0:
                new_cond = 0.01
                _set_value(obj_type_u, obj_name_u, field_defs['COND'], new_cond, 'Conductivity_must_be_positive')
                values['COND'] = new_cond

            max_sum = 0.999

            def _enforce_pair_sum(lhs_key, rhs_key, reason):
                lhs = values.get(lhs_key)
                rhs = values.get(rhs_key)
                if lhs is None or rhs is None:
                    return
                if (lhs + rhs) <= max_sum:
                    return

                # 若 lhs 是本次主动改动而 rhs 不是，则优先调 lhs；否则调 rhs。
                if modified.get(lhs_key, False) and (not modified.get(rhs_key, False)):
                    new_lhs = _clamp(max_sum - rhs, 0.0, 1.0)
                    _set_value(obj_type_u, obj_name_u, field_defs[lhs_key], new_lhs, reason)
                    values[lhs_key] = new_lhs
                else:
                    new_rhs = _clamp(max_sum - lhs, 0.0, 1.0)
                    _set_value(obj_type_u, obj_name_u, field_defs[rhs_key], new_rhs, reason)
                    values[rhs_key] = new_rhs

            # Solar 组合约束
            _enforce_pair_sum('SOLAR_T', 'SOLAR_RF', 'enforce Solar_T+Front_Solar_R<=1')
            _enforce_pair_sum('SOLAR_T', 'SOLAR_RB', 'enforce Solar_T+Back_Solar_R<=1')
            # Visible 组合约束（本次故障根因）
            _enforce_pair_sum('VIS_T', 'VIS_RF', 'enforce Visible_T+Front_Visible_R<=1')
            _enforce_pair_sum('VIS_T', 'VIS_RB', 'enforce Visible_T+Back_Visible_R<=1')
            # Infrared 组合约束
            _enforce_pair_sum('IR_T', 'IR_EF', 'enforce IR_T+Front_IR_Emissivity<=1')
            _enforce_pair_sum('IR_T', 'IR_EB', 'enforce IR_T+Back_IR_Emissivity<=1')

        # ========== 针对 ElectricEquipment 的 Fraction 字段总和约束（防止 Sum of Fractions > 1） ==========
        # ElectricEquipment 中常见的 fraction 字段：Fraction_Radiant, Fraction_Latent, Fraction_Lost
        # 这里必须在分支外先初始化，后面的通用 Fraction 约束也会复用它。
        max_sum = 1.0
        building_mode = str(getattr(self, 'current_building_mode', '冷热均衡') or '冷热均衡')
        # 按实际区域关联识别无HVAC设备，不依赖房间或设备名称关键词。
        conditioned_zones = {
            str(obj.Zone_Name).upper()
            for obj in self.base_idf.idfobjects.get('ZONEHVAC:EQUIPMENTCONNECTIONS', [])
        }
        zone_memberships = {
            str(obj.Name).upper(): {str(obj.Name).upper()}
            for obj in self.base_idf.idfobjects.get('ZONE', [])
        }
        for obj in self.base_idf.idfobjects.get('ZONELIST', []):
            zone_memberships[str(obj.Name).upper()] = {
                str(name).upper() for name in obj.fieldvalues[2:] if name
            }
        for obj in self.base_idf.idfobjects.get('SPACE', []):
            zone_memberships[str(obj.Name).upper()] = {str(obj.Zone_Name).upper()}
        for obj in self.base_idf.idfobjects.get('SPACELIST', []):
            zone_memberships[str(obj.Name).upper()] = set().union(*(
                zone_memberships[str(name).upper()] for name in obj.fieldvalues[2:] if name
            ))
        ee_keys = set()
        for upd in target_updates:
            if str(upd.get('type', '')).upper() == 'ELECTRICEQUIPMENT':
                ee_keys.add((str(upd.get('type', '')).upper(), str(upd.get('name', '')).upper()))

        for obj_type_u, obj_name_u in ee_keys:
            equipment_obj = base_obj_lookup[(obj_type_u, obj_name_u)]
            region_name = str(equipment_obj.Zone_or_ZoneList_or_Space_or_SpaceList_Name).upper()
            preserve_lost = bool(zone_memberships[region_name] - conditioned_zones)
            for upd in list(target_updates):
                if str(upd.get('type', '')).upper() != obj_type_u or str(upd.get('name', '')).upper() != obj_name_u:
                    continue
                if self._normalize_field_label(upd.get('field', '')) != 'FRACTIONLOST':
                    continue
                proposed = _to_float(upd.get('value'))
                previous = _to_float(upd.get('old_value'))
                if proposed is None or previous is None:
                    continue
                if preserve_lost:
                    if proposed != previous:
                        _set_value(obj_type_u, obj_name_u, 'Fraction_Lost', previous,
                                   'unconditioned_zone_preserve_fraction_lost')
                    continue
                if building_mode == '供暖主导' and proposed > previous:
                    _set_value(obj_type_u, obj_name_u, 'Fraction_Lost', previous, 'heating_dominant_fraction_lost_only_decrease')
                elif building_mode == '制冷主导' and proposed < previous:
                    _set_value(obj_type_u, obj_name_u, 'Fraction_Lost', previous, 'cooling_dominant_fraction_lost_only_increase')

            # 读取当前值（优先读取计划中的修改值）
            fr_val, fr_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Radiant')
            fl_val, fl_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Latent')
            fo_val, fo_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Lost')

            try:
                fr = _to_float(fr_val) if fr_val is not None else None
                fl = _to_float(fl_val) if fl_val is not None else None
                fo = _to_float(fo_val) if fo_val is not None else None
            except Exception:
                fr = fl = fo = None

            # 若任一字段缺失，则跳过（不可盲目补全）
            if fr is None and fl is None and fo is None:
                continue

            # 缺省为空的字段视为 0
            fr = 0.0 if fr is None else fr
            fl = 0.0 if fl is None else fl
            fo = 0.0 if fo is None else fo

            total = fr + fl + fo
            if total <= max_sum:
                continue

            # 计算未修改与已修改部分
            modified_flags = {
                'Fraction_Radiant': bool(fr_mod),
                'Fraction_Latent': bool(fl_mod),
                'Fraction_Lost': bool(fo_mod) and not preserve_lost,
            }

            values = {
                'Fraction_Radiant': fr,
                'Fraction_Latent': fl,
                'Fraction_Lost': fo,
            }

            unmod_sum = sum(v for k, v in values.items() if not modified_flags.get(k, False))
            mod_keys = [k for k in values.keys() if modified_flags.get(k, False)]

            # 若存在被修改的字段，则优先调节被修改字段；否则对三者按比例缩放
            if mod_keys:
                allowed_for_mod = max(0.0, max_sum - unmod_sum)
                mod_sum = sum(values[k] for k in mod_keys)
                if mod_sum <= 0:
                    # 无法按比例调整时，将第一个被修改字段设置为 allowed_for_mod
                    k0 = mod_keys[0]
                    _set_value(obj_type_u, obj_name_u, k0, allowed_for_mod, 'enforce ElectricEquipment fractions sum<=1')
                else:
                    scale = allowed_for_mod / mod_sum if mod_sum > 0 else 0.0
                    for k in mod_keys:
                        newv = max(0.0, min(1.0, values[k] * scale))
                        _set_value(obj_type_u, obj_name_u, k, newv, 'enforce ElectricEquipment fractions sum<=1')
            else:
                # 全部未被修改：按比例缩放使总和不超过 max_sum
                scale = max_sum / total if total > 0 else 0.0
                for k, v in values.items():
                    newv = max(0.0, min(1.0, v * scale))
                    _set_value(obj_type_u, obj_name_u, k, newv, 'enforce ElectricEquipment fractions sum<=1')

        # ========== 通用 Fraction 总和约束：适用于 GasEquipment、OtherEquipment 等含 Fraction 字段的对象 ==========
        inspected_keys = set()
        # 遍历 base 对象，查找包含 Fraction 字段的实例并校验总和
        for (obj_type_u, obj_name_u), base_obj in base_obj_lookup.items():
            # 跳过已在 ElectricEquipment 中处理的对象
            if (obj_type_u, obj_name_u) in ee_keys:
                continue

            fr_val, fr_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Radiant')
            fl_val, fl_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Latent')
            fo_val, fo_mod = _get_value(obj_type_u, obj_name_u, 'Fraction_Lost')

            try:
                fr = _to_float(fr_val) if fr_val is not None else None
                fl = _to_float(fl_val) if fl_val is not None else None
                fo = _to_float(fo_val) if fo_val is not None else None
            except Exception:
                fr = fl = fo = None

            if fr is None and fl is None and fo is None:
                continue

            fr = 0.0 if fr is None else fr
            fl = 0.0 if fl is None else fl
            fo = 0.0 if fo is None else fo

            total = fr + fl + fo
            if total <= max_sum:
                continue

            if (obj_type_u, obj_name_u) in inspected_keys:
                continue
            inspected_keys.add((obj_type_u, obj_name_u))

            modified_flags = {
                'Fraction_Radiant': bool(fr_mod),
                'Fraction_Latent': bool(fl_mod),
                'Fraction_Lost': bool(fo_mod),
            }

            values = {
                'Fraction_Radiant': fr,
                'Fraction_Latent': fl,
                'Fraction_Lost': fo,
            }

            mod_keys = [k for k in values.keys() if modified_flags.get(k, False)]
            unmod_sum = sum(v for k, v in values.items() if not modified_flags.get(k, False))

            if mod_keys:
                allowed_for_mod = max(0.0, max_sum - unmod_sum)
                mod_sum = sum(values[k] for k in mod_keys)
                if mod_sum <= 0:
                    k0 = mod_keys[0]
                    _set_value(obj_type_u, obj_name_u, k0, allowed_for_mod, 'enforce fractions sum<=1 generic')
                else:
                    scale = allowed_for_mod / mod_sum if mod_sum > 0 else 0.0
                    for k in mod_keys:
                        newv = max(0.0, min(1.0, values[k] * scale))
                        _set_value(obj_type_u, obj_name_u, k, newv, 'enforce fractions sum<=1 generic')
            else:
                scale = max_sum / total if total > 0 else 0.0
                for k, v in values.items():
                    newv = max(0.0, min(1.0, v * scale))
                    _set_value(obj_type_u, obj_name_u, k, newv, 'enforce fractions sum<=1 generic')

        # ========== 恢复Material约束：防止CTF收敛失败 ==========
        # 问题：材料的热导系数等参数被过度修改导致CTF不收敛
        # 解决：恢复范围钳制和热扩散率稳定约束，以及基于物理属性的导热系数下限
        
        material_keys = set()
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'MATERIAL':
                material_keys.add((obj_type_u, obj_name_u))

        for obj_type_u, obj_name_u in material_keys:
            # ========== 新增：Material 单轮/累计约束（导热系数 & Material:NoMass 热阻） ==========
            try:
                # 基准（第0轮）与当前基准对象（当前IDF）查找
                baseline_mat_val = None
                baseline_obj = baseline_obj_lookup.get((obj_type_u, obj_name_u)) if 'baseline_obj_lookup' in locals() else None
                if baseline_obj is not None:
                    for fn in getattr(baseline_obj, 'fieldnames', []):
                        if str(fn).upper().replace(' ', '') == 'CONDUCTIVITY':
                            try:
                                baseline_mat_val = float(getattr(baseline_obj, fn, None))
                            except Exception:
                                baseline_mat_val = None
                            break

                # 当前 IDF 的当前值（未被本轮计划修改前）
                current_mat_val = None
                base_obj = base_obj_lookup.get((obj_type_u, obj_name_u))
                if base_obj is not None:
                    for fn in getattr(base_obj, 'fieldnames', []):
                        if str(fn).upper().replace(' ', '') == 'CONDUCTIVITY':
                            try:
                                current_mat_val = float(getattr(base_obj, fn, None))
                            except Exception:
                                current_mat_val = None
                            break

                # 若计划中包含对 Conductivity 的修改，则施加单轮最大降幅 <=20% 以及累计降幅 <=40%
                key_cond = (obj_type_u, obj_name_u, 'CONDUCTIVITY')
                if key_cond in updates_by_key:
                    upd = updates_by_key[key_cond]
                    try:
                        new_num = float(upd.get('value'))
                    except Exception:
                        new_num = None

                    if current_mat_val is not None and new_num is not None:
                        # 为避免浮点精度导致的误报，增加相对容差（epsilon）用于比较
                        EPS = 1e-9
                        # 单轮降幅限制：新值 >= 当前值 * 0.8（带容差）
                        min_single = current_mat_val * 0.80
                        if new_num < min_single * (1 - EPS):
                            _set_value(obj_type_u, obj_name_u, upd.get('field'), round(min_single, 8), 'material_cond_single_step_max_20pct')
                            new_num = min_single

                        # 累计降幅限制：相对于第0轮基准不得低于基准 * 0.60（带相同容差）
                        if baseline_mat_val is not None:
                            min_cumulative = baseline_mat_val * 0.60
                            if new_num < min_cumulative * (1 - EPS):
                                _set_value(obj_type_u, obj_name_u, upd.get('field'), round(min_cumulative, 8), 'material_cond_cumulative_min_60pct')
                                # 锁定字段，防止后续轮次继续降低
                                if not hasattr(self, 'field_locks'):
                                    self.field_locks = {}
                                lock_key = f"{obj_type_u}.{obj_name_u}.CONDUCTIVITY"
                                self.field_locks[lock_key] = 'conductivity_cumulative_reduction_exceeded_40%_locked'

                # Material:NoMass 的 Thermal_Resistance 单轮与累计约束（只允许增幅受限）
                if obj_type_u == 'MATERIAL:NOMASS':
                    key_r = (obj_type_u, obj_name_u, 'THERMAL_RESISTANCE')
                    # 获取基准与当前值
                    baseline_r = None
                    current_r = None
                    if baseline_obj is not None:
                        for fn in getattr(baseline_obj, 'fieldnames', []):
                            if str(fn).upper().replace(' ', '') == 'THERMAL_RESISTANCE':
                                try:
                                    baseline_r = float(getattr(baseline_obj, fn, None))
                                except Exception:
                                    baseline_r = None
                                break
                    if base_obj is not None:
                        for fn in getattr(base_obj, 'fieldnames', []):
                            if str(fn).upper().replace(' ', '') == 'THERMAL_RESISTANCE':
                                try:
                                    current_r = float(getattr(base_obj, fn, None))
                                except Exception:
                                    current_r = None
                                break

                    if key_r in updates_by_key:
                        upd_r = updates_by_key[key_r]
                        try:
                            new_r = float(upd_r.get('value'))
                        except Exception:
                            new_r = None

                        if current_r is not None and new_r is not None:
                            # 单轮增幅 ≤20%：新值 <= 当前 * 1.20
                            max_single = current_r * 1.20
                            if new_r > max_single:
                                _set_value(obj_type_u, obj_name_u, upd_r.get('field'), round(max_single, 8), 'nomass_r_single_step_max_20pct')
                                new_r = max_single

                            # 累计增幅 ≤50%：相对于第0轮基准不得超过基准 * 1.50
                            if baseline_r is not None:
                                max_cumulative = baseline_r * 1.50
                                if new_r > max_cumulative:
                                    _set_value(obj_type_u, obj_name_u, upd_r.get('field'), round(max_cumulative, 8), 'nomass_r_cumulative_max_50pct')
                                    # 锁定字段，防止后续轮次继续增大
                                    if not hasattr(self, 'field_locks'):
                                        self.field_locks = {}
                                    lock_key = f"{obj_type_u}.{obj_name_u}.THERMAL_RESISTANCE"
                                    self.field_locks[lock_key] = 'nomass_r_cumulative_increase_exceeded_50%_locked'
            except Exception:
                pass
            # Material参数约束：基于EnergyPlus实际应用范围（非过度限制）
            # 基于全量Case IDF文件的实际参数范围统计
            # 约束范围已验证：Thickness[0.0001,0.2368], Conductivity[0.04,45.28], 
            #                 Density[265,7824], Specific_Heat[410,1460]
            field_ranges = {
                'Thickness': (0.00005, 0.5),        # 实际[0.0001, 0.2368]，预留2倍空间
                'Conductivity': (0.01, 100.0),      # 实际[0.04, 45.28]，预留充足空间
                'Density': (80.0, 10000.0),        # 实际[91, 7824]，完全覆盖
                'Specific_Heat': (200.0, 3000.0),   # 实际[410, 1460]，预留空间
            }

            for field_name, (lo, hi) in field_ranges.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, field_name)
                if val is None:
                    continue
                
                num_val = _to_float(val)
                if num_val is None:
                    continue
                
                # 仅在明显超出物理范围时才钳制（超过硬上限或为负数）
                if num_val < lo:
                    clamped = lo
                elif num_val > hi:
                    # 仅对非常极端的值进行钳制
                    clamped = hi
                else:
                    clamped = num_val
                
                if abs(clamped - num_val) > 1e-9:
                    _set_value(obj_type_u, obj_name_u, field_name, clamped, 
                              f'{field_name}_out_of_bounds_fix_[{lo},{hi}]')

            # 基于材料物理属性的导热系数下限约束
            # 仅防止过低导致CTF失败，不做过度限制
            k_val, k_mod = _get_value(obj_type_u, obj_name_u, 'Conductivity')
            k_num = _to_float(k_val)
            
            if k_num is not None and k_num > 0:
                # 根据材料名称判断物理属性，设置导热系数最低下限（仅防止CTF失败）
                mat_name_lower = obj_name_u.lower()
                k_min = 0.01  # 全局最低下限：防止导热系数过低到不物理
                
                # 仅针对特定材料设置更高的下限，以防止CTF收敛问题
                if 'gypsum' in mat_name_lower or 'drywall' in mat_name_lower:
                    k_min = 0.06  # 石膏：防止过低导致CTF失败
                elif 'concrete' in mat_name_lower or 'cement' in mat_name_lower:
                    k_min = 0.5   # 混凝土：防止过低导致CTF失败
                elif 'brick' in mat_name_lower or 'masonry' in mat_name_lower:
                    k_min = 0.3   # 砖：防止过低导致CTF失败
                # 仅在确为金属材料时设置极高下限；避免把包含 'steel' 但实际是保温或复合材料误判
                elif (('steel' in mat_name_lower or 'metal' in mat_name_lower)
                      and not any(x in mat_name_lower for x in ['insul', 'insulation', 'foam', 'fiber', 'wool', 'batts', 'glass'])):
                    k_min = 20.0  # 金属：防止过低导致CTF失败
                elif 'wood' in mat_name_lower or 'timber' in mat_name_lower:
                    k_min = 0.06  # 木材：防止过低导致CTF失败
                elif 'fiber' in mat_name_lower or 'wool' in mat_name_lower or 'insul' in mat_name_lower:
                    k_min = 0.02  # 保温：允许更低的导热系数（这是保温材料的特性）
                elif 'foam' in mat_name_lower or 'polystyrene' in mat_name_lower or 'polyurethane' in mat_name_lower:
                    k_min = 0.015 # 泡沫：允许更低的导热系数
                
                # 获取基准（原始）IDF中的导热系数，以便约束只对被LLM过度降低的情况生效
                base_obj = base_obj_lookup.get((obj_type_u, obj_name_u))
                orig_k_val = None
                if base_obj is not None:
                    resolved_name = _find_field_name(base_obj, 'Conductivity')
                    orig_k_val = getattr(base_obj, resolved_name, None)
                orig_k_num = _to_float(orig_k_val)

                # 保护策略：约束用于防止优化过程中把导热系数降得过低，而不是把原本就低的材料强制拉高。
                # - 当原始值 >= k_min：保持原有行为，若当前值低于 k_min 则提升到 k_min。
                # - 当原始值 < k_min：跳过将其拉高到绝对阈值；改为设置相对下限（例如不低于原始值的 50%），以防单轮或累计降幅过大。
                relative_floor = 0.5
                if orig_k_num is not None and orig_k_num < k_min:
                    # 原始值本来就低于阈值：不强制提升到 k_min
                    # 但若优化将其降得过低（低于 orig * relative_floor），则提升到相对下限
                    rel_min = max(orig_k_num * relative_floor, 0.0)
                    if k_num < rel_min:
                        _set_value(obj_type_u, obj_name_u, 'Conductivity', rel_min,
                                  f'conductivity_ctf_convergence_protection_relative_min_{relative_floor}')
                else:
                    # 原始值不存在或原始值 >= k_min：按绝对阈值保护（旧行为）
                    if k_num < k_min:
                        _set_value(obj_type_u, obj_name_u, 'Conductivity', k_min,
                                  f'conductivity_ctf_convergence_protection_k_min_{k_min}')

            # 热扩散率约束（仅防止明显错误，不做过度干预）
            # alpha = k / (rho * cp) 应在合理范围内
            # 仅在非常离谱的值才调整（超过范围2个数量级以上时）
            k_val, k_mod = _get_value(obj_type_u, obj_name_u, 'Conductivity')
            rho_val, _ = _get_value(obj_type_u, obj_name_u, 'Density')
            cp_val, _ = _get_value(obj_type_u, obj_name_u, 'Specific_Heat')

            k_num = _to_float(k_val)
            rho_num = _to_float(rho_val)
            cp_num = _to_float(cp_val)

            if k_num is not None and rho_num is not None and cp_num is not None:
                alpha = k_num / (rho_num * cp_num)
                # 宽松的热扩散率范围：[1e-7, 1e-3]
                # 只在明显错误时（超过范围太多）才调整
                if alpha < 1e-7 or alpha > 1e-3:
                    self.logger.debug(
                        f"    [注意] Material {obj_name_u} 热扩散率 α={alpha:.2e} 超出建议范围 [1e-7, 1e-3]")
                    # 仅当非常离谱时才修正（超过范围3个数量级）
                    if alpha < 1e-9 or alpha > 1e-1:
                        target_alpha = 1e-4  # 使用范围的合理中点
                        target_k = target_alpha * rho_num * cp_num
                        # 钳制到导热系数的允许范围内
                        target_k = _clamp(target_k, 0.01, 100.0)
                        if abs(target_k - k_num) > 1e-6:
                            _set_value(obj_type_u, obj_name_u, 'Conductivity', target_k,
                                      f'thermal_diffusivity_extreme_value_fix_alpha_{alpha:.2e}')

        # ========== 处理 Material:NoMass 约束（防止热阻过度修改） ==========
        # 基于全量Case IDF统计：Thermal_Resistance 实际范围 [0.001, 5.31] m²·K/W
        nomass_keys = set()
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'MATERIAL:NOMASS':
                nomass_keys.add((obj_type_u, obj_name_u))

        for obj_type_u, obj_name_u in nomass_keys:
            # Thermal_Resistance 范围约束
            r_val, r_mod = _get_value(obj_type_u, obj_name_u, 'Thermal_Resistance')
            if r_val is not None:
                r_num = _to_float(r_val)
                if r_num is not None:
                    # 防止热阻过低（需要足够的隔热性）或过高（不物理）
                    # 实际范围 [0.001, 5.31]，设置约束范围 [0.0001, 20]
                    r_min, r_max = 0.0001, 20.0
                    baseline_material = baseline_obj_lookup.get((obj_type_u, obj_name_u))
                    if r_mod and baseline_material is not None:
                        baseline_field = _find_field_name(baseline_material, 'Thermal_Resistance')
                        baseline_r = float(getattr(baseline_material, baseline_field))
                        r_min = max(r_min, baseline_r * 0.50)
                        r_max = min(r_max, baseline_r * 1.50)
                    if r_num < r_min:
                        _set_value(obj_type_u, obj_name_u, 'Thermal_Resistance', r_min,
                                  'thermal_resistance_out_of_bounds_minimum')
                    elif r_num > r_max:
                        _set_value(obj_type_u, obj_name_u, 'Thermal_Resistance', r_max,
                                  'thermal_resistance_out_of_bounds_maximum')

        # ========== 处理 Coil:Heating:Water 与 Coil:Cooling:Water 参数约束 ==========
        coil_heating_water_keys = set()
        coil_cooling_water_keys = set()
        
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            
            if self._is_hvac_object_type(obj_type_u) and obj_type_u == 'COIL:HEATING:WATER':
                coil_heating_water_keys.add((obj_type_u, obj_name_u))
            elif obj_type_u == 'COIL:COOLING:WATER':
                coil_cooling_water_keys.add((obj_type_u, obj_name_u))

        # 对所有涉及修改的 Coil:Heating:Water 对象进行约束检查
        for obj_type_u, obj_name_u in coil_heating_water_keys:
            coil_constraints = {
                'Maximum_Water_Flow_Rate': (0.00001, 100.0, '水流量必须在 [0.00001, 100] m³/s'),
                'Rated_Capacity': (0.1, 10000000.0, '额定容量必须在 [0.1, 10M] W'),
                'UFactor_Times_Area_Value': (0.01, 100000.0, 'UA值必须在 [0.01, 100k] W/K'),
                'Design_Water_Temperature_Difference': (0.1, 50.0, '设计水温差必须在 [0.1, 50] °C'),
            }

            for field_name, (lo, hi, reason) in coil_constraints.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, field_name)
                if val is None:
                    continue
                
                num_val = _to_float(val)
                if num_val is None:
                    continue
                
                clamped = _clamp(num_val, lo, hi)
                if abs(clamped - num_val) > 1e-9:
                    _set_value(obj_type_u, obj_name_u, field_name, clamped, reason)

            # 温度相关性约束：供暖时入口水温应 > 出口水温（热水冷却过程）
            inlet_t, inlet_modified = _get_value(obj_type_u, obj_name_u, 'Rated_Inlet_Water_Temperature')
            outlet_t, outlet_modified = _get_value(obj_type_u, obj_name_u, 'Rated_Outlet_Water_Temperature')
            
            inlet_num = _to_float(inlet_t)
            outlet_num = _to_float(outlet_t)
            
            if inlet_num is not None and outlet_num is not None:
                if inlet_num <= outlet_num:
                    # 供暖工况中入口应高于出口（热水进入盘管后被冷却）
                    # 若违反此关系，说明LLM可能搞错了方向，优先调低出口温度
                    if outlet_modified:
                        new_outlet = max(0.0, inlet_num - 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Rated_Outlet_Water_Temperature',
                                  new_outlet, 'heating_coil_inlet_outlet_temp_fix')
                    else:
                        new_inlet = min(100.0, outlet_num + 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Rated_Inlet_Water_Temperature',
                                  new_inlet, 'heating_coil_inlet_outlet_temp_fix')

        # 对所有涉及修改的 Coil:Cooling:Water 对象进行约束检查
        for obj_type_u, obj_name_u in coil_cooling_water_keys:
            coil_constraints = {
                'Design_Water_Flow_Rate': (0.00001, 100.0, '设计水流量必须在 [0.00001, 100] m³/s'),
                'Design_Air_Flow_Rate': (0.00001, 500.0, '设计风量必须在 [0.00001, 500] m³/s'),
                'Design_Water_Temperature_Difference': (0.1, 50.0, '设计水温差必须在 [0.1, 50] °C'),
            }

            for field_name, (lo, hi, reason) in coil_constraints.items():
                val, was_modified = _get_value(obj_type_u, obj_name_u, field_name)
                if val is None:
                    continue
                
                num_val = _to_float(val)
                if num_val is None:
                    continue
                
                clamped = _clamp(num_val, lo, hi)
                if abs(clamped - num_val) > 1e-9:
                    _set_value(obj_type_u, obj_name_u, field_name, clamped, reason)

            # 温度相关性约束：制冷时出口水温应 < 入口水温（冷冻水升温过程）
            inlet_t, inlet_modified = _get_value(obj_type_u, obj_name_u, 'Design_Inlet_Water_Temperature')
            outlet_t, outlet_modified = _get_value(obj_type_u, obj_name_u, 'Design_Outlet_Water_Temperature')
            
            inlet_num = _to_float(inlet_t)
            outlet_num = _to_float(outlet_t)
            
            if inlet_num is not None and outlet_num is not None:
                if outlet_num >= inlet_num:
                    # 制冷工况中出口应低于入口（冷冻水吸收热量后升温但仍低于入口）
                    if inlet_modified:
                        new_inlet = max(0.0, outlet_num + 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Design_Inlet_Water_Temperature',
                                  new_inlet, 'cooling_coil_inlet_outlet_temp_fix')
                    else:
                        new_outlet = min(100.0, inlet_num - 0.5)
                        _set_value(obj_type_u, obj_name_u, 'Design_Outlet_Water_Temperature',
                                  new_outlet, 'cooling_coil_inlet_outlet_temp_fix')

        # ========== VAV末端装置参数约束（升级版）==========
        # 新规则要点：
        # - Constant_Minimum_Air_Flow_Fraction 绝对下限：>= 0.30（脆弱区域 >= 0.50）
        # - Rated_Outlet_Air_Temperature 绝对下限：>= 室内设计温度 + 8°C（下限至少 30°C）
        # - 供热能力指数（Supply_capacity_index）联动保护：
        #     Supply_capacity_index = min_flow_frac * (outlet_temp - T_room_design)
        #   若 Supply_capacity_index < 0.30 * baseline_supply_capacity_index 则回滚并锁定本轮修改
        
        vav_reheat_keys = set()
        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'AIRTERMINAL:SINGLEDUCT:VAV:REHEAT':
                vav_reheat_keys.add((obj_type_u, obj_name_u))

        vav_param_locks = {}

        for obj_type_u, obj_name_u in vav_reheat_keys:
            try:
                # 读取基准（第0轮）最小风量分数与出风温度，用于计算 baseline supply index
                baseline_const_min_flow_frac = None
                baseline_outlet_temp = None
                if (obj_type_u, obj_name_u) in baseline_obj_lookup:
                    baseline_obj = baseline_obj_lookup[(obj_type_u, obj_name_u)]
                    for fn in getattr(baseline_obj, 'fieldnames', []):
                        if str(fn).upper().replace(' ', '') == 'CONSTANTMINIMUMAIRFLOWFRACTION':
                            try:
                                baseline_const_min_flow_frac = float(getattr(baseline_obj, fn, None))
                            except Exception:
                                baseline_const_min_flow_frac = None
                        if str(fn).upper().replace(' ', '') == 'RATEDOUTLETAIRTEMPERATURE':
                            try:
                                baseline_outlet_temp = float(getattr(baseline_obj, fn, None))
                            except Exception:
                                baseline_outlet_temp = None

                # 判定所属 Zone（尝试基于 Reheat_Coil_Name 与 Sizing:Zone 名称关联）
                zone_candidate_name = None
                try:
                    reheat_coil_name, _ = _get_value(obj_type_u, obj_name_u, 'Reheat_Coil_Name')
                    if reheat_coil_name:
                        reheat_coil_str = str(reheat_coil_name).upper()
                        for (otype, oname), base_obj in base_obj_lookup.items():
                            if str(otype).upper() in ('SIZING:ZONE', 'ZONE'):
                                sizing_zone_name = str(oname).upper()
                                if any(part in reheat_coil_str for part in sizing_zone_name.split('_')):
                                    zone_candidate_name = sizing_zone_name
                                    break
                except Exception:
                    zone_candidate_name = None

                # 读取脆弱区域指标（优先使用基准对象）
                is_vulnerable = False
                try:
                    if zone_candidate_name:
                        # 尝试在 baseline_obj_lookup 中找到对应 Zone 对象
                        zobj = None
                        for (otype, oname), base_obj in base_obj_lookup.items():
                            if str(oname).upper() == zone_candidate_name and str(otype).upper() in ('ZONE', 'SIZING:ZONE'):
                                zobj = base_obj
                                break
                        if zobj is not None:
                            # 使用已有辅助函数读取 Watts_per_Floor_Area
                            def _read_base_field(o, fld):
                                fn = _find_field_name(o, fld)
                                return getattr(o, fn, None)

                            warea = _read_base_field(zobj, 'Watts_per_Floor_Area')
                            try:
                                warea_v = _to_float(warea) if warea is not None else None
                            except Exception:
                                warea_v = None

                            # 计算本 Zone 的 PEOPLE 对象数量（基准对象中查找）
                            people_count = 0
                            for (otype2, oname2), base_obj2 in baseline_obj_lookup.items():
                                if str(otype2).upper().startswith('PEOPLE'):
                                    # 读取24.2版人员所属区域字段并匹配。
                                    pzone_fn = _find_field_name(base_obj2, 'Zone_or_ZoneList_or_Space_or_SpaceList_Name')
                                    try:
                                        pzone = getattr(base_obj2, pzone_fn, '')
                                    except Exception:
                                        pzone = ''
                                    if pzone and str(zone_candidate_name) in str(pzone).upper():
                                        people_count += 1

                            if (warea_v is not None and warea_v < 5.0) or (people_count == 0):
                                is_vulnerable = True
                except Exception:
                    is_vulnerable = False

                # ===== 检查/强制 Constant_Minimum_Air_Flow_Fraction 绝对下限 =====
                const_min_flow_frac_val, const_min_flow_frac_modified = _get_value(
                    obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction'
                )
                const_min_flow_frac_num = _to_float(const_min_flow_frac_val)

                absolute_min_flow_frac = 0.5 if is_vulnerable else 0.3
                if const_min_flow_frac_num is not None and const_min_flow_frac_num < absolute_min_flow_frac:
                    _set_value(obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction',
                              round(absolute_min_flow_frac, 6), 'vav_const_min_flow_frac_absolute_min')
                    self.logger.warning(
                        f"  ⚠️ VAV {obj_name_u}: Constant_Minimum_Air_Flow_Fraction 被强制为绝对下限 {absolute_min_flow_frac:.2f}"
                    )

                # ===== 检查/强制 Rated_Outlet_Air_Temperature 绝对下限 =====
                outlet_air_temp_val, outlet_air_temp_modified = _get_value(
                    obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature'
                )
                outlet_air_temp_num = _to_float(outlet_air_temp_val)

                # 尝试获取室内设计温度（退化到 22°C）
                try:
                    room_temp = 22.0
                    # 若能从 Sizing:Zone 找到更接近的室内设计温度，可在此处扩展
                except Exception:
                    room_temp = 22.0

                absolute_min_temp = max(30.0, room_temp + 8.0)
                if outlet_air_temp_num is not None and outlet_air_temp_num < absolute_min_temp:
                    _set_value(obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature',
                              absolute_min_temp, 'vav_outlet_temp_absolute_min')
                    self.logger.warning(
                        f"  ⚠️ VAV {obj_name_u}: Rated_Outlet_Air_Temperature 被强制为绝对下限 {absolute_min_temp:.1f}°C"
                    )

                # ===== 供热能力指数联动保护（Supply_capacity_index） =====
                # 计算 baseline_supply_index 和 current_supply_index，并进行 30% 下限保护
                try:
                    baseline_supply_index = None
                    if baseline_const_min_flow_frac is not None and baseline_outlet_temp is not None:
                        baseline_supply_index = baseline_const_min_flow_frac * (baseline_outlet_temp - room_temp)

                    # 读取当前值
                    cur_const_min_flow_frac, _ = _get_value(obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction')
                    cur_outlet_temp, _ = _get_value(obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature')
                    cur_const_min_flow_frac_n = _to_float(cur_const_min_flow_frac)
                    cur_outlet_temp_n = _to_float(cur_outlet_temp)

                    if baseline_supply_index is not None and cur_const_min_flow_frac_n is not None and cur_outlet_temp_n is not None:
                        cur_supply_index = cur_const_min_flow_frac_n * (cur_outlet_temp_n - room_temp)
                        # 若 baseline_supply_index 接近零则跳过此保护
                        if baseline_supply_index > 1e-6:
                            if cur_supply_index < 0.30 * baseline_supply_index:
                                # 触发联动保护：回滚本轮修改并锁定这两个参数
                                self.logger.warning(
                                    f"  ⚠️ VAV {obj_name_u}: 供热能力指数过低 ({cur_supply_index:.4f} < 0.30×基准 {baseline_supply_index:.4f})，本轮回滚并锁定参数。"
                                )
                                # 回滚到基准值
                                if baseline_const_min_flow_frac is not None:
                                    _set_value(obj_type_u, obj_name_u, 'Constant_Minimum_Air_Flow_Fraction',
                                              baseline_const_min_flow_frac, 'vav_supply_index_rollback')
                                if baseline_outlet_temp is not None:
                                    _set_value(obj_type_u, obj_name_u, 'Rated_Outlet_Air_Temperature',
                                              baseline_outlet_temp, 'vav_supply_index_rollback')

                                # 在 field_locks 中记录，防止本轮中其他逻辑再次修改
                                if not hasattr(self, 'field_locks'):
                                    self.field_locks = {}
                                self.field_locks[f"{obj_type_u}.{obj_name_u}.CONSTANTMINIMUMAIRFLOWFRACTION"] = \
                                    'vav_supply_index_locked'
                                self.field_locks[f"{obj_type_u}.{obj_name_u}.RATEDOUTLETAIRTEMPERATURE"] = \
                                    'vav_supply_index_locked'
                                # 记录在本次循环的锁定表中
                                vav_param_locks[(obj_type_u, obj_name_u)] = {'supply_index_locked': True}
                except Exception:
                    # 若计算失败，不阻塞主流程
                    pass

            except Exception as ex:
                self.logger.debug(f"  [VAV约束处理异常] {obj_type_u} {obj_name_u}: {ex}")
                continue

        # ========== 处理 Sizing:System 与 Sizing:Zone 供风温度硬边界（防止反优化） ==========
        sizing_system_keys = set()
        sizing_zone_keys = set()

        for upd in target_updates:
            obj_type_u = str(upd.get('type', '')).upper()
            obj_name_u = str(upd.get('name', '')).upper()
            if obj_type_u == 'SIZING:SYSTEM':
                sizing_system_keys.add((obj_type_u, obj_name_u))
            elif obj_type_u == 'SIZING:ZONE':
                sizing_zone_keys.add((obj_type_u, obj_name_u))

        for obj_type_u, obj_name_u in sizing_system_keys:
            c_field = 'Central_Cooling_Design_Supply_Air_Temperature'
            h_field = 'Central_Heating_Design_Supply_Air_Temperature'

            # 记录修改前的值（用于回滚）
            c_val, c_modified = _get_value(obj_type_u, obj_name_u, c_field)
            h_val, h_modified = _get_value(obj_type_u, obj_name_u, h_field)
            c_num = _to_float(c_val)
            h_num = _to_float(h_val)

            if c_num is None or h_num is None:
                continue

            # 绝对边界：Central Cooling <= 14, Central Heating >= 14
            prev_c_val = c_val
            prev_h_val = h_val
            prev_c_num = c_num
            prev_h_num = h_num

            c_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, c_field)
            h_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, h_field)

            c_limit = 14.0
            if c_initial is not None:
                c_limit = min(c_limit, c_initial + 2.0)
            h_limit = 14.0
            if h_initial is not None:
                h_limit = max(h_limit, h_initial - 2.0)

            c_target = min(c_num, c_limit)
            h_target = max(h_num, h_limit)

            # 联动边界：Heating >= Cooling + 2；Cooling <= Heating - 2
            if h_target < c_target + 2.0:
                # 优先调整主动修改的一侧，避免不必要改动未修改字段
                if bool(h_modified) and (not bool(c_modified)):
                    h_target = c_target + 2.0
                else:
                    c_target = min(c_target, h_target - 2.0)

            # 如果检测到数据中心场景（含 ITE 设备），禁止升高冷却供风温度（只能降低或等于上一轮值）
            try:
                ite_present_local = any(ot.startswith('ELECTRICEQUIPMENT:ITE') for (ot, _) in base_obj_lookup.keys())
            except Exception:
                ite_present_local = False

            if ite_present_local:
                # 对 Central Cooling 只允许降低
                if c_target is not None and prev_c_num is not None and _to_float(c_target) is not None:
                    if _to_float(c_target) > prev_c_num:
                        c_target = prev_c_num
                        self.logger.info(f"  [数据中心约束] {obj_type_u} ({obj_name_u}) {c_field} 禁止升高，恢复至上一轮值 {prev_c_num}")

            if abs(c_target - c_num) > 1e-9:
                _set_value(
                    obj_type_u,
                    obj_name_u,
                    c_field,
                    c_target,
                    'sizing_system_cooling_hard_bound: cooling<=14 and cooling<=heating-2'
                )
            if abs(h_target - h_num) > 1e-9:
                _set_value(
                    obj_type_u,
                    obj_name_u,
                    h_field,
                    h_target,
                    'sizing_system_heating_hard_bound: heating>=14 and heating>=cooling+2'
                )

            # 应用后检查 CENTRAL_HEATING > CENTRAL_COOLING 且差值 ≥2°C
            c_after_val, _ = _get_value(obj_type_u, obj_name_u, c_field)
            h_after_val, _ = _get_value(obj_type_u, obj_name_u, h_field)
            c_after = _to_float(c_after_val)
            h_after = _to_float(h_after_val)

            if c_after is None or h_after is None:
                continue

            if (h_after <= c_after) or ((h_after - c_after) < 2.0):
                # 回滚到上一轮值并锁定这两个字段，阻止后续修改
                self.logger.warning(f"⚠️ Sizing:System {obj_name_u}: Central heating/cooling 越界或差值不足2°C，回滚至上一轮并锁定字段。")
                if prev_c_val is not None:
                    _set_value(obj_type_u, obj_name_u, c_field, prev_c_val, 'rollback_sizing_system_cooling_on_violation')
                if prev_h_val is not None:
                    _set_value(obj_type_u, obj_name_u, h_field, prev_h_val, 'rollback_sizing_system_heating_on_violation')
                # 锁定字段，避免被后续轮次修改
                try:
                    if not hasattr(self, 'field_locks') or self.field_locks is None:
                        self.field_locks = {}
                    lock_c = f"{obj_type_u}.{obj_name_u}.{c_field.upper()}"
                    lock_h = f"{obj_type_u}.{obj_name_u}.{h_field.upper()}"
                    self.field_locks[lock_c] = 'sizing_h_c_violation_locked'
                    self.field_locks[lock_h] = 'sizing_h_c_violation_locked'
                except Exception:
                    pass

        for obj_type_u, obj_name_u in sizing_zone_keys:
            zc_field = 'Zone_Cooling_Design_Supply_Air_Temperature'
            zh_field = 'Zone_Heating_Design_Supply_Air_Temperature'

            # 记录修改前值以便回滚
            zc_val, _ = _get_value(obj_type_u, obj_name_u, zc_field)
            zh_val, _ = _get_value(obj_type_u, obj_name_u, zh_field)
            zc_num = _to_float(zc_val)
            zh_num = _to_float(zh_val)

            zc_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, zc_field)
            zh_initial = self._get_initial_sizing_temperature_baseline(obj_type_u, obj_name_u, zh_field)

            # ZONE 级硬边界：Cooling <= 18（室内设计温度-4），Heating >= 30（室内设计温度+8）
            if zc_num is not None:
                prev_zc_num = zc_num
                zc_limit = 18.0
                if zc_initial is not None:
                    zc_limit = min(zc_limit, zc_initial + 2.0)
                zc_target = min(zc_num, zc_limit)
                # 若数据中心场景，禁止升高 Zone Cooling（只允许降低/保持）
                try:
                    ite_present_local = any(ot.startswith('ELECTRICEQUIPMENT:ITE') for (ot, _) in base_obj_lookup.keys())
                except Exception:
                    ite_present_local = False
                if ite_present_local and zc_target is not None and prev_zc_num is not None:
                    if _to_float(zc_target) > prev_zc_num:
                        zc_target = prev_zc_num
                        # 同步锁定，避免被进一步修改
                        try:
                            if not hasattr(self, 'field_locks') or self.field_locks is None:
                                self.field_locks = {}
                            lock_zc = f"{obj_type_u}.{obj_name_u}.{zc_field.upper()}"
                            self.field_locks[lock_zc] = 'data_center_cooling_no_increase_locked'
                        except Exception:
                            pass

                if abs(zc_target - zc_num) > 1e-9:
                    _set_value(
                        obj_type_u,
                        obj_name_u,
                        zc_field,
                        zc_target,
                        'sizing_zone_cooling_hard_bound: cooling<=18'
                    )

            if zh_num is not None:
                zh_limit = 30.0
                if zh_initial is not None:
                    zh_limit = max(zh_limit, zh_initial - 2.0)
                zh_target = max(zh_num, zh_limit)
                if abs(zh_target - zh_num) > 1e-9:
                    _set_value(
                        obj_type_u,
                        obj_name_u,
                        zh_field,
                        zh_target,
                        'sizing_zone_heating_hard_bound: heating>=30'
                    )

        # ========== 处理效率参数约束（防止效率超过 100%）==========
        # 所有包含 "Efficiency" 的字段必须在 [0, 1] 范围内
        for upd in list(target_updates):
            fld_norm = _norm(upd.get('field', ''))
            if 'EFFICIENCY' in fld_norm:
                val = _to_float(upd.get('value'))
                if val is None:
                    continue
                clamped = _clamp(val, 0.0, 1.0)
                if abs(clamped - val) > 1e-6:  # 只在实际修正时记录
                    upd['value'] = clamped
                    old_val = _to_float(upd.get('old_value'))
                    new_num = clamped
                    upd['coefficient'] = (new_num / old_val) if (old_val not in (None, 0.0) and new_num is not None) else None
                    upd['expression'] = f"{upd.get('expression', '')} | auto_constraint: efficiency_clamp_[0,1]".strip()
                    self.logger.info(
                        f"  [约束修正] {str(upd.get('type', '')).upper()} ({upd.get('name', '')}) {upd.get('field', '')}: {val} -> {clamped} (效率参数必须≤1.0)"
                    )

        return target_updates
