import os
import json
import sys
from pathlib import Path

#------------------------------------------------------------------
# Project parameters:
#------------------------------------------------------------------

OLLAMA_ACCOUNT = 'it' # 'it', (13 monthly)
                      # 'cp', 
                      # 'ak', 'hm' (hotmail)

# LLMs: local, ollama, openai
DEFAULT_BIZ_LLM = 'ollama' 
DEFAULT_RESEARCH_LLM = 'ollama'
DEFAULT_NEWS_LLM = 'ollama'
CLASSIFICATION_LLM = 'ollama'
AGENT_RETRIES = 3
USAGE_REQUEST_LIMIT = 2 # maximum model requests per research run (minimum is 2: one for keyword and another for summary)
WEB_SEARCH_MAX_CALLS_PER_REQUEST = 1

# Minimum time between HTML update-button requests for the same model, in minutes.
HTML_UPDATE_BUTTONS_MIN_LAPSE_REQUIRED = 0.1

# financials
FORCE_FINANCIALS_REGENERATE = True
# if set to True, financials and PNG, HTML are regenerated, saves JSON with a new timestamp.

FINANCIALS_UPDATE_PERIOD_HR = 0.5 # Hours 
# if set to 0, then financials eligible for recalculation on each update: if the recalculated financials are unchanged, the JSON and existing PNG are left alone.
# The HTML can still be regenerated if child financials changed or the HTML is missing.
# The .md research file follows separate refresh logic, so it isn’t automatically regenerated just because the financial update period is zero.

# news
NEWS_CUTOFF_MONTHS = 6 # Maximum age of Google News search results; not a freshness target.
NEWS_REFRESH_THRES = 20 # business days (excl. weekends and KR holidays) - applied to components and valuechains
NEWS_REFRESH_THRES_HIGH_MARCAP = 7 # business days - to profiles and segments
NEWS_REFRESH_THRES_LOW_MARCAP = 15 
NEWS_REFRESH_THRES_MARCAP = 1e12 # KRW; financials marcap is scaled by meta.unit
NEWS_WEB_SEARCH_RECENCY_DAYS = 21 # Calendar days; stale sources trigger web-search fallback.
NUM_TO_CRAWL = 3 # number of articles to crawl for each keyword
NUM_TO_CRAWL_DEFAULT = 10 # max 10 articles
SHOW_CRAWL_RES = True
NUM_TO_FEED_LLM = 10 # number of articles to provide to LLM
TRIGGER_LLM_WEB_SEARCH = 3 # Search when relevant items are few, or when all kept sources are stale.
# os.environ["BUILD_COLLECT_NEWS"] = "0" # to override defaults - True: 1 (mac), False: 0 (other)
NEWS_WEB_SEARCH_TOOL_ENABLE = True # if not sufficient news is collected, then launch llm web seaerch for news (effective only when BIULD_COLLECT_NEWS is on)

# research
LLM_RESEARCH_REFRESH_THRES = 90 # days
FN_UPDATE_INTERVAL_DAYS = 30 # days; refresh cached FnGuide Profile analysis series
COST_ASSESS_PRECISION = -1  # Decimal exponent for 1time_cost assessment values.
SEARCH_CONTEXT_SIZE = "medium" # openai setting
MAX_RESULT_OLLAMA_WEB_SEARCH = 7  # None uses Ollama's maximum of 10 results
OLLAMA_WEB_SEARCH_RESULT_CONTENT_CHARS = 5000  # Set to None to include full result content
# os.environ["BUILD_LLM_RESEARCH"] = "0" # to override defaults - True: 1 (mac), False: 0 (other)

# base-mearsure periods
BASE_PERIOD = 120 # days
MEASURE_PERIOD = 20 # days 

# ind plot 
INDIVIDUAL_PLOT_PERIOD_LONG = 120 # days
INDIVIDUAL_PLOT_PERIOD_SHORT = 20 # days

# movmements plot (mv)
MV_MIN_MARCAP = 3e11
MV_CLOSESTS_N_TO_CHOOSE = 5

# parallel running
NUM_THREAD_TO_RUN = 8

#------------------------------------------------------------------
# Model parameters:
#------------------------------------------------------------------

# profile
# - overview
OVERVIEW_REFRESH_THRES = 90 # days

# - business
# Set True for a one-time business-schema refresh after adding/removing Business
# fields, then set back to False. Reviewed profiles regenerate safely: reviewed
# tags, notes, segments, create_segments, and reviewed are preserved, while
# segment estimates and other generated fields can be refreshed.
FORCE_LLM_TO_REGEN_BUSINESS = False
if FORCE_LLM_TO_REGEN_BUSINESS: 
    print("====================================================", file=sys.stderr)
    print("FORCE_LLM_TO_REGEN_BUSINESS is ON ---> Shut this OFF", file=sys.stderr)
    print("====================================================", file=sys.stderr)
PROFILE_SEARCH_THEME = ['실적', '전망']

# - other
PROFILE_LIST_SCOPES = [
    "A-L",
    "M-Z",
    "ㄱㄴㄷ",
    "ㄹㅁㅂ",
    "ㅅㅇㅈ",
    "ㅊㅋㅌ", 
    "ㅍㅎ",
    "0-9",
]

# segment
MAX_SEGMENTS = 5
REV_ANNUAL_THRES_2ND_SEGMENT_CREATION = 1e12 # 1e12 = 1조
SEGMENT_MIN_REVENUE_SHARE = 0.05
SEGMENT_SEARCH_THEME = ['사업부', '실적']

