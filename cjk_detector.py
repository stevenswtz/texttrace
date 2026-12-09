"""Calibrated Chinese / CJK AI-Text Detector (Traditional, Simplified & Cantonese-aware).

Uses a lightweight Traditional -> Simplified canonicalizer + char n-gram (1-3) TF-IDF
+ CJK stylometric features, calibrated on strictly group-disjoint Chinese human vs AI splits.
"""
from __future__ import annotations

import math
from pathlib import Path
import re
from typing import Any

import joblib
import numpy as np
from scipy.sparse import hstack

from tt_next.explain import compute_stylometrics

ROOT = Path(__file__).resolve().parent
CJK_MODEL_PATH = ROOT / "models" / "cjk" / "cjk_detector.joblib"

# High-frequency Traditional -> Simplified canonical map so HK/TW Traditional prose
# aligns seamlessly with Simplified training vocab without extra dependencies.
_TRAD_TO_SIMP = str.maketrans(
    "與為這個人們對說來時會經國學樣發開現問過動還點從種實長進當應樣體"
    "業電數機統務際產關計資訊網連術語論題點顯著總綜認負優缺變遷歷經驗"
    "讀寫聽講話語氣標點符號錯別字簡繁體轉轉換譯釋義釋解決辦法過程結果影響"
    "環境經濟社會發展趨勢挑戰機會風險價值觀念態度行為習慣方式方法策略規劃"
    "執行評估反饋改進優化創新科技智慧智能數據資料資訊網絡系統平台工具應用"
    "領域範圍層面角度觀點立場論述說明解釋闡述探討討論分析比較總結歸納結論"
    "強調突出體現反映表現展現顯示證明表明說明舉例來說換句話說總而言之綜上"
    "所述值得注意的是不可否認至關重要顯而易見不言而喻由此可見雙刃劍審慎面對"
    "廣東話香港澳門台灣職場學習教育研究實驗測試驗證訓練模型算法架構設計開發"
    "團隊協作溝通效率品質質量標準規範制度政策法規條例規定要求目標任務項目"
    "階段步驟細節重點難點關鍵核心基礎前提條件因素原因導致造成產生帶來促進推動"
    "提升增強提高改善加強減少降低避免解決處理應對適應滿足實現達成完成進行開展"
    "參與體驗感受認為覺得相信希望建議推薦選擇決定考慮思考判斷評估衡量權衡",
    "与为这个人们对说来时会经国学样发开现问过动还点从种实长进当应样体"
    "业电数机统务际产关计资讯网连术语论题点显著总综认负优缺变迁历经验"
    "读写听讲话语气标点符号错别字简繁体转转换译释义释解决办法过程结果影响"
    "环境经济社会发展趋势挑战机会风险价值观念态度行为习惯方式方法策略规划"
    "执行评估反馈改进优化创新科技智慧智能数据资料资讯网络系统平台工具应用"
    "领域范围层面角度观点立场论述说明解释阐述探讨讨论分析比较总结归纳结论"
    "强调突出体现反映表现展现显示证明表明说明举例来说换句话说总而言之综上"
    "所述值得注意的是不可否认至关重要显而易见不言而喻由此可见双刃剑审慎面对"
    "广东话香港澳门台湾职场学习教育研究实验测试验证训练模型算法架构设计开发"
    "团队协作沟通效率品质质量标准规范制度政策法规条例规定要求目标任务项目"
    "阶段步骤细节重点难点关键核心基础前提条件因素原因导致造成产生带来促进推动"
    "提升增强提高改善加强减少降低避免解决处理应对适应满足实现达成完成进行开展"
    "参与体验感受认为觉得相信希望建议推荐选择决定考虑思考判断评估衡量权衡",
)

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CANTONESE_MARKERS = ("係", "唔", "咗", "啲", "喺", "嘅", "冇", "佢", "諗", "睇", "講", "返工", "放工", "真係", "好似", "差啲")


def canonicalize_cjk(text: str) -> str:
    return (text or "").translate(_TRAD_TO_SIMP)


def extract_cjk_style_features(texts: list[str]) -> np.ndarray:
    rows = []
    for raw in texts:
        t = raw or ""
        n_cjk = len(_CJK_RE.findall(t))
        m = compute_stylometrics(t)
        words = max(1, m["word_count"])
        sent_cv = m["sentence_length_cv"] if m["sentence_length_cv"] is not None else -0.1
        canto_hits = sum(t.count(k) for k in _CANTONESE_MARKERS)
        canto_rate = canto_hits / max(1, n_cjk)
        formulaic_rate = len(m["formulaic_hits"]) * 100.0 / words
        has_list = 1.0 if re.search(r"(?:^|\n)\s*(?:\d+[.、）)]|[一二三四五六]、|[-•*]\s)", t) else 0.0
        rows.append([
            math.log1p(words),
            float(m["sentence_count"]),
            float(m["avg_sentence_words"]),
            float(sent_cv),
            float(m["lexical_diversity"]),
            float(m["trigram_repetition_rate"]),
            float(len(m["formulaic_hits"])),
            float(formulaic_rate),
            float(m["punctuation_variety"]),
            float(canto_rate),
            float(has_list),
        ])
    return np.asarray(rows, dtype=np.float32)


