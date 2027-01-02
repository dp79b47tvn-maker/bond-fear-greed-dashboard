# -*- coding: utf-8 -*-
"""
Part B: 11 因子的 2,047 種非空組合爆破回測與 Walk-Forward 樣本外驗證 (scripts/run_partb_combination_backtest.py)

功能：
1. 讀取 factor_scores_matrix.csv (11 個有效因子，2020 ~ 2026 共 2408 個交易日)。
2. 計算 2^11 - 1 = 2,047 種因子的非空組合 (等權平均綜合分數)。
3. 切分 Walk-Forward 樣本：
   - 樣本內 (In-Sample, IS): 2020-01-01 ~ 2024-12-31 (~5 年)
   - 樣本外 (Out-of-Sample, OOS): 2025-01-01 ~ 2026-08-04 (~1.6 年)
4. 對每一種組合計算：
   - 因子個數 (n_factors)
   - 尾端反轉分數 (Tail Reversion Score) = 恐懼端(0-24)超額 - 貪婪端(76-100)超額
   - 恐懼端/貪婪端 樣本天數 n 與 20日勝率 %
   - 多天期 IC (5日/20日/60日 Spearman 秩相關)
   - 樣本內/樣本外 夏普比率 (IS Sharpe vs OOS Sharpe) 與 衰退率 (OOS Decay)
5. 輸出 `partb_combination_results.csv`；網頁結論由 screening_render._build_partb_section_html() 產生。
"""

import os
import sys
import itertools
import pandas as pd
import numpy as np
from scipy import stats

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

FACTORS = [
    "momentum", "strength", "duration", "move", "curve", "inflation",
    "cand_copper_gold", "cand_credit_spread", "cand_swap_spread", "cand_sofr_ted_spread", "cand_inflation_1y"
]

FACTOR_NAMES = {
    "momentum": "動能 (10Y-SMA125)",
    "strength": "強度 (NQ 52W區間)",
    "duration": "存續期間避險 (TLT-SHY)",
    "move": "波動度 (MOVE偏態)",
    "curve": "殖利率曲線 (10Y-2Y)",
    "inflation": "通膨意外 (CPI-10YBE)",
    "cand_copper_gold": "銅金比報酬差",
    "cand_credit_spread": "IG企業債利差",
    "cand_swap_spread": "10Y Swap Spread",
    "cand_sofr_ted_spread": "SOFR-3M利差",
    "cand_inflation_1y": "1年通膨預期價差"
}

