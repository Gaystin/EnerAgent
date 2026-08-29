import re
from typing import Dict

def analyze_user_intent(user_request: str) -> Dict:
    """
    分析用户的真实意图（用户可能不了解IDF结构）。
    比如"降低遮阳系数"可能意味着"增加反射率"或"减少透射率"。
    """
    intent = {
        'raw_request': user_request,
        'likely_goals': [],
        'possible_actions': [],
    }

    request_lower = user_request.lower()

    user_intent_patterns = {
        '降低.*太阳.*辐射': {
            'goals': ['减少太阳热进入室内', '提高夏季隔热能力'],
            'actions': ['增加反射率', '减少透射率', '提高SHGC'],
        },
        '减少.*遮阳': {
            'goals': ['减少遮阳效果', '增加光透入'],
            'actions': ['降低反射率', '提高透射率', '降低SHGC'],
        },
        '降低.*遮阳': {
            'goals': ['减少太阳热进入', '增加遮阳效果'],
            'actions': ['增加反射率', '减少透射率', '降低SHGC'],
        },
        '提高.*隔热': {
            'goals': ['增加隔热性能', '减少热传递'],
            'actions': ['减少透射率', '增加反射率', '增加厚度'],
        },
        '改善.*保温': {
            'goals': ['提高保温性能', '减少热损失'],
            'actions': ['增加热阻', '降低导热系数', '增加厚度'],
        },
        '降低.*渗透': {
            'goals': ['减少冬季热损失', '提高气密性'],
            'actions': ['减少换气次数', '减少单位面积渗透量'],
        },
        '减少.*空气.*渗透': {
            'goals': ['减少冬季热损失', '提高气密性'],
            'actions': ['减少换气次数', '减少单位面积渗透量'],
        },
        '降低.*照明': {
            'goals': ['减少照明能耗', '降低照明功率'],
            'actions': ['降低照明功率密度', '降低人均照明功率'],
        },
        '提高.*照明.*效率': {
            'goals': ['提高照明效率', '在相同亮度下减少功耗'],
            'actions': ['降低照明功率密度'],
        },
    }

    for pattern, analysis in user_intent_patterns.items():
        if re.search(pattern, request_lower):
            intent['likely_goals'] = analysis.get('goals', [])
            intent['possible_actions'] = analysis.get('actions', [])
            break

    if not intent['likely_goals']:
        keyword_intent_map = {
            '降低': {
                'goals': ['降低该参数的值或影响'],
                'actions': ['减少相关字段值', '提高相关阻力'],
            },
            '提高': {
                'goals': ['提高该参数的值或影响'],
                'actions': ['增加相关字段值', '降低相关阻力'],
            },
            '减少': {
                'goals': ['减少相关影响'],
                'actions': ['降低相关参数值'],
            },
        }

        for keyword, analysis in keyword_intent_map.items():
            if keyword in request_lower:
                intent['likely_goals'] = analysis.get('goals', [])
                intent['possible_actions'] = analysis.get('actions', [])
                break

    return intent
