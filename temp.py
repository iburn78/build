#%%
from dataclasses import dataclass
from typing import ClassVar, Literal
from threading import RLock

import matplotlib
# This project renders financial charts to files; it does not need GUI windows.
matplotlib.use("Agg")

import numpy as np
import pandas as pd
from datetime import datetime
from pathlib import Path
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import FuncFormatter
from data.tools import load
from data.tools.tools import set_KoreanFonts
from build.tools.tools import df_krx, get_id, get_name
from build.tools.analysis_tools import DEFAULT_KRW_UNIT, KRW_UNIT_KR, is_volume_cutoff_required, get_slope_intercept, round_sig, calc_increment, calc_alpha_beta, add_dfs

'''
ma: Marcap (until last day if is_volume_cutoff_required == True; if strict False then include today if it is after 12:00), Amount
outshares: # shares outstanding
volume: # shares traded 
amount: money amount traded (in a period)
slope: liear regression over all periods since start_date
recent_inc: comparing last 2 priods (e.g., last period movement)
ltm: last twelve months (last 4 qurarters)
aggregation: d, w, m, q (refer to the BLOCK_MAP)
'''

prices = load.get_prices()
volumes = load.get_volumes()
fr_main_db = load.get_fr_main_db()
kospi, kosdaq, kospi200 = load.get_market_index()

DEFAULT_AGGREGATION = 'd'

_FR_QCOLS = sorted(c for c in fr_main_db.columns if 'Q' in c)
code = '005930'
fr_target = fr_main_db.loc[fr_main_db['code'] == code]
last_qtr_fs = None
latest_col = next(
    (c for c in reversed(_FR_QCOLS) if fr_target[c].notna().any()),
    None
)
if latest_col is not None:
    cfs_last = fr_target.loc[fr_target['fs_div'] == 'CFS', latest_col]
    statement_type = 'CFS' if cfs_last.notna().any() else 'OFS'
    last_qtr_fs = (
        fr_target.loc[fr_target['fs_div'] == statement_type, ['account', latest_col]]
        .drop_duplicates('account', keep='first')
        .set_index('account')[latest_col]
    )

display(last_qtr_fs)