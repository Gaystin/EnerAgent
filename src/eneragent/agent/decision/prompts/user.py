from typing import Callable, Dict

from .system import _normalize_mode

def build_user_prompt(
    user_request: str,
    kb_context: Dict,
    field_usage_summary: str,
    min_categories: int,
    min_modifications: int,
    max_modifications: int,
    enable_novelty_constraints: bool,
    base_novelty_directive: str,
    optimization_mode: str,
    is_numeric_value: Callable[[object], bool],
    is_special_value: Callable[[object], bool],
) -> str:
    """构建LLM用户提示词。"""
    user_prompt = f"""
用户需求: "{user_request}"

【知识库分析结果】
用户可能的目标: {kb_context['user_intent']['likely_goals']}
可能的修改方向: {kb_context['user_intent']['possible_actions']}

【候选对象和字段的物理含义】
"""

    for candidate in kb_context['candidates']:
        user_prompt += f"\n▶ {candidate['object_type']} (共 {candidate['object_count']} 个实例)\n"
        user_prompt += f"  说明: {candidate['description']}\n"
        user_prompt += "  该对象的字段及其物理含义:\n"

        for field in candidate['field_semantics']:
            field_name = field['field_name']
            current_value = candidate.get('current_sample_values', {}).get(field_name, "未设置")
            modifiable = is_numeric_value(current_value) and (not is_special_value(current_value))
            user_prompt += f"\n    • {field['field_name']}\n"
            user_prompt += f"      物理含义: {field['description']}\n"
            user_prompt += f"      当前值: {current_value}\n"
            user_prompt += f"      可修改: {'是' if modifiable else '否'}\n"
            if field['unit']:
                user_prompt += f"      单位: {field['unit']}\n"
            if field['range']:
                user_prompt += f"      范围: {field['range'][0]} - {field['range'][1]}\n"
            user_prompt += f"      物理解释: {field['semantic']}\n"
            if field['related_concepts']:
                user_prompt += f"      用户可能称呼: {', '.join(field['related_concepts'])}\n"

    user_prompt += f"\n\n{field_usage_summary}\n"

    user_prompt += f"""

【强制多对象修改要求】
**本轮优化必须涉及至少{min_categories}个不同类别的对象修改。**可覆盖以下类别（仅示例，不是固定优先顺序）：
- 照明  - 照明功率密度
- 设备 - 设备功率密度  
- 围护结构 - 导热系数
- 窗户 - 太阳热得系数
- 渗透 - 渗透率
- HVAC - 供风温度、热回收效率
- 人员 - 人员密度
- 新风 - 新风量

modifications数组应包含至少{min_modifications}-{max_modifications}条修改记录，并覆盖至少{min_categories}个对象类别。
请优先保证方案可执行、物理合理，并保持对象与字段覆盖度。

在"current_sample_values"中显示的是该字段的当前值。需要你检查这些值：
- 如果当前值是数字（如5.5、100、0.8），则该字段可以被修改
- 如果当前值包含特殊关键字（autosize、AutoCalculate、LimitFlowRateAndCapacity等），绝对不能修改！
- 如果当前值是"未设置"，说明该字段为空，不应该修改

【新对象族的理解方式】
当候选对象里出现下面这些族时，不要只把它们当作“名字相近”的对象，要直接按物理机制展开思考。
- Fan:* 和 AirTerminal:*：重点看风量、压力、效率、最小风量、再热限制，不要只改最大流量。
- Coil:* 和 HeatExchanger:*：重点看水流、风流、温差、换热效率、UA 值，不要只只盯着容量。
- Boiler:*、Chiller:*、CoolingTower:*、Pump:*：重点看效率、容量、设计流量、扬程、风机功率，不要忽略系统级性能参数。
- DesignSpecification:OutdoorAir、Controller:OutdoorAir、ZoneVentilation:*：重点看人均新风、面积新风、最小/最大新风、经济器限值、换气次数。
- Sizing:System、Sizing:Zone、SetpointManager:*：重点看设计供风温度、风量、温差、湿度比、重设边界、设点温度。
- Lights、ElectricEquipment、People、Material、Material:NoMass、WindowMaterial:*、ZoneInfiltration:*：重点看功率密度、人员密度、导热系数、热阻、SHGC、U 值、渗透与换气。
- WaterHeater:*、WaterUse:*、Refrigeration:*、ElectricEquipment:ITE:AirCooled：重点看热效率、加热容量、用水流量、制冷负荷、IT 负荷、风量。

【字段识别提醒】
- 如果某个对象的描述很短，也不要因此忽略它；只要 current_sample_values 是数字且不是特殊关键字，就应视为候选。
- 如果同一对象有多个可改字段，优先比较组合，而不是只挑一个最常见字段。
- 如果你无法从名称直接判断字段用途，就结合字段名、当前值和对象族物理作用一起推断。

【推理步骤】
1. **首先分析用户目标的物理过程和优化方向**
  - 在这些优化方向中，哪些与用户需求最相关？

2. **主动识别所有可能的优化方向（不要遗漏）**
  - 如果知识库返回Lights → 考虑"照明功率密度优化"，重点看 W/m²、W/person 和照明水平。
  - 如果知识库返回ElectricEquipment → 考虑"设备功率密度优化"，重点看 Design_Level、W/m²、W/person 和分数类字段。
  - 如果知识库返回People → 考虑"人员密度优化"，重点看人数、密度和面积换算字段。
  - 如果知识库返回Material / Material:NoMass → 考虑"围护保温性能改善"，重点看导热系数、厚度、热阻、比热。
  - 如果知识库返回WindowMaterial:SimpleGlazingSystem / WindowMaterial:Glazing → 考虑"窗户隔热与遮阳优化"，重点看 U 值、SHGC、可见光透射率、反射率、脏污修正。
  - 如果知识库返回ZoneInfiltration:DesignFlowRate → 考虑"减少空气渗透"，重点看 Design_Flow_Rate、Air_Changes_per_Hour、Flow_Rate_per_*。
  - 如果知识库返回DesignSpecification:OutdoorAir / Controller:OutdoorAir / ZoneVentilation:* → 考虑"新风与通风边界优化"，重点看人均新风、面积新风、最小/最大新风、经济器限值与换气次数。
  - 如果知识库返回Sizing:Zone / Sizing:System / SetpointManager:* → 考虑"系统设计温度、风量、湿度边界与设点优化"，重点看供风温度、温差、风量、湿度比、重设边界。
  - 如果知识库返回ZoneHVAC:IdealLoadsAirSystem → 考虑"热回收效率、供风阈值、湿度阈值等运行参数优化"。
  - 如果知识库返回Fan:* / AirTerminal:* / ZoneHVAC:FourPipeFanCoil → 考虑"风机、末端风量、再热与效率优化"。
  - 如果知识库返回Coil:* / HeatExchanger:* → 考虑"盘管工况、换热效率、流量与温差优化"。
  - 如果候选中存在 Coil:Heating:Fuel，必须评估 Burner_Efficiency 提升；存在 Coil:Cooling:DX:TwoSpeed，必须同时评估 High_Speed_Gross_Rated_Cooling_COP 和 Low_Speed_Gross_Rated_Cooling_COP。
  - 如果候选中存在 WaterHeater:Mixed，必须评估 Heater_Thermal_Efficiency、Off_Cycle_Parasitic_Fuel_Consumption_Rate、Off_Cycle_Loss_Coefficient_to_Ambient_Temperature 和 On_Cycle_Loss_Coefficient_to_Ambient_Temperature。
  - 如果候选中存在 Refrigeration:CompressorRack，必须评估 Design_Compressor_Rack_COP 和 Design_Condenser_Fan_Power；存在 Refrigeration:Case，评估风机、照明和除霜耗能，保持冷藏温度和冷藏需求。
  - 如果候选中存在 WindowMaterial:SimpleGlazingSystem，必须评估 UFactor 降低，不能只考虑太阳得热系数。
  - 如果候选中存在 Boiler:HotWater，必须评估 Nominal_Thermal_Efficiency 提升；存在 Chiller:Electric，必须评估 Nominal_COP 提升，在保持供热和供冷需求的条件下减少设备能耗。
  - 如果候选中存在 Fan:SystemModel，必须评估 Fan_Total_Efficiency 和 Motor_Efficiency，结合设计电功率是否自动计算及其计算方法判断生效字段；Design_Pressure_Rise 仅在可减少风道阻力且保持送风需求时评估，不能与 Fan:ConstantVolume 的 Pressure_Rise 混用。
  - 设备效率和COP的提升建议使用基于 existing_value 的表达式，按每个实例的当前值计算；效率表达式限制在1以内。不要批量设置同一绝对效率值而降低原本效率更高的实例。
  - 对上述实际存在且数值可修改的字段逐项评估收益，在有合理节能潜力时提出具体修改方案并说明原因；无收益或不适用时说明依据。不得因未使用而跳过评估，也不得仅为覆盖数量削减供暖、热水或冷藏服务需求。
  - 如果知识库返回Boiler:* / Chiller:* / CoolingTower:* / Pump:* → 考虑"冷热源效率、容量、流量、扬程与风机功率优化"。
  - 优化方向可以扩展思考，但最终对象与字段必须落在上方候选列表内。
  - **优化方向可以扩展思考，但最终对象与字段必须落在上方候选列表内**

3. **从至少{min_categories}个不同类别中选择优化方向（强制要求）**
   - 不允许只优化一个类别（如只改Sizing:Zone）
   - 必须涉及多个维度（HVAC + 围护 + 内热源等）
  - 温度相关场景可考虑“设计供风温度”（Sizing:Zone），并与同对象的其他可修改字段一起比较；同一对象内应优先从多个可修改字段里挑选，而不是只选两个温度字段
    - 只有当文本出现“阈值/上下限/限制/最大/最小”等语义时，才启用运行阈值字段（IdealLoads）

4. **优先覆盖新增候选对象并确定具体修改字段**
  - 在满足可执行性的前提下，优先考虑本轮候选中“过去较少使用”的对象/字段组合
  - 避免只围绕少数老对象反复微调，鼓励从候选列表中扩展覆盖面
  - 如果某个对象族有多个候选字段，就优先选“高收益+可执行”的字段组合，而不是只改最常见字段。

5. **为每个优化方向确定具体修改字段**
   - 参考"建议→字段修改的明确映射"部分
   - 确保建议与modifications中的字段修改相对应

6. **验证modifications数组的完整性**
    - 至少{min_modifications}-{max_modifications}条修改记录
    - 至少{min_categories}个不同的对象类别
   - 包含reasoning中提到的所有优化方向

然后生成修改方案。如果至少有一个"可修改=是"的字段，必须输出可执行修改，不要设置clarification_needed=true。
若上一轮总能耗变差，优先给出"反向或减小步长"的方案。
"""

    if _normalize_mode(optimization_mode) == "convergence":
        user_prompt += (
            "\n【模式说明】当前为收敛早停模式：不以固定50%目标为硬约束，"
            "请优先保证总能耗稳定下降与收敛效率。"
        )

    return user_prompt


