from __future__ import annotations

import re



class ExpressionEvaluator:
    def _apply_coefficient_to_expr(self, expr, coef):
        """将外部系数应用到表达式"""
        if not isinstance(expr, str):
            return expr

        expr_stripped = expr.strip()

        if re.search(r"\bcoefficient\b", expr_stripped, flags=re.IGNORECASE):
            return re.sub(r"\bcoefficient\b", str(coef), expr_stripped, flags=re.IGNORECASE)

        if re.fullmatch(r"\{?existing_value\}?", expr_stripped, flags=re.IGNORECASE):
            return f"existing_value * {coef}"

        return expr_stripped

    def _evaluate_expression(self, value, old_value):
        """计算单个表达式"""
        if not isinstance(value, str):
            try:
                num = float(value)
                if abs(num - round(num)) < 1e-6:
                    return float(round(num))
                return round(num, 6)
            except (ValueError, TypeError):
                return value
        
        value_lower = value.lower()
        has_expr = any(var in value_lower for var in ['old_value', 'original_value', 'existing_value', 'current_value'])
        
        if not has_expr:
            try:
                num = float(value)
                if abs(num - round(num)) < 1e-6:
                    return float(round(num))
                return round(num, 6)
            except (ValueError, TypeError):
                return value
        
        try:
            if old_value is None or old_value == '' or (isinstance(old_value, str) and old_value.strip() == ''):
                old_val_num = 0.0
            else:
                try:
                    old_val_num = float(old_value)
                except (ValueError, TypeError):
                    self.logger.warning(f"无法将原值 '{old_value}' 转换为数值，使用 0")
                    old_val_num = 0.0
            
            expr = value
            expr = re.sub(r'\{?old_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            expr = re.sub(r'\{?original_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            expr = re.sub(r'\{?existing_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            expr = re.sub(r'\{?current_value\}?', str(old_val_num), expr, flags=re.IGNORECASE)
            
            if any(dangerous in expr.lower() for dangerous in ['import', 'exec', 'eval', '__', 'open', 'os.']):
                self.logger.error(f"表达式包含不安全操作: {expr}")
                return value
            
            safe_globals = {"__builtins__": {}}
            safe_locals = {
                "min": min,
                "max": max,
                "abs": abs,
                "round": round,
                "pow": pow
            }
            result = eval(expr, safe_globals, safe_locals)
            try:
                num = float(result)
            except (ValueError, TypeError):
                return result
            if abs(num - round(num)) < 1e-6:
                return float(round(num))
            return round(num, 6)
        except Exception as e:
            self.logger.error(f"计算表达式 '{value}' 失败: {e}")
            return value