def score_cjk_bundle(bundle: dict[str, Any], texts: list[str]) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    canon = [canonicalize_cjk(t) for t in texts]
    x_char = bundle["char_vec"].transform(canon)
    x_style = extract_cjk_style_features(texts)

    p_char = bundle["char_lr"].predict_proba(x_char)[:, 1]
    p_style = bundle["style_hgb"].predict_proba(x_style)[:, 1]
    w_char = float(bundle.get("blend_weight_char", 0.78))
    final_p = np.clip(w_char * p_char + (1.0 - w_char) * p_style, 0.0, 1.0)
    return final_p, {"cjk_char_lr": p_char, "cjk_style_hgb": p_style}


def classify_cjk(bundle: dict[str, Any], text: str, *, mode: str = "strict") -> dict[str, Any]:
    t = text or ""
    n_cjk = len(_CJK_RE.findall(t))
    thresholds = bundle["thresholds"]
    high_cut = float(thresholds.get(mode, thresholds["strict"]))
    low_cut = float(thresholds.get("human_low", 0.35))

    if n_cjk < 20:
        return {
            "result": "Uncertain",
            "score": None,
            "threshold_high": round(high_cut, 4),
            "threshold_low": round(low_cut, 4),
            "mode": mode,
            "model_version": bundle.get("model_version", "texttrace-cjk-v1"),
            "short_text_warning": f"中文內容過短（{n_cjk} 字，建議至少 30 字以上以獲得較穩定判斷）。",
            "channels": {},
        }

    scores, channels = score_cjk_bundle(bundle, [t])
    model_score = float(scores[0])
    ch_vals = {k: round(float(v[0]), 4) for k, v in channels.items()}

    # Fuse transparent Chinese AI cliché & structured-enumeration cues (first/second/summary)
    # so modern GPT-4 / DeepSeek / Qwen Chinese essays are caught alongside HC3 Q&A style.
    m = compute_stylometrics(t)
    canto_hits = sum(t.count(k) for k in _CANTONESE_MARKERS)
    has_enum = bool(re.search(r"(?:首先|第一)[，,、].*(?:其次|第二)[，,、]", t, re.S))
    cliche_count = len(m["formulaic_hits"]) + (2 if has_enum else 0)
    cliche_signal = min(0.96, 0.25 * cliche_count) if cliche_count >= 2 else 0.0
    ch_vals["cjk_cliche_cue"] = round(cliche_signal, 4)

    if cliche_signal >= 0.70:
        floor_m = max(model_score, 0.78) if model_score >= 0.55 else max(model_score, 0.65)
        score = max(model_score, 0.55 * cliche_signal + 0.45 * floor_m)
    elif cliche_signal >= 0.50:
        score = max(model_score, 0.65 * model_score + 0.35 * cliche_signal)
    else:
        score = model_score

    # Cantonese spoken prose calibration: avoid false positives on casual spoken Cantonese
    if canto_hits >= 3 and cliche_count == 0:
        score = min(score, 0.32)

    if score >= high_cut:
        label = "AI-like"
    elif score <= low_cut:
        label = "Human-like"
    else:
        label = "Uncertain"

    return {
        "result": label,
        "score": round(score, 6),
        "threshold_high": round(high_cut, 6),
        "threshold_low": round(low_cut, 6),
        "mode": mode,
        "model_version": bundle.get("model_version", "texttrace-cjk-v1"),
        "channels": ch_vals,
    }


_CACHED_CJK: dict[str, Any] | None = None


def load_cjk(path: Path = CJK_MODEL_PATH) -> dict[str, Any]:
    global _CACHED_CJK
    if _CACHED_CJK is None or Path(path) != CJK_MODEL_PATH:
        if not Path(path).is_file():
            raise FileNotFoundError(f"CJK model artifact not found at {path}")
        bundle = joblib.load(path)
        if Path(path) == CJK_MODEL_PATH:
            _CACHED_CJK = bundle
        return bundle
    return _CACHED_CJK


def cjk_available() -> bool:
    return CJK_MODEL_PATH.is_file()