class DecisionPromptBuilder:
    def _build_optimization_request(self, metrics, iteration):
        """构造用于知识库检索与LLM推理的需求描述

        关键改进：基于历史修改频率，动态生成优化方向关键词，
        确保知识库能匹配到多样化的对象（人员、遮阳、新风等）
        """
        if iteration == 0:
            status_note = "初始基准模拟"
        else:
            status_note = f"第{iteration}轮迭代优化"
        iteration_history = list(getattr(self, 'iteration_history', []) or [])

        # 构建优化请求，描述当前状态和目标
        request = (
            f"{status_note}。当前能耗指标：\n"
            f"- 总建筑能耗 {metrics['total_site_energy_kwh']} kWh\n"
            f"- 单位面积总建筑能耗 {metrics['eui_kwh_per_m2']} kWh/m²\n"
            f"- 冷却能耗 {metrics['total_cooling_kwh_per_m2']} kWh/m²\n"
            f"- 供暖能耗 {metrics['total_heating_kwh_per_m2']} kWh/m²\n"
            f"\n【核心优化目标】必须同时降低总能耗、供暖能耗、制冷能耗三者，不允许其中任何一项上升。"
            f"\n【迭代效率要求】每轮优先选择预期节能贡献更高的对象/字段组合，减少低收益尝试。"
            f"\n【收敛行为要求】避免在目标阈值附近来回震荡；若上一轮出现反优化，本轮必须明确纠偏并提升总节能率。"
        )

        mode = str(getattr(self, 'current_building_mode', '冷热均衡') or '冷热均衡')
        ratio = getattr(self, 'current_heating_to_cooling_ratio', None)
        ratio_text = "无法计算" if ratio is None else f"{ratio:.3f}"
        request += (
            f"\n【建筑模式判定】当前建筑为{mode}，供暖/制冷能耗比={ratio_text}。"
            f"Fraction_Lost、Fraction_Radiant 等内部热分配参数必须遵守该模式约束，避免在不同轮次之间反复震荡。"
            f"无HVAC区域的 ElectricEquipment.Fraction_Lost 必须保持原值。降低此值会增加区域得热，不能作为这些区域的供暖节能措施。"
        )

        if bool(getattr(self, 'early_stop_target_enabled', True)):
            target_pct = float(getattr(self, 'early_stop_target_total_saving_pct', 50.0))
            request += (
                f"\n【本阶段达标目标】在修改幅度保持工程合理的前提下，优先用尽量少的迭代轮次，"
                f"尽快达到总能耗节能率≥{target_pct:.1f}%。"
            )
        else:
            request += "\n【本阶段优化目标】取消固定节能率硬目标，优先稳定降低总能耗并尽快收敛。"

        # 反馈上一轮效果，避免重复沿错误方向调整
        if len(iteration_history) >= 2:
            prev_metrics = iteration_history[-2]['metrics']
            delta_total = metrics['total_site_energy_kwh'] - prev_metrics['total_site_energy_kwh']
            delta_cooling = metrics['total_cooling_kwh_per_m2'] - prev_metrics['total_cooling_kwh_per_m2']
            delta_heating = metrics['total_heating_kwh_per_m2'] - prev_metrics['total_heating_kwh_per_m2']

            request += (
                f"\n【上一轮效果反馈】\n"
                f"  总能耗变化: {delta_total:+.2f} kWh\n"
                f"  制冷能耗变化: {delta_cooling:+.2f} kWh/m²\n"
                f"  供暖能耗变化: {delta_heating:+.2f} kWh/m²"
            )

            # 详细分析每一项的变化
            problems = []
            if delta_total > 0:
                problems.append("总能耗上升")
            if delta_cooling > 0:
                problems.append("制冷能耗上升")
            if delta_heating > 0:
                problems.append("供暖能耗上升")

            if problems:
                request += (
                    f"\n⚠️ 上一轮存在问题：{', '.join(problems)}。\n"
                    f"本轮必须针对性修正：\n"
                )
                if delta_total > 0:
                    request += (
                        "  - 上一轮总能耗上升，说明策略失效；本轮请优先替换为历史验证更有效的对象/字段组合，"
                        "避免重复低收益尝试。\n"
                    )

                # ========== 关键改进：供暖和制冷的平衡优化 ==========
                # 检查是否制冷和供暖都在上升（最棘手的情况）
                if delta_cooling > 0 and delta_heating > 0:
                    request += f"  ⚠️ 制冷（↑{delta_cooling:.2f} kWh/m²）和供暖（↑{delta_heating:.2f} kWh/m²）都上升，说明改键修改效果不理想。\n"
                    request += "  本轮应采用['同时降低制冷和供暖'的综合策略，优先选择对两者都有利的措施：\n"
                    request += "    • 增加围护结构保温性能（降低导热系数）- 减少冬季热损失 & 减少夏季散热失\n"
                    request += "    • 减少空气渗透（降低渗透率）- 减少冬季冷空气进入 & 减少夏季热空气进入\n"
                    request += "    • 提高热回收效率 - 冬季回收室外新风热量 & 夏季回收排风冷量\n"
                    request += "    • 降低内部热源（照明、设备、人员）- 直接减少制冷需求 & 增加供暖需求（但总能耗下降）\n"
                    request += "  ⚠️ 避免：修改遮阳系数（对制冷有利但对供暖有害）、修改供暖供风温度（影响设计）等相冲突的措施。\n"
                elif delta_cooling > 0:
                    request += f"  - 制冷能耗上升了{delta_cooling:.2f} kWh/m²，需要调整制冷相关参数（如提高制冷供风温度、增加窗户反射率、降低内部热源等）\n"
                    request += "  - 同时注意不要增加供暖负荷，避免修改会增加冬季需热的参数。\n"
                if delta_heating > 0:
                    request += f"  - 供暖能耗上升了{delta_heating:.2f} kWh/m²，需要调整供暖相关参数（如降低供暖供风温度、增加围护结构保温、减少渗透等）\n"
                    request += "  - 同时注意不要增加制冷负荷，避免修改会增加夏季散热困难的参数。\n"
                request += "  - 避免重复上一轮的修改方向，应反向调整或采用更小步长。"
            else:
                request += "\n✓ 上一轮三项指标均下降，本轮继续沿此方向优化，但注意保持平衡。"

        # ========== 关键改进：动态添加优化方向关键词 ==========
        # 这确保知识库能匹配到多样化的对象类型
        # 传递供暖和制冷的变化信息，让优化方向对目标更有针对性
        if len(iteration_history) >= 2:
            prev_metrics = iteration_history[-2]['metrics']
            delta_cooling_for_directions = metrics['total_cooling_kwh_per_m2'] - prev_metrics['total_cooling_kwh_per_m2']
            delta_heating_for_directions = metrics['total_heating_kwh_per_m2'] - prev_metrics['total_heating_kwh_per_m2']
            optimization_directions = self._get_dynamic_optimization_directions(
                iteration,
                delta_cooling=delta_cooling_for_directions,
                delta_heating=delta_heating_for_directions
            )
        else:
            optimization_directions = self._get_dynamic_optimization_directions(iteration)

        request += f"\n{optimization_directions}"

        # 达标冲刺意识：仅达标模式启用
        try:
            if bool(getattr(self, 'early_stop_target_enabled', True)) and iteration_history:
                baseline_metrics = iteration_history[0].get('metrics', {})
                baseline_total = float(baseline_metrics.get('total_site_energy_kwh', 0.0) or 0.0)
                current_total = float(metrics.get('total_site_energy_kwh', 0.0) or 0.0)
                if baseline_total > 0:
                    current_saving_pct = (baseline_total - current_total) / baseline_total * 100.0
                    target_pct = float(getattr(self, 'early_stop_target_total_saving_pct', 50.0))
                    remaining_pct = max(0.0, target_pct - current_saving_pct)
                    if 0.0 < remaining_pct <= 5.0:
                        request += (
                            f"\n【达标冲刺模式】当前距离{target_pct:.1f}%目标仅剩{remaining_pct:.2f}个百分点。"
                            f"在保持工程约束和三项指标同步优化前提下，请优先沿已验证有效方向微调，"
                            f"减少低收益探索，尽快跨越目标阈值。"
                        )
        except Exception:
            pass

        # 气候适应智能体：提供城市气候分区/条件线索，供LLM自主判断，不做字段硬编码
        try:
            climate_agent = getattr(self, 'climate_adaptation_agent', None)
            if climate_agent is not None:
                climate_directive = climate_agent.build_directive(
                    epw_path=self.epw_path,
                    city_name=self.city_name,
                )
                if climate_directive:
                    request += f"\n\n{climate_directive}"
        except Exception as e:
            logger = getattr(self, 'logger', None)
            if logger is not None:
                logger.debug(f"生成气候适应上下文失败，跳过该增强: {e}")

        # 迭代效率智能体：把历史表现转成下一轮策略提示，辅助LLM以更少轮次达标
        iteration_efficiency_agent = getattr(self, 'iteration_efficiency_agent', None)
        if iteration_efficiency_agent is not None and bool(getattr(self, 'early_stop_target_enabled', True)):
            try:
                field_effectiveness = {}
                with self.workflows_lock:
                    current_wf = self.workflows.get(getattr(self, 'current_workflow_id', None), {})
                    if isinstance(current_wf, dict):
                        field_effectiveness = dict(current_wf.get('field_effectiveness', {}) or {})

                efficiency_directive = iteration_efficiency_agent.build_directive(
                    iteration_history=list(iteration_history or []),
                    field_modification_history=dict(getattr(self, 'field_modification_history', {}) or {}),
                    field_effectiveness=field_effectiveness,
                )
                if efficiency_directive:
                    request += f"\n\n{efficiency_directive}"
            except Exception as e:
                logger = getattr(self, 'logger', None)
                if logger is not None:
                    logger.debug(f"生成迭代效率提示失败，跳过该增强: {e}")

        request += "\n请根据物理原理，推荐可执行的IDF参数修改方案（允许某些字段增大、另一些字段减小）。"

        return request

    def _get_dynamic_optimization_directions(self, iteration, delta_cooling=None, delta_heating=None):
        """动态生成优化方向提示（去除固定对象-字段绑定，鼓励LLM自由组合）。"""
        has_heating_cooling_conflict = (
            delta_cooling is not None and delta_heating is not None and delta_cooling > 0 and delta_heating > 0
        )

        direction_atoms = [
            {
                "name": "内热源控制",
                "keywords": ["PEOPLE", "LIGHTS", "ELECTRICEQUIPMENT", "WATTS", "DENSITY"],
                "description": "可在人员、照明、设备等内部热源字段中灵活选取，组合降低冷负荷并兼顾全年能耗",
                "tags": ["balanced"]
            },
            {
                "name": "围护保温",
                "keywords": ["MATERIAL", "CONDUCTIVITY", "RESISTANCE", "UFACTOR"],
                "description": "可从墙体/屋面/窗体相关热工字段中自由组合，提升保温隔热性能",
                "tags": ["balanced"]
            },
            {
                "name": "渗透与通风",
                "keywords": ["INFILTRATION", "OUTDOORAIR", "VENTILATION", "FLOW"],
                "description": "可在渗透和新风相关字段中灵活选取，并根据目标负荷动态调节",
                "tags": ["balanced"]
            },
            {
                "name": "HVAC运行效率",
                "keywords": ["HEATRECOVERY", "EFFECTIVENESS", "COP", "EER", "TEMPERATURE", "HVAC"],
                "description": "可组合供风温度、热回收、效率参数等字段，避免仅依赖单一温度字段",
                "tags": ["balanced"]
            },
            {
                "name": "窗体光学参数",
                "keywords": ["WINDOW", "GLAZING", "SHGC", "SOLAR", "VISIBLE", "EMISSIVITY"],
                "description": "可在太阳透射、反射、可见光及辐射参数间灵活配对，兼顾夏冬季负荷",
                "tags": ["seasonal"]
            },
            {
                "name": "运行设定与调度",
                "keywords": ["SCHEDULE", "SETPOINT", "CONTROL", "AVAILABILITY"],
                "description": "可结合设定点与时段调度字段组合优化，不局限固定对象",
                "tags": ["balanced"]
            },
        ]

        # 统计方向使用频率，仅做信息展示，不作为限制条件。
        usage_scores = {atom["name"]: 0 for atom in direction_atoms}
        for field_key, count in (getattr(self, 'field_modification_history', {}) or {}).items():
            key_upper = str(field_key).upper()
            for atom in direction_atoms:
                if any(token in key_upper for token in atom["keywords"]):
                    usage_scores[atom["name"]] += int(count)

        # 冲突场景下仅“弱偏好”balanced方向，不做硬禁止，保持灵活组合。
        def _rank(atom):
            balanced_penalty = 0 if (not has_heating_cooling_conflict or "balanced" in atom.get("tags", [])) else 1
            return (balanced_penalty, atom["name"])

        sorted_atoms = sorted(direction_atoms, key=_rank)
        focus_count = min(4, len(sorted_atoms))
        focus_atoms = sorted_atoms[:focus_count]

        if has_heating_cooling_conflict:
            directions_text = """【建议优化方向（冲突负荷场景）】
当前供暖与制冷负荷均需改善。
请优先选择对全年能耗更稳健的字段组合，但不要被固定模板束缚。
"""
        else:
            directions_text = "【建议优化方向】本轮可从以下方向灵活组合字段：\n"

        directions_text += "- 说明：以下方向仅作引导，不做对象-字段死绑定；请基于候选对象字段自由排列组合。\n"
        for atom in focus_atoms:
            usage = usage_scores.get(atom["name"], 0)
            sample_tokens = "、".join(atom["keywords"][:4])
            directions_text += f"  • {atom['name']}（历史使用{usage}次，关键词示例：{sample_tokens}）：{atom['description']}\n"

        return directions_text