# component
COMPONENT_SEARCH_THEME = ['산업', '업종']
COMPONENT_LIST_SCOPES = [
    "A-Z",
    "ㄱ-ㅅ",
    "ㅇ-ㅎ", 
    "0-9",
]
# valuechian
VALUECHAIN_SEARCH_THEME = ['산업', '밸류체인', '업계']
VALUECHAIN_LIST_SCOPES = [
    "A-Z",
    "ㄱ-ㅎ",
    "0-9",
]
#------------------------------------------------------------------
# Display dict in html
#------------------------------------------------------------------

COLLAPSED_PATHS = {
    'meta', 
    'shape.last_qtr',
    'assess_data.alpha_beta.from_start_date', 
    # 'shape.financials'
}
NO_CHART_KEYS = {
    'key',
    'unit',
    'code',
    'base_per',
    'measure_per',
    'indp_long',
    'indp_short',
    '-m_rank', 
    '-r_rank',
    '-o_rank',
}

#------------------------------------------------------------------
# Project settings:
#------------------------------------------------------------------
# project "build"
THIS_PROJECT = Path(__file__).resolve().parents[1]
DATASET_DIR = THIS_PROJECT / "dataset"
REFS_DIR = DATASET_DIR / "refs"
CLASSIFICATION_STRUCTURE = REFS_DIR / "classification_structure.json"
CLASSIFICATION_PATH = max(REFS_DIR.glob("krics_[0-9]*"), default=None) / "summary.pkl"

# projects path
PROJECTS_DIR = THIS_PROJECT.parent

# project "data"
BASE_DATA_DIR = PROJECTS_DIR / "data"
DATA_MARKET_DIR = BASE_DATA_DIR / "market"
QP_PLOTS_DIR = DATA_MARKET_DIR / "plots"
FG_CHART_FETCH_PERIOD_HR = 13.5 # hrs
IR_FX_REFRESH_PERIOD_HR = 13.5 # hrs rates and FX refreshes
MKT_FLOWS_REFRESH_PERIOD_HR = 13.5 # hrs

BUILD_DIR = BASE_DATA_DIR / "build"
PROFILES_DIR = BUILD_DIR / "profiles"
COMPONENTS_DIR = BUILD_DIR / "components"
VALUECHAINS_DIR = BUILD_DIR / "valuechains"

NEWS_DIR = BUILD_DIR / "news"
PROFILE_NEWS_DIR = NEWS_DIR / "profiles"
COMPONENT_NEWS_DIR = NEWS_DIR / "components"
VALUECHAIN_NEWS_DIR = NEWS_DIR / "valuechains"

for directory in (
    PROFILE_NEWS_DIR,
    COMPONENT_NEWS_DIR,
    VALUECHAIN_NEWS_DIR,
    PROFILES_DIR,
    COMPONENTS_DIR,
    VALUECHAINS_DIR,
):
    directory.mkdir(parents=True, exist_ok=True)

# may need to turn on local llm server (i.e., ollama: >> ollama serve)
OPENAI_CONF = PROJECTS_DIR / "config" / "openai_api.json"
with open(OPENAI_CONF, 'r') as json_file:
    config = json.load(json_file)

OPENAI_API_KEY = config['openai_api_key']
_OLLAMA_API_KEY_BY_ACCOUNT = {
    'it': 'ollama_api_key_i',
    'cp': 'ollama_api_key_c',
    'ak': 'ollama_api_key_a',
    'hm': 'ollama_api_key_h',
}
try:
    _olk = _OLLAMA_API_KEY_BY_ACCOUNT[OLLAMA_ACCOUNT]
except KeyError as exc:
    raise ValueError(f"Unknown OLLAMA_ACCOUNT: {OLLAMA_ACCOUNT!r}") from exc
OLLAMA_API_KEY = config[_olk]

_PLATFORM_COLLECTION_DEFAULT = "1" if sys.platform == "darwin" else "0"

def _env_enabled(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() not in {"0", "false", "no", "off"}

COLLECT_NEWS = _env_enabled("BUILD_COLLECT_NEWS", _PLATFORM_COLLECTION_DEFAULT)
COLLECT_LLM_RESEARCH = _env_enabled("BUILD_LLM_RESEARCH", _PLATFORM_COLLECTION_DEFAULT)


TEMPLATE_HTML = THIS_PROJECT / "tools" / "templates" / "dict_template.html"

show_in_search = """Search tips
• Search Profiles (including segments), Components, and Valuechains by a case-insensitive part of their displayed name or ID.
• Press Enter to open an exact match, or the only result when there is one.
• If nothing matches locally, enter an exact listed-company name or numeric stock code and press Enter to look up and create its Profile.
• Use #tag to find models with that exact tag (case-insensitive).
• Use #tags to list all unique tags.
• Press / from any page to focus search and show these tips."""

def llm_selector(mode='local'):
    if mode == 'ollama':
        base_url='https://ollama.com/v1'
        api_key = OLLAMA_API_KEY
        model = "gemma4:31b-cloud"

    elif mode == 'openai':
        base_url = f"https://api.openai.com/v1"
        api_key = OPENAI_API_KEY
        model = "gpt-5-mini"

    elif mode == 'local':
        base_url='http://localhost:11434/v1'
        api_key = '-'
        model = "gemma4"

    else: 
        print('Mode is unavailable.')
        return ["", "", ""]
    
    return [base_url, api_key, model]