def evaluate_combination(combo_factors, df, is_mask, oos_mask):
    """計算單一組合在全樣本、樣本內(IS)與樣本外(OOS)的各項指標。"""
    # 1. 等權平均算綜合分數
    combo_score = df[list(combo_factors)].mean(axis=1, skipna=True)
    
    # 2. 全樣本指標
    valid_mask = combo_score.notna() & df["fwd_20d_excess_bp"].notna()
    df_valid = df[valid_mask].copy()
    c_score = combo_score[valid_mask]
    
    # 計算 Speaman IC
    ic_5d = stats.spearmanr(c_score, df_valid["fwd_5d_excess_bp"])[0] if len(df_valid) > 20 else 0
    ic_20d = stats.spearmanr(c_score, df_valid["fwd_20d_excess_bp"])[0] if len(df_valid) > 20 else 0
    ic_60d = stats.spearmanr(c_score, df_valid["fwd_60d_excess_bp"])[0] if len(df_valid) > 20 else 0

    # 極端分桶 (0-24 恐懼 / 76-100 貪婪)
    fear_mask = c_score < 25
    greed_mask = c_score > 75

    fear_n = int(fear_mask.sum())
    greed_n = int(greed_mask.sum())

    fear_excess_20d = df_valid.loc[fear_mask, "fwd_20d_excess_bp"].mean() if fear_n > 0 else 0.0
    greed_excess_20d = df_valid.loc[greed_mask, "fwd_20d_excess_bp"].mean() if greed_n > 0 else 0.0

    # 尾端反轉分數 = (恐懼端超額, 期待<0殖利率下降) - (貪婪端超額, 期待>0殖利率上升)
    # 反轉目標：恐懼後殖利率下跌(價格漲, 期待excess_bp為負) / 貪婪後殖利率上升(價格跌, 期待excess_bp為正)
    # 故 逆勢反轉得分 = (- fear_excess_20d) + (greed_excess_20d)
    tail_reversion_score = (- fear_excess_20d) + (greed_excess_20d)

    # 勝率
    fear_win_rate = (np.sum(df_valid.loc[fear_mask, "fwd_20d_excess_bp"] < 0) / fear_n * 100) if fear_n > 0 else 0.0
    greed_win_rate = (np.sum(df_valid.loc[greed_mask, "fwd_20d_excess_bp"] > 0) / greed_n * 100) if greed_n > 0 else 0.0

    # 3. 策略模擬 (簡易夏普比率算 IS / OOS)
    # 部位 size: (50 - score) / 50 (恐懼買多，貪婪做空)
    pos = (50.0 - c_score) / 50.0
    daily_pnl = pos.shift(1) * (-df_valid["fwd_5d_bp"] / 5.0)  # 殖利率下降 = 多頭獲利
    daily_pnl = daily_pnl.dropna()

    is_sub = daily_pnl[is_mask.reindex(daily_pnl.index, fill_value=False)]
    oos_sub = daily_pnl[oos_mask.reindex(daily_pnl.index, fill_value=False)]

    is_sharpe = (is_sub.mean() / is_sub.std() * np.sqrt(252)) if len(is_sub) > 20 and is_sub.std() > 0 else 0.0
    oos_sharpe = (oos_sub.mean() / oos_sub.std() * np.sqrt(252)) if len(oos_sub) > 20 and oos_sub.std() > 0 else 0.0

    return {
        "combo_key": "+".join(combo_factors),
        "combo_label": " + ".join([FACTOR_NAMES[f] for f in combo_factors]),
        "n_factors": len(combo_factors),
        "ic_5d": ic_5d,
        "ic_20d": ic_20d,
        "ic_60d": ic_60d,
        "tail_reversion_score": tail_reversion_score,
        "fear_n": fear_n,
        "greed_n": greed_n,
        "fear_excess_20d": fear_excess_20d,
        "greed_excess_20d": greed_excess_20d,
        "fear_win_rate": fear_win_rate,
        "greed_win_rate": greed_win_rate,
        "is_sharpe": is_sharpe,
        "oos_sharpe": oos_sharpe,
        "sharpe_decay": (oos_sharpe / is_sharpe) if is_sharpe > 0 else 0.0
    }

def main():
    print("=== 1. 載入 factor_scores_matrix.csv ===")
    matrix_file = "factor_scores_matrix.csv"
    if not os.path.exists(matrix_file):
        print(f"錯誤：找不到 {matrix_file}")
        return

    df = pd.read_csv(matrix_file)
    df["Date"] = pd.to_datetime(df["date"])
    df = df.set_index("Date").sort_index()

    print(f"資料筆數：{len(df)} 天 ({df.index.min().date()} ~ {df.index.max().date()})")

    # 定義 Walk-Forward 樣本劃分
    is_mask = pd.Series(df.index <= pd.Timestamp("2024-12-31"), index=df.index)
    oos_mask = pd.Series(df.index >= pd.Timestamp("2025-01-01"), index=df.index)
    print(f"  - 樣本內 (IS): {df[is_mask].index.min().date()} ~ {df[is_mask].index.max().date()} (共 {is_mask.sum()} 天)")
    print(f"  - 樣本外 (OOS): {df[oos_mask].index.min().date()} ~ {df[oos_mask].index.max().date()} (共 {oos_mask.sum()} 天)")

    print("\n=== 2. 開始 2,047 種組合爆破運算 (2^11 - 1) ===")
    results = []
    
    total_combos = 2**len(FACTORS) - 1
    counter = 0

    for r in range(1, len(FACTORS) + 1):
        for combo in itertools.combinations(FACTORS, r):
            counter += 1
            if counter % 300 == 0 or counter == total_combos:
                print(f"  計算進度：{counter}/{total_combos} ({counter/total_combos*100:.1f}%)...")
            res = evaluate_combination(combo, df, is_mask, oos_mask)
            results.append(res)

    res_df = pd.DataFrame(results)

    # 排序
    # 按尾端反轉分數降冪排序
    res_df = res_df.sort_values(by="tail_reversion_score", ascending=False)

    out_csv = "partb_combination_results.csv"
    res_df.to_csv(out_csv, index=False, encoding="utf-8-sig")
    print(f"\n✓ 爆破回測完成！已匯出完整結果至 {out_csv} (共 {len(res_df)} 筆)")

    print("結論區塊由 screening_render._build_partb_section_html() 產生，執行 python3 factor_screening.py --rebuild-index 更新網頁。")

if __name__ == "__main__":
    main()
