from __future__ import annotations

import os
import sqlite3


class MetricsExtractor:
    def _extract_metrics_from_report_data(self, cursor):
        """当TabularData缺失时，从ReportData/ReportDataDictionary回退提取能耗。"""
        metrics = {
            'total_site_energy_kwh': 0,
            'eui_kwh_per_m2': 0,
            'total_cooling_kwh': 0,
            'total_heating_kwh': 0,
            'total_cooling_kwh_per_m2': 0,
            'total_heating_kwh_per_m2': 0
        }

        def _sum_name_j_prefer_non_hourly(name):
            cursor.execute(
                """
                SELECT rdd.ReportingFrequency, COALESCE(SUM(rd.Value), 0)
                FROM ReportData rd
                JOIN ReportDataDictionary rdd ON rd.ReportDataDictionaryIndex = rdd.ReportDataDictionaryIndex
                WHERE rdd.Name = ?
                AND rdd.Units = 'J'
                GROUP BY rdd.ReportingFrequency
                """,
                (name,),
            )
            rows = cursor.fetchall()
            if not rows:
                return 0.0

            by_freq = {str(freq or '').strip(): float(val or 0.0) for freq, val in rows}
            for preferred in ('Monthly', 'RunPeriod', 'Daily', 'Hourly'):
                if preferred in by_freq:
                    return by_freq[preferred]
            return float(next(iter(by_freq.values()), 0.0))

        total_components = [
            'Electricity:Facility',
            'NaturalGas:Facility',
            'AdditionalFuel:Facility',
            'DistrictCooling:Facility',
            'DistrictHeating:Facility',
            'Coal:Facility',
            'FuelOilNo1:Facility',
            'FuelOilNo2:Facility',
            'Propane:Facility',
            'Gasoline:Facility',
            'Diesel:Facility',
            'Steam:Facility',
        ]
        total_j = sum(_sum_name_j_prefer_non_hourly(name) for name in total_components)

        cooling_components = [
            'Cooling:Electricity',
            'Cooling:NaturalGas',
            'Cooling:DistrictCooling',
            'Cooling:DistrictHeating',
            'Cooling:Propane',
            'Cooling:Steam',
        ]
        cooling_j = sum(_sum_name_j_prefer_non_hourly(name) for name in cooling_components)

        heating_components = [
            'Heating:Electricity',
            'Heating:NaturalGas',
            'Heating:DistrictHeating',
            'Heating:DistrictCooling',
            'Heating:Propane',
            'Heating:Steam',
        ]
        heating_j = sum(_sum_name_j_prefer_non_hourly(name) for name in heating_components)

        metrics['total_site_energy_kwh'] = round(total_j / 3_600_000.0, 2)
        metrics['total_cooling_kwh'] = round(cooling_j / 3_600_000.0, 2)
        metrics['total_heating_kwh'] = round(heating_j / 3_600_000.0, 2)

        cursor.execute(
            """
            SELECT COALESCE(SUM(FloorArea * Multiplier * ListMultiplier), 0)
            FROM Zones
            WHERE IsPartOfTotalArea = 1
            """
        )
        area_result = cursor.fetchone()
        building_area_m2 = float(area_result[0] or 0.0) if area_result else 0.0

        if building_area_m2 > 0 and metrics['total_site_energy_kwh'] > 0:
            metrics['eui_kwh_per_m2'] = round(metrics['total_site_energy_kwh'] / building_area_m2, 4)
            metrics['total_cooling_kwh_per_m2'] = round(metrics['total_cooling_kwh'] / building_area_m2, 4)
            metrics['total_heating_kwh_per_m2'] = round(metrics['total_heating_kwh'] / building_area_m2, 4)
            try:
                self.building_area_m2 = float(building_area_m2)
            except Exception:
                self.building_area_m2 = None

        self.logger.debug("TabularData缺失，已使用ReportData回退提取能耗指标")
        return metrics

    def extract_metrics(self, sim_dir):
        """从SQLite数据库提取能耗指标"""
        try:
            sql_file = os.path.join(sim_dir, "eplusout.sql")
            if not os.path.exists(sql_file):
                self.logger.error(f"SQL文件不存在: {sql_file}")
                return None
            
            conn = sqlite3.connect(sql_file)
            cursor = conn.cursor()
            
            metrics = {
                'total_site_energy_kwh': 0,
                'eui_kwh_per_m2': 0,
                'total_cooling_kwh': 0,
                'total_heating_kwh': 0,
                'total_cooling_kwh_per_m2': 0,
                'total_heating_kwh_per_m2': 0
            }

            def _table_exists(table_name):
                cursor.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
                    (table_name,)
                )
                return cursor.fetchone() is not None
            
            try:
                if not _table_exists('TabularData'):
                    fallback_metrics = self._extract_metrics_from_report_data(cursor)
                    conn.close()
                    if fallback_metrics.get('total_site_energy_kwh', 0) > 0:
                        self.logger.info("✓ 从ReportData回退提取能耗数据成功")
                        self.logger.info(f"  总建筑能耗: {fallback_metrics['total_site_energy_kwh']} kWh")
                        self.logger.info(f"  单位面积总建筑能耗: {fallback_metrics['eui_kwh_per_m2']} kWh/m²")
                        self.logger.info(f"  冷却能耗: {fallback_metrics['total_cooling_kwh_per_m2']} kWh/m²")
                        self.logger.info(f"  供暖能耗: {fallback_metrics['total_heating_kwh_per_m2']} kWh/m²")
                        return fallback_metrics

                    self.logger.warning("⚠ ReportData回退提取未获得有效总能耗")
                    return None

                # 从TabularData表中查询能耗数据（单位：GJ）
                # 数据结构：Total End Uses行包含所有能源类型的汇总
                # 包括：Electricity, Natural Gas, Coal, District Cooling/Heating等
                # 过滤条件：
                # - 不包含"Source"前缀（因为Source是换算后的，会重复计算）
                # - 不包含"Water"（这是用水量，不是能耗）
                
                # 1. 查询总建筑能耗 - Total End Uses行的所有非Source、非Water能源求和
                cursor.execute("""
                    SELECT su.Value, COALESCE(SUM(CAST(t.Value AS FLOAT)), 0) as TotalEnergy
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings st ON t.TableNameIndex = st.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Total End Uses'
                    AND st.Value = 'End Uses'
                    AND su.Value IN ('GJ', 'kWh')
                    AND sc.Value NOT LIKE 'Source%'
                    AND sc.Value != 'Water'
                    GROUP BY su.Value
                """)

                total_rows = cursor.fetchall()
                total_by_unit = {u: float(v) for u, v in total_rows}
                if 'GJ' in total_by_unit:
                    metrics['total_site_energy_kwh'] = round(total_by_unit['GJ'] * 277.778, 2)
                elif 'kWh' in total_by_unit:
                    metrics['total_site_energy_kwh'] = round(total_by_unit['kWh'], 2)
                self.logger.debug(f"总建筑能耗: {metrics['total_site_energy_kwh']} kWh")
                
                # 2. 查询冷却能耗 - Cooling行的所有非Source、非Water能源求和
                cursor.execute("""
                    SELECT su.Value, COALESCE(SUM(CAST(t.Value AS FLOAT)), 0) as CoolingEnergy
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings st ON t.TableNameIndex = st.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Cooling'
                    AND st.Value = 'End Uses'
                    AND su.Value IN ('GJ', 'kWh')
                    AND sc.Value NOT LIKE 'Source%'
                    AND sc.Value != 'Water'
                    GROUP BY su.Value
                """)

                cooling_rows = cursor.fetchall()
                cooling_by_unit = {u: float(v) for u, v in cooling_rows}
                if 'GJ' in cooling_by_unit:
                    metrics['total_cooling_kwh'] = round(cooling_by_unit['GJ'] * 277.778, 2)
                elif 'kWh' in cooling_by_unit:
                    metrics['total_cooling_kwh'] = round(cooling_by_unit['kWh'], 2)
                self.logger.debug(f"冷却能耗: {metrics['total_cooling_kwh']} kWh")
                
                # 3. 查询供暖能耗 - Heating行的所有非Source、非Water能源求和
                cursor.execute("""
                    SELECT su.Value, COALESCE(SUM(CAST(t.Value AS FLOAT)), 0) as HeatingEnergy
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings st ON t.TableNameIndex = st.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Heating'
                    AND st.Value = 'End Uses'
                    AND su.Value IN ('GJ', 'kWh')
                    AND sc.Value NOT LIKE 'Source%'
                    AND sc.Value != 'Water'
                    GROUP BY su.Value
                """)

                heating_rows = cursor.fetchall()
                heating_by_unit = {u: float(v) for u, v in heating_rows}
                if 'GJ' in heating_by_unit:
                    metrics['total_heating_kwh'] = round(heating_by_unit['GJ'] * 277.778, 2)
                elif 'kWh' in heating_by_unit:
                    metrics['total_heating_kwh'] = round(heating_by_unit['kWh'], 2)
                self.logger.debug(f"供暖能耗: {metrics['total_heating_kwh']} kWh")
                
                # 4. 查询单位面积总建筑能耗 (MJ/m²) 并转换为 kWh/m²
                cursor.execute("""
                    SELECT su.Value, t.Value
                    FROM TabularData t 
                    JOIN Strings sr ON t.RowNameIndex = sr.StringIndex 
                    JOIN Strings sc ON t.ColumnNameIndex = sc.StringIndex 
                    JOIN Strings su ON t.UnitsIndex = su.StringIndex 
                    WHERE sr.Value = 'Total Site Energy'
                    AND sc.Value = 'Energy Per Total Building Area'
                    AND su.Value IN ('MJ/m2', 'kWh/m2')
                    ORDER BY CASE WHEN su.Value = 'MJ/m2' THEN 0 ELSE 1 END
                    LIMIT 1
                """)
                
                eui_result = cursor.fetchone()
                if eui_result:
                    try:
                        eui_unit, eui_value = eui_result
                        eui_value = float(eui_value)
                        if eui_unit == 'MJ/m2':
                            metrics['eui_kwh_per_m2'] = round(eui_value / 3.6, 2)
                        else:
                            metrics['eui_kwh_per_m2'] = round(eui_value, 2)
                        self.logger.debug(f"单位面积总建筑能耗: {metrics['eui_kwh_per_m2']} kWh/m²")
                    except Exception as e:
                        self.logger.warning(f"无法从SQL查询单位面积总建筑能耗: {e}")
                
                # 在关闭连接前，尝试根据 Total Site EUI 计算建筑面积并把冷/暖能耗转换为 kWh/m²
                building_area_m2 = None
                try:
                    if metrics.get('eui_kwh_per_m2') and metrics.get('eui_kwh_per_m2') > 0 and metrics.get('total_site_energy_kwh') and metrics.get('total_site_energy_kwh') > 0:
                        building_area_m2 = metrics['total_site_energy_kwh'] / metrics['eui_kwh_per_m2']
                        self.logger.debug(f"计算建筑面积: {building_area_m2:.2f} m² (total_kWh / eui_kWh_per_m2)")
                        # 保存为全局属性以便后续轮次回退使用
                        try:
                            self.building_area_m2 = float(building_area_m2)
                        except Exception:
                            self.building_area_m2 = None
                        # 将冷/暖能耗从 kWh 转为 kWh/m²（按建筑总面积）
                        if building_area_m2 and building_area_m2 > 0:
                            old_cooling = metrics.get('total_cooling_kwh', 0)
                            old_heating = metrics.get('total_heating_kwh', 0)
                            metrics['total_cooling_kwh_per_m2'] = round(old_cooling / building_area_m2, 4)
                            metrics['total_heating_kwh_per_m2'] = round(old_heating / building_area_m2, 4)
                            self.logger.debug(f"冷却能耗: {old_cooling} kWh -> {metrics['total_cooling_kwh_per_m2']} kWh/m²")
                            self.logger.debug(f"供暖能耗: {old_heating} kWh -> {metrics['total_heating_kwh_per_m2']} kWh/m²")
                except Exception as e:
                    self.logger.warning(f"计算建筑面积或转换冷/暖能耗为kWh/m²时出错: {e}")

                # 如果本次未能从EUI计算出建筑面积，但之前已知建筑面积，则使用历史建筑面积进行转换
                if (not building_area_m2 or building_area_m2 is None) and hasattr(self, 'building_area_m2') and self.building_area_m2:
                    try:
                        old_cooling = metrics.get('total_cooling_kwh', 0)
                        old_heating = metrics.get('total_heating_kwh', 0)
                        metrics['total_cooling_kwh_per_m2'] = round(old_cooling / self.building_area_m2, 4)
                        metrics['total_heating_kwh_per_m2'] = round(old_heating / self.building_area_m2, 4)
                        self.logger.debug(f"回退使用已知建筑面积 {self.building_area_m2:.2f} m² 进行冷/暖能耗转换: {old_cooling}->{metrics['total_cooling_kwh_per_m2']} kWh/m²")
                        building_area_m2 = self.building_area_m2
                    except Exception as e:
                        self.logger.warning(f"使用历史建筑面积转换冷/暖能耗时出错: {e}")

                # TabularData存在但未取到有效总能耗时，回退到ReportData，避免第0轮直接中断
                if metrics.get('total_site_energy_kwh', 0) <= 0:
                    fallback_metrics = self._extract_metrics_from_report_data(cursor)
                    if fallback_metrics.get('total_site_energy_kwh', 0) > 0:
                        metrics = fallback_metrics
                        building_area_m2 = self.building_area_m2 if hasattr(self, 'building_area_m2') else None
                        self.logger.info("TabularData能耗为空，已回退到ReportData提取")

                conn.close()

                # 验证数据完整性
                if metrics['total_site_energy_kwh'] > 0:
                    self.logger.info("✓ 从SQL数据库成功提取能耗数据")
                    self.logger.info(f"  总建筑能耗: {metrics['total_site_energy_kwh']} kWh")
                    self.logger.info(f"  单位面积总建筑能耗: {metrics['eui_kwh_per_m2']} kWh/m²")
                    # 基于是否成功计算到建筑面积来标注单位
                    if building_area_m2:
                        self.logger.info(f"  冷却能耗: {metrics['total_cooling_kwh_per_m2']} kWh/m²")
                        self.logger.info(f"  供暖能耗: {metrics['total_heating_kwh_per_m2']} kWh/m²")
                    else:
                        self.logger.info(f"  冷却能耗: {metrics['total_cooling_kwh']} kWh (未转换为 kWh/m²)")
                        self.logger.info(f"  供暖能耗: {metrics['total_heating_kwh']} kWh (未转换为 kWh/m²)")
                    return metrics
                else:
                    self.logger.warning("⚠ 无法从SQL数据库提取能耗数据")
                    return None
                    
            except Exception as e:
                self.logger.error(f"✗ SQL查询异常: {e}")
                conn.close()
                return None
        
        except Exception as e:
            self.logger.error(f"✗ 提取数据异常: {e}")
            import traceback
            self.logger.error(traceback.format_exc())
            return None
