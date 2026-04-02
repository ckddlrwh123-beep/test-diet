import streamlit as st
import google.generativeai as genai
import pandas as pd
import plotly.graph_objects as go
import re
from datetime import datetime, timedelta, timezone
import gspread
from google.oauth2.service_account import Credentials
import requests

# 한국 시간 설정
KST = timezone(timedelta(hours=9))

# ==========================================================
# 0. 전역 상수 및 설정
# ==========================================================
# --- 다이어트 목표 상수 (고정) ---
TARGET_KCAL = 1118
TARGET_C = 97.7
TARGET_P = 73.3
TARGET_F = 32.6

# --- API 키 및 설정 ---
TELEGRAM_TOKEN = "8775598249:AAG2R-hD0JiCx5bUXjnUCqpO7y921V0bkQM" 
CHAT_ID = "7288761619"
SPREADSHEET_ID = "1yWmof9TQpgsO7i0GSbi_JY7jFLfU4AHv6aXQU_h5S_A" 
API_KEYS = [
    "AIzaSyCPO5OeuJyU5Xw2jMWksG_tMJVCPlgrYoI", 
    "AIzaSyABgN-KAYsx6qAk61XTJ5ZgoRR2UqXpITY", 
    "AIzaSyAddg7K0vp2N__jM6P5tXqplxEruyAlRpc", 
    "AIzaSyC0wABr8vx4TrI1dvgUtzcIZ0NSfd3hThE"
]

# ==========================================================
# [검문소 설정] 앱 시작 시 세션 보호 및 초기화 방어
# ==========================================================
st.set_page_config(page_title="Andy Diet Coach Pro", page_icon="🐾", layout="wide")

if 'key_index' not in st.session_state: 
    st.session_state.key_index = 0

if "last_check_time" not in st.session_state:
    st.session_state.last_check_time = None

if "sent_history" not in st.session_state:
    st.session_state.sent_history = {"morning": False, "lunch": False, "dinner": False}
    st.session_state.current_date = datetime.now(KST).date()

today = datetime.now(KST).date()
if st.session_state.current_date != today:
    st.session_state.sent_history = {"morning": False, "lunch": False, "dinner": False}
    st.session_state.current_date = today

# ==========================================================
# 1. 헬퍼 함수 (유틸리티)
# ==========================================================
def get_now_kst(): 
    return datetime.now(timezone.utc) + timedelta(hours=9)

def extract_number(text):
    if pd.isna(text) or text == "": return 0
    num = re.findall(r'\d+\.?\d*', str(text))
    return float(num[0]) if num else 0

def calculate_step_calories(steps, weight):
    return int(0.04 * steps * (float(weight) / 70))

# ==========================================================
# 2. 외부 API 호출 (텔레그램, 제미나이)
# ==========================================================
def send_andy_message(message):
    """앤디가 텔레그램으로 잔소리를 쏩니다냥!"""
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"}
    try: 
        requests.post(url, json=payload)
    except Exception as e: 
        st.error(f"메시지 전송 실패: {e}")

def call_andy_ai(prompt):
    for _ in range(len(API_KEYS)):
        try:
            genai.configure(api_key=API_KEYS[st.session_state.key_index])
            model = genai.GenerativeModel('models/gemini-flash-latest')
            response = model.generate_content(prompt)
            return response.text.strip()
        except: 
            st.session_state.key_index = (st.session_state.key_index + 1) % len(API_KEYS)
    return "API 호출에 실패했다냥... 잠시 후 다시 시도해줘냥!"

# ==========================================================
# 3. 구글 시트 연동 및 데이터 관리
# ==========================================================
@st.cache_resource
def get_gspread_client():
    scope = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
    creds_info = st.secrets["gcp_service_account"]
    credentials = Credentials.from_service_account_info(creds_info, scopes=scope)
    return gspread.authorize(credentials)

def get_worksheet(sheet_name, default_headers, rows="1000", cols="20"):
    client = get_gspread_client()
    sh = client.open_by_key(SPREADSHEET_ID)
    try:
        return sh.worksheet(sheet_name)
    except gspread.exceptions.WorksheetNotFound:
        ws = sh.add_worksheet(title=sheet_name, rows=rows, cols=cols)
        end_col = chr(65 + len(default_headers) - 1)
        ws.update(range_name=f"A1:{end_col}1", values=[default_headers])
        return ws

def load_profile_from_gsheet():
    try:
        ws = get_worksheet("Profile", ["성별", "몸무게", "키", "활동량"])
        vals = ws.get("K2:N2")
        if not vals or not vals[0]: return {"성별": "남성", "몸무게": 70.0, "키": 170.0, "활동량": "보통"}
        return {"성별": str(vals[0][0]), "몸무게": float(vals[0][1]), "키": float(vals[0][2]), "활동량": str(vals[0][3])}
    except: 
        return {"성별": "남성", "몸무게": 70.0, "키": 170.0, "활동량": "보통"}

def save_profile_to_gsheet(p):
    try:
        ws = get_gspread_client().open_by_key(SPREADSHEET_ID).worksheet("Profile")
        ws.update(range_name="K2:N2", values=[[str(p["성별"]), float(p["몸무게"]), float(p["키"]), str(p["활동량"])]])
    except: pass

def load_steps_from_gsheet():
    try:
        ws = get_worksheet("Steps", ["날짜", "요일", "걸음수"])
        data = ws.get_all_records()
        return pd.DataFrame(data) if data else pd.DataFrame(columns=["날짜", "요일", "걸음수"])
    except: return pd.DataFrame(columns=["날짜", "요일", "걸음수"])

def save_steps_to_gsheet(date_str, steps):
    try:
        ws = get_gspread_client().open_by_key(SPREADSHEET_ID).worksheet("Steps")
        records = ws.get_all_records()
        row_idx = next((i + 2 for i, r in enumerate(records) if r.get('날짜') == date_str), None)
        if row_idx: ws.update_cell(row_idx, 3, steps)
        else: ws.append_row([date_str, datetime.strptime(date_str, "%Y-%m-%d").strftime("%a"), steps])
        return True
    except: return False

def load_exercise_from_gsheet():
    try:
        ws = get_worksheet("Exercise", ["날짜", "운동명", "시간(분)", "소모kcal"])
        data = ws.get_all_records()
        return pd.DataFrame(data) if data else pd.DataFrame(columns=["날짜", "운동명", "시간(분)", "소모kcal"])
    except: return pd.DataFrame(columns=["날짜", "운동명", "시간(분)", "소모kcal"])

def save_exercise_to_gsheet(date_str, name, duration, kcal):
    try:
        ws = get_gspread_client().open_by_key(SPREADSHEET_ID).worksheet("Exercise")
        ws.append_row([date_str, name, duration, kcal])
        return True
    except: return False

def reset_activity_for_date(date_str):
    try:
        sh = get_gspread_client().open_by_key(SPREADSHEET_ID)
        ws_ex = sh.worksheet("Exercise")
        ex_data = ws_ex.get_all_records()
        new_ex_data = [["날짜", "운동명", "시간(분)", "소모kcal"]]
        for r in ex_data:
            if r['날짜'] != date_str: new_ex_data.append([r['날짜'], r['운동명'], r['시간(분)'], r['소모kcal']])
        ws_ex.clear(); ws_ex.update(new_ex_data)
        save_steps_to_gsheet(date_str, 0)
        return True
    except: return False

def load_health_from_gsheet():
    try:
        ws = get_worksheet("DailyHealthV2", ["날짜", "몸무게", "아침유산균", "점심비타민", "저녁비타민", "일일한줄평", "최근알람발송"])
        data = ws.get_all_records()
        return pd.DataFrame(data) if data else pd.DataFrame(columns=["날짜", "몸무게", "아침유산균", "점심비타민", "저녁비타민", "일일한줄평", "최근알람발송"])
    except: 
        return pd.DataFrame(columns=["날짜", "몸무게", "아침유산균", "점심비타민", "저녁비타민", "일일한줄평", "최근알람발송"])

def save_health_to_gsheet(date_str, weight, mor_pro, lun_vit, din_vit, daily_comment="", last_alarm=""):
    try:
        ws = get_gspread_client().open_by_key(SPREADSHEET_ID).worksheet("DailyHealthV2")
        records = ws.get_all_records()
        row_idx = next((i + 2 for i, r in enumerate(records) if r.get('날짜') == date_str), None)
        
        m_str = "O" if mor_pro else "X"
        l_str = "O" if lun_vit else "X"
        d_str = "O" if din_vit else "X"
        
        if row_idx:
            ws.update_cell(row_idx, 2, weight)
            ws.update_cell(row_idx, 3, m_str)
            ws.update_cell(row_idx, 4, l_str)
            ws.update_cell(row_idx, 5, d_str)
            ws.update_cell(row_idx, 6, daily_comment)
            if last_alarm: ws.update_cell(row_idx, 7, last_alarm)
        else:
            ws.append_row([date_str, weight, m_str, l_str, d_str, daily_comment, last_alarm])
        
        return True
    except: 
        return False

def update_daily_comment(date_str, comment):
    health_df = load_health_from_gsheet()
    row = health_df[health_df['날짜'] == date_str]
    if not row.empty:
        save_health_to_gsheet(date_str, row.iloc[0]['몸무게'], row.iloc[0]['아침유산균'] == 'O', row.iloc[0]['점심비타민'] == 'O', row.iloc[0]['저녁비타민'] == 'O', comment)

# 🚨 [가장 중요한 변경점] 식단 데이터 로딩 시 예외처리 완벽 방어
def load_diet_from_gsheet():
    try:
        sheet = get_gspread_client().open_by_key(SPREADSHEET_ID).sheet1
        data = sheet.get_all_records()
        df = pd.DataFrame(data) if data else pd.DataFrame(columns=["날짜", "요일", "시간", "구분", "메뉴", "kcal", "탄", "단", "지", "점수", "한줄평"])
        if "한줄평" not in df.columns: df["한줄평"] = ""
        return df
    except Exception as e:
        st.error(f"🚨 구글 시트에서 과거 기록을 불러오지 못했다냥! 데이터 덮어쓰기를 방지하기 위해 앱 작동을 일시 중지한다냥. ({e})")
        st.stop() # 통신 실패 시 여기서 앱을 멈춰서 강제 덮어쓰기를 원천 차단함

# 🚨 [가장 중요한 변경점] 식단 추가 시 기존 기록 삭제 없이 아래에 덧붙이기(Append)
def append_diet_to_gsheet(diet_dict):
    try:
        sheet = get_gspread_client().open_by_key(SPREADSHEET_ID).sheet1
        row = [
            diet_dict.get("날짜", ""), diet_dict.get("요일", ""), diet_dict.get("시간", ""),
            diet_dict.get("구분", ""), diet_dict.get("메뉴", ""), diet_dict.get("kcal", ""),
            diet_dict.get("탄", ""), diet_dict.get("단", ""), diet_dict.get("지", ""),
            diet_dict.get("점수", ""), diet_dict.get("한줄평", "")
        ]
        sheet.append_row(row)
    except Exception as e:
        st.error(f"식단 기록 추가 중 에러가 발생했다냥: {e}")

# 🚨 식단 삭제/순서 변경/한줄평 수정 등 '전체 갱신'이 필요할 때만 사용
def update_full_diet_in_gsheet(df):
    try:
        sheet = get_gspread_client().open_by_key(SPREADSHEET_ID).sheet1
        sheet.clear()
        if df.empty:
            # 완전히 다 지웠을 때는 헤더만 살려둠
            headers = ["날짜", "요일", "시간", "구분", "메뉴", "kcal", "탄", "단", "지", "점수", "한줄평"]
            sheet.update(range_name="A1:K1", values=[headers])
        else:
            sheet.update([df.columns.values.tolist()] + df.values.tolist())
    except Exception as e:
        st.error(f"식단 업데이트 중 에러가 발생했다냥: {e}")

# ==========================================================
# 4. 스마트 알람 로직
# ==========================================================
def check_smart_reminders():
    """시트에 기록된 마지막 알람 시간을 확인하여 중복 발송을 완벽 차단한다냥!"""
    now_kst = get_now_kst()
    curr_h = now_kst.hour
    today_str = now_kst.strftime("%Y-%m-%d")

    current_slot = None
    if 6 <= curr_h < 12: current_slot = "morning"
    elif 12 <= curr_h < 18: current_slot = "lunch"
    elif 18 <= curr_h <= 23: current_slot = "dinner"

    if not current_slot: return

    # 🛑 세션 상태 1차 필터링
    if st.session_state.sent_history.get(current_slot, False): return

    # 2. 시트 데이터 로드 및 확인 (반드시 최신 데이터를 읽어옴)
    health_df = load_health_from_gsheet()
    today_data = health_df[health_df['날짜'] == today_str]

    if not today_data.empty:
        today_row = today_data.iloc[0]
        
        is_taken = False
        def is_eaten(val):
            return str(val).strip().upper() in ["O", "TRUE", "1", "Y", "⭕"]
            
        if current_slot == "morning": is_taken = is_eaten(today_row.get('아침유산균'))
        elif current_slot == "lunch": is_taken = is_eaten(today_row.get('점심비타민'))
        elif current_slot == "dinner": is_taken = is_eaten(today_row.get('저녁비타민'))

        if is_taken:
            st.session_state.sent_history[current_slot] = True
            return

        last_alarm_val = str(today_row.get('최근알람발송', ""))
        if last_alarm_val == f"{today_str}_{current_slot}":
            st.session_state.sent_history[current_slot] = True
            return

    # --- 3. 알람 발송 ---
    msg_text = ""
    if current_slot == "morning": msg_text = "🦠 [아침] 유산균 먹을 시간이다냥! 얼른 체크해줘냥!"
    elif current_slot == "lunch": msg_text = "💊 [점심] 비타민 챙겨먹었냥? 지금 안 먹으면 까먹는다냥!"
    elif current_slot == "dinner": msg_text = "🌙 [저녁] 오늘 마지막 영양제 비타민 먹을 시간이다냥!"

    if msg_text:
        send_andy_message(msg_text)
        
        alarm_token = f"{today_str}_{current_slot}"
        
        weight = float(today_row['몸무게']) if not today_data.empty else st.session_state.user_profile.get("몸무게", 70.0)
        m_e = is_eaten(today_row.get('아침유산균')) if not today_data.empty else False
        l_e = is_eaten(today_row.get('점심비타민')) if not today_data.empty else False
        d_e = is_eaten(today_row.get('저녁비타민')) if not today_data.empty else False
        comment = today_row.get('일일한줄평', "") if not today_data.empty else ""
        
        save_health_to_gsheet(today_str, weight, m_e, l_e, d_e, comment, last_alarm=alarm_token)
        st.session_state.sent_history[current_slot] = True

# ==========================================================
# 5. 초기 데이터 로드 및 UI 설정
# ==========================================================
st.markdown("<style>.block-container { padding-top: 2rem; padding-bottom: 2rem; }</style>", unsafe_allow_html=True)

# 🚨 세션 초기화 시 안전하게 데이터를 불러옴
if 'history' not in st.session_state: 
    with st.spinner("과거 기록을 안전하게 불러오는 중이다냥..."):
        st.session_state.history = load_diet_from_gsheet()
        
if 'user_profile' not in st.session_state: 
    st.session_state.user_profile = load_profile_from_gsheet()

# 데이터 로드가 완료된 후 알람 로직 실행 보장
check_smart_reminders()

with st.sidebar:
    st.header("👤 집사 프로필")
    p = st.session_state.user_profile
    new_gender = st.radio("성별", ["남성", "여성"], index=0 if p["성별"]=="남성" else 1)
    new_weight = st.number_input("현재 몸무게 (kg)", value=float(p.get("몸무게", 70.0)), step=0.1)
    new_height = st.number_input("키 (cm)", value=float(p.get("키", 170.0)), step=0.1)
    opts = ["매우 적음", "가벼움", "보통", "활발함", "매우 활발함"]
    try: act_idx = opts.index(p.get("활동량", "보통"))
    except: act_idx = 2
    new_act = st.select_slider("활동 강도", options=opts, value=opts[act_idx])

    if (new_gender != p["성별"] or new_weight != p["몸무게"] or new_height != p["키"] or new_act != p["활동량"]):
        up = {"성별": new_gender, "몸무게": new_weight, "키": new_height, "활동량": new_act}
        save_profile_to_gsheet(up); st.session_state.user_profile = up

    st.success(f"🎯 앤디가 정해준 다이어트 권장: {TARGET_KCAL} kcal\n\n(탄 {TARGET_C}g | 단 {TARGET_P}g | 지 {TARGET_F}g - 다이어트 기준)")

    st.markdown("---")
    st.markdown("### 📢 앤디 활용 꿀팁")
    st.info("""
    **1. 구체적으로 말하기**
    * '치킨' 보다는 '굽네 고추바사삭 3조각'이 정확해요!
    
    **2. 시간 입력 마법**
    * '6시에 사과'라고 쓰면 오전/오후를 앤디가 판단해요.
    
    **3. 10점 만점 평가**
    * 모든 식단은 '점수/10' 기준으로 기록돼요.
    
    **⚠️ 주의사항**
    * 창익이가 지켜보고 있다. 문의사항은 카톡바람. 
    * 오차가 클 경우 하단 **[기록 편집]**에서 직접 수정 후 저장하세요!
    """)
    st.markdown("---")
    if st.button("🔄 전체 데이터 새로고침"): st.session_state.clear(); st.rerun()

st.write("") 
with st.expander("🔔 앤디 비서 설정 (테스트)"):
    st.info("텔레그램 봇이 정상적으로 작동하는지 확인해보세요!")
    if st.button("내 폰으로 메시지 쏘기 🐾"):
        test_msg = "집사님! 앤디가 텔레그램을 통해 건강 관리를 시작했다냥! 😼✨"
        send_andy_message(test_msg)
        st.success("텔레그램 앱을 확인해봐냥!")

# ==========================================================
# 6. 메인 대시보드
# ==========================================================
st.title("🐾 AI 코치 앤디의 스마트 대시보드")

now_kst = get_now_kst(); today_str = now_kst.strftime("%Y-%m-%d")

steps_df = load_steps_from_gsheet()
ex_df = load_exercise_from_gsheet()
health_df = load_health_from_gsheet()

today_steps_data = steps_df[steps_df['날짜'] == today_str]
today_steps = int(today_steps_data['걸음수'].sum()) if not today_steps_data.empty else 0
step_kcal = calculate_step_calories(today_steps, st.session_state.user_profile["몸무게"])
today_ex_df = ex_df[ex_df['날짜'] == today_str]
today_ex_kcal = int(today_ex_df['소모kcal'].apply(extract_number).sum()) if not today_ex_df.empty else 0
total_active_kcal = step_kcal + today_ex_kcal

today_health = health_df[health_df['날짜'] == today_str]
m_pro = "🦠" if not today_health.empty and today_health['아침유산균'].iloc[0] == "O" else "❌"
l_vit = "💊" if not today_health.empty and today_health['점심비타민'].iloc[0] == "O" else "❌"
d_vit = "💊" if not today_health.empty and today_health['저녁비타민'].iloc[0] == "O" else "❌"

st.markdown(f"### 🏃 오늘의 활동 & 건강 ({today_str})")
m1, m2, m3 = st.columns(3)
m1.metric("오늘 걸음수", f"{today_steps:,} 보")
m2.metric("총 소모량", f"{total_active_kcal} kcal")
m3.metric("아침(유산균) / 점심(비타) / 저녁(비타)", f"{m_pro} / {l_vit} / {d_vit}")

def draw_macro_charts(tk, tc, tp, tf, key_suffix="today"):
    targets = [TARGET_KCAL, TARGET_C, TARGET_P, TARGET_F]
    actuals = [tk, tc, tp, tf]
    labels = ['칼로리(kcal)', '탄수화물(g)', '단백질(g)', '지방(g)']
    colors = ['#FFD700', '#FF9999', '#66B2FF', '#99FF99'] 
    
    percents = [(a / t) * 100 for a, t in zip(actuals, targets)]
    fig = go.Figure()

    fig.add_trace(go.Bar(
        y=labels, x=[100, 100, 100, 100], orientation='h',
        marker_color='#F3F4F6', hoverinfo='none', showlegend=False
    ))
    fig.add_trace(go.Bar(
        y=labels, x=percents, orientation='h', marker_color=colors,
        text=[f" <b>{a:.1f}</b> / {t}" for a, t in zip(actuals, targets)],
        textposition='outside', textfont=dict(size=14, color="black"),
        cliponaxis=False, showlegend=False
    ))

    fig.update_layout(
        title="📊 다이어트 권장량 대비 달성률", barmode='overlay', height=350,
        margin=dict(l=120, r=120, t=50, b=50),
        xaxis=dict(showgrid=False, zeroline=False, visible=False, range=[0, 110]),
        yaxis=dict(showgrid=False, autorange="reversed"),
        plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)'
    )
    st.plotly_chart(fig, use_container_width=True, key=f"chart_{key_suffix}")

tab_chart1, tab_chart2 = st.tabs(["📈 체중 변화", "🔥 7일 활동량"])
kor_days = ['월', '화', '수', '목', '금', '토', '일']

with tab_chart1:
    if not health_df.empty:
        df_w = health_df.tail(7).copy()
        df_w['dt'] = pd.to_datetime(df_w['날짜'])
        df_w['몸무게'] = pd.to_numeric(df_w['몸무게'], errors='coerce').ffill()
        df_w['날짜표기'] = df_w['dt'].dt.strftime('%m/%d') + '(' + df_w['dt'].dt.weekday.map(lambda x: kor_days[x]) + ')'
        
        fig_w = go.Figure(go.Scatter(x=df_w['날짜표기'], y=df_w['몸무게'], mode='lines+markers+text', text=df_w['몸무게'], textposition='top center', line=dict(color='#3b82f6', width=3)))
        min_w, max_w = df_w['몸무게'].min(), df_w['몸무게'].max()
        fig_w.update_layout(height=200, margin=dict(t=10, b=10, l=10, r=10), yaxis=dict(range=[min_w-2, max_w+2]))
        st.plotly_chart(fig_w, use_container_width=True, key="weight_history_chart") 
    else: st.info("아직 저장된 체중 기록이 없습니다냥.")

with tab_chart2:
    last_7_days = [(now_kst - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(6, -1, -1)]
    cal_data = []
    for d in last_7_days:
        d_s = int(steps_df[steps_df['날짜'] == d]['걸음수'].sum()) if not steps_df.empty else 0
        d_e = int(ex_df[ex_df['날짜'] == d]['소모kcal'].apply(extract_number).sum()) if not ex_df.empty else 0
        cal_data.append({"날짜": d, "총소모량": calculate_step_calories(d_s, st.session_state.user_profile["몸무게"]) + d_e})
    df_cal = pd.DataFrame(cal_data); df_cal['dt'] = pd.to_datetime(df_cal['날짜'])
    df_cal['날짜표기'] = df_cal['dt'].dt.strftime('%m/%d') + '(' + df_cal['dt'].dt.weekday.map(lambda x: kor_days[x]) + ')'
    
    fig_cal = go.Figure(go.Bar(x=df_cal['날짜표기'], y=df_cal['총소모량'], marker_color='#FF4B4B', text=df_cal['총소모량'], textposition='auto'))
    fig_cal.update_layout(height=200, margin=dict(t=10, b=10, l=10, r=10)); st.plotly_chart(fig_cal, use_container_width=True, key="activity_history_chart")

# ==========================================================
# 7. 식단 총평 및 그래프
# ==========================================================
st.markdown("---")
st.subheader("🐾 앤디의 오늘 하루 식단 총평")

td = st.session_state.history[st.session_state.history['날짜'] == today_str] if not st.session_state.history.empty else pd.DataFrame()

tk, tc, tp, tf = 0, 0, 0, 0
if not td.empty:
    tk = td['kcal'].apply(extract_number).sum()
    tc = td['탄'].apply(extract_number).sum()
    tp = td['단'].apply(extract_number).sum()
    tf = td['지'].apply(extract_number).sum()
    draw_macro_charts(tk, tc, tp, tf) 
else:
    st.info("오늘의 식단 기록이 아직 없다냥! 식단을 추가하면 그래프가 나타난다냥 🐾")

st.write("") 

today_comment = ""
if not today_health.empty and '일일한줄평' in today_health.columns:
    today_comment = today_health['일일한줄평'].iloc[0]
if pd.isna(today_comment): today_comment = ""

if today_comment.strip() != "":
    st.success(f"**🐾 앤디의 코멘트:**\n\n{today_comment}")

btn_label = "총평 다시 분석하기 🔄" if today_comment.strip() != "" else "오늘 하루 총평 듣기 🐾"
if st.button(btn_label, use_container_width=True):
    with st.spinner("하루를 종합적으로 분석 중이다냥..."):
        diet_list = ", ".join([f"{r['메뉴']}({r['kcal']}kcal)" for _, r in td.iterrows()]) if not td.empty else "오늘은 아직 기록된 식단이 없다냥!"
        p_msg = (
            f"오늘 하루 식단: {diet_list} (총 {tk}kcal/목표{TARGET_KCAL}kcal), 탄{tc} 단{tp} 지{tf}. "
            f"오늘 활동: {today_steps}보 걷고, 운동으로 {today_ex_kcal}kcal 소모함. "
            f"영양제: 아침유산균({m_pro}) 점심비타민({l_vit}) 저녁비타민({d_vit}). "
            f"코치 앤디로서 오늘 하루를 종합해서 꼼꼼하게 총평해줘. 칭찬할 점과 개선할 점을 포함해서 3~4문장으로 길게 대답해. 말투는 ~냥!"
        )
        advice = call_andy_ai(p_msg)
        update_daily_comment(today_str, advice)
        st.rerun()
# ==========================================================
# 7.5 앤디의 메뉴 밀착 분석 총평 (최종본냥!)
# ==========================================================
st.markdown("---")
st.subheader("🐱 앤디의 식단 밀착 분석")

if not st.session_state.history.empty:
    df_temp = st.session_state.history.copy()
    
    # 1. 컬럼 이름 자동 매칭 (메뉴/식단명, 칼로리/kcal)
    menu_col = next((c for c in ['메뉴', '식단명', '내용'] if c in df_temp.columns), None)
    kcal_col = next((c for c in ['칼로리', 'kcal', 'Kcal'] if c in df_temp.columns), None)
    
    if menu_col and kcal_col:
        # 칼로리 숫자 변환
        df_temp['kcal_val'] = df_temp[kcal_col].apply(lambda x: extract_number(str(x)))
        
        # 2. 날짜별로 그룹화해서 '메뉴 리스트'와 '총 칼로리'를 한꺼번에 가져온다냥
        # 메뉴들을 "사과, 제육볶음, 치킨" 처럼 쉼표로 합친다냥
        daily_analysis = df_temp.groupby('날짜').agg({
            menu_col: lambda x: ", ".join(x),
            'kcal_val': 'sum'
        }).reset_index().sort_values(by='날짜', ascending=False)

        for _, row in daily_analysis.iterrows():
            d_str = row['날짜']
            all_menus = row[menu_col]  # 예: "사과, 라면, 김밥"
            total_k = row['kcal_val']
            
            # 3. 앤디의 메뉴 기반 지능형(!) 분석 로직
            # 메뉴 이름에 특정 단어가 들어있는지 검사해서 코멘트를 바꾼다냥
            if "치킨" in all_menus or "피자" in all_menus or "햄버거" in all_menus:
                andy_comment = "오늘 기름진 게 좀 섞여있다냥! 🍗 내일은 풀떼기(채소) 좀 먹자냥."
            elif "샐러드" in all_menus or "닭가슴살" in all_menus:
                andy_comment = "오... 식단 관리에 진심이 느껴진다냥! 집사 아주 기특하다냥! 🥗"
            elif "라면" in all_menus or "떡볶이" in all_menus:
                andy_comment = "탄수화물 파티냥? 🍜 국물은 다 마시면 안 된다냥!"
            elif total_k > 2500:
                andy_comment = "전체적으로 너무 많이 먹었다냥. 고양이었으면 벌써 굴러다녔을 거다냥! 🙀"
            else:
                andy_comment = "전반적으로 무난한 식단이다냥. 꾸준히 이렇게만 가자냥! 🐾"

            # 4. 화면 출력 (메뉴 요약 포함)
            with st.expander(f"🗓️ {d_str} 분석 (총 {total_k:.0f} kcal)"):
                st.write(f"📝 **먹은 것들:** {all_menus}")
                st.info(f"🐱 **앤디의 총평:** {andy_comment}")
    else:
        st.warning("데이터에서 '메뉴'나 '칼로리' 칸을 못 찾겠다냥. 시트 제목을 확인해달라냥!")
else:
    st.info("아직 분석할 데이터가 없다냥. 뭐라도 좀 먹고 기록해달라냥! 🐾")
# ==========================================================
# 8. 입력 섹션
# ==========================================================
st.markdown("---")
st.subheader("📝 기록하기")
tab_in_diet, tab_in_health, tab_in_ex = st.tabs(["🍎 식단 추가", "📋 체중/영양제", "💪 운동/걸음"])

with tab_in_diet:
    with st.form("diet_form", clear_on_submit=True):
        f_in = st.text_input("메뉴와 양", placeholder="예: 점심 제육볶음")
        c1, c2, c3 = st.columns([2, 1, 1])
        with c1: f_dt = st.date_input("날짜", value=now_kst)
        with c2: f_time = st.time_input("시간", value=now_kst.time(), step=1800, key="diet_time_input_new")
        with c3: f_cat = st.selectbox("구분", ["아침", "점심", "저녁", "간식", "야식"], index=1)
        
        if st.form_submit_button("식단 기록 🐾") and f_in:
            with st.spinner("분석 중..."):
                p_diet = (
                    f"입력: '{f_in}' 분석해서 영양 정보를 메뉴|칼로리|탄|단|지|점수 형식으로 한 줄만 대답해. "
                    f"메뉴 이름은 절대로 '외' 또는 '등'으로 줄이지 말고 다 적어줘."
                )
                res_raw = call_andy_ai(p_diet)
                try:
                    res = [x.strip() for x in res_raw.split('|')]
                    new_diet = {
                        "날짜": f_dt.strftime("%Y-%m-%d"), "요일": kor_days[f_dt.weekday()], 
                        "시간": f_time.strftime("%H:%M"), "구분": f_cat, 
                        "메뉴": res[0], "kcal": res[1], "탄": res[2], "단": res[3], "지": res[4], "점수": res[5], "한줄평": ""
                    }
                    st.session_state.history = pd.concat([st.session_state.history, pd.DataFrame([new_diet])], ignore_index=True)
                    
                    # 🚨 기존 내용을 지우지 않고 맨 아래 행에 새 기록만 안전하게 덧붙임
                    append_diet_to_gsheet(new_diet) 
                    st.rerun()
                except: st.error("분석 실패냥! 다시 시도해달라냥.")

with tab_in_health:
    with st.form("health_form"):
        st.markdown("**일일 체중 및 영양제 3종 체크**")
        h_dt = st.date_input("날짜", value=now_kst, key="health_dt")
        cur_h = health_df[health_df['날짜'] == today_str]
        
        def_w = float(cur_h['몸무게'].iloc[0]) if not cur_h.empty and cur_h['몸무게'].iloc[0] != "" else float(st.session_state.user_profile.get('몸무게', 70.0))
        def_m = True if not cur_h.empty and cur_h['아침유산균'].iloc[0] == "O" else False
        def_l = True if not cur_h.empty and cur_h['점심비타민'].iloc[0] == "O" else False
        def_d = True if not cur_h.empty and cur_h['저녁비타민'].iloc[0] == "O" else False
        def_c = cur_h['일일한줄평'].iloc[0] if not cur_h.empty and '일일한줄평' in cur_h.columns else ""

        h_w = st.number_input("오늘의 몸무게 (kg)", value=def_w, step=0.1)
        c1, c2, c3 = st.columns(3)
        with c1: h_m = st.checkbox("🦠 아침 유산균", value=def_m)
        with c2: h_l = st.checkbox("💊 점심 비타민", value=def_l)
        with c3: h_d = st.checkbox("💊 저녁 비타민", value=def_d)
        
        if st.form_submit_button("건강 기록 저장 💾"):
            if save_health_to_gsheet(h_dt.strftime("%Y-%m-%d"), h_w, h_m, h_l, h_d, def_c):
                st.session_state.user_profile['몸무게'] = h_w
                st.toast("💊 일일 건강 기록이 저장되었다냥!"); st.rerun()

with tab_in_ex:
    st.markdown("**운동 기록**")
    with st.form("ex_form", clear_on_submit=True):
        e_in = st.text_input("운동명 (초기화 입력 시 활동량 리셋)", placeholder="예: 자전거 30분 / 초기화")
        e_dt = st.date_input("날짜", value=now_kst, key="ex_date")
        if st.form_submit_button("운동 기록 🔥") and e_in:
            if e_in.strip() == "초기화":
                with st.spinner("활동량 리셋 중..."):
                    if reset_activity_for_date(e_dt.strftime("%Y-%m-%d")): st.toast("🐾 초기화 완료!"); st.rerun()
            else:
                with st.spinner("계산 중..."):
                    res_raw = call_andy_ai(f"몸무게 {st.session_state.user_profile.get('몸무게', 70.0)}kg. '{e_in}' 분석해서 운동명|시간(분)|소모kcal 형식으로 한줄만 대답.")
                    try:
                        res = [x.strip() for x in res_raw.split('|')]
                        if save_exercise_to_gsheet(e_dt.strftime("%Y-%m-%d"), res[0], res[1], res[2]): st.toast("🔥 기록 완료!"); st.rerun()
                    except: st.error("분석 실패냥!")
                    
    st.markdown("**걸음수 수정**")
    with st.form("step_form", clear_on_submit=True):
        def_s = int(today_steps_data['걸음수'].sum()) if not today_steps_data.empty else 0
        s_in = st.number_input("오늘 걸음수", min_value=0, step=1000, value=def_s)
        s_dt = st.date_input("날짜", value=now_kst, key="step_date_main")
        if st.form_submit_button("걸음수 저장 🐾"):
            if save_steps_to_gsheet(s_dt.strftime("%Y-%m-%d"), s_in): st.toast("🐾 저장 완료!"); st.rerun()

# ==========================================================
# 9. 과거 기록 관리 
# ==========================================================
st.markdown("---")
st.subheader("📅 과거 식단 관리")

if not st.session_state.history.empty:
    for d in sorted(st.session_state.history['날짜'].unique(), reverse=True):
        with st.expander(f"🗓️ {d} 기록 상세 관리"):
            day_data = st.session_state.history[st.session_state.history['날짜'] == d]
            day_indices = day_data.index.tolist()
            
            for i, idx in enumerate(day_indices):
                row = st.session_state.history.loc[idx]
                with st.container():
                    col_cat, col_main, col_btn = st.columns([1, 3, 1])
                    with col_cat:
                        st.info(f"**{row['구분']}**\n\n🕒 {row.get('시간', '')}")
                    with col_main:
                        st.markdown(f"### {row['메뉴']}")
                        st.markdown(f"🔥 **{row['kcal']}** | 🍞 **{row['탄']}** | 🍗 **{row['단']}** | 🥑 **{row['지']}**")
                        
                        if pd.isna(row.get('한줄평')) or row.get('한줄평') == "":
                            if st.button("💬 이 식단 평가받기", key=f"ai_btn_{idx}"):
                                with st.spinner("분석중냥..."):
                                    p_eval = f"'{row['메뉴']}' ({row['kcal']}kcal, 탄{row['탄']} 단{row['단']} 지{row['지']}). 다이어트 관점에서 짧게 1문장으로만 한줄평 해줘냥!"
                                    st.session_state.history.at[idx, '한줄평'] = call_andy_ai(p_eval)
                                    # 🚨 편집 시에만 전체 업데이트 사용
                                    update_full_diet_in_gsheet(st.session_state.history)
                                    st.rerun()
                        else:
                            st.success(f"🐾 앤디의 한줄평: {row['한줄평']}")

                    with col_btn:
                        c_up, c_down, c_del = st.columns(3)
                        with c_up:
                            if i > 0 and st.button("🔼", key=f"up_{idx}", use_container_width=True): 
                                prev_idx = day_indices[i-1]
                                st.session_state.history.loc[idx], st.session_state.history.loc[prev_idx] = st.session_state.history.loc[prev_idx].copy(), st.session_state.history.loc[idx].copy()
                                update_full_diet_in_gsheet(st.session_state.history); st.rerun()
                        with c_down:
                            if i < len(day_indices)-1 and st.button("🔽", key=f"down_{idx}", use_container_width=True): 
                                next_idx = day_indices[i+1]
                                st.session_state.history.loc[idx], st.session_state.history.loc[next_idx] = st.session_state.history.loc[next_idx].copy(), st.session_state.history.loc[idx].copy()
                                update_full_diet_in_gsheet(st.session_state.history); st.rerun()
                        with c_del:
                            if st.button("🗑️", key=f"del_{idx}"):
                                st.session_state.history = st.session_state.history.drop(idx)
                                update_full_diet_in_gsheet(st.session_state.history); st.rerun()
                st.divider()

            st.markdown(f"#### 📊 {d} 총 섭취량 요약")
            day_tk = day_data['kcal'].apply(extract_number).sum()
            day_tc = day_data['탄'].apply(extract_number).sum()
            day_tp = day_data['단'].apply(extract_number).sum()
            day_tf = day_data['지'].apply(extract_number).sum()
            draw_macro_charts(day_tk, day_tc, day_tp, day_tf, key_suffix=f"history_{d}")

            # --- 이 부분부터 복사해서 넣으세냥! ---
            st.divider() # 구분선 하나 그어주고냥
            
            # 1. 버튼 생성 (날짜별 고유 키 적용)
            if st.button(f"🐾 앤디의 {d} 식단 총평 듣기", key=f"andy_review_btn_{d}", use_container_width=True):
                with st.spinner("오늘 하루 식단을 훑어보는 중이다냥... 🔍"):
                    # 해당 날짜의 모든 메뉴와 영양소 합계 준비
                    all_menus = ", ".join(day_data['메뉴'].astype(str))
                    total_kcal = day_data['kcal'].apply(extract_number).sum()
                    
                    # 2. AI에게 보낼 질문 구성 (하루 전체 데이터를 넘긴다냥!)
                    review_prompt = f"""
                    오늘 먹은 메뉴들: {all_menus}
                    총 섭취 칼로리: {total_kcal}kcal
                    탄수화물: {day_tc}g, 단백질: {day_tp}g, 지방: {day_tf}g
                    
                    위 식단들을 종합적으로 분석해서 앤디 고양이 컨셉으로 
                    다이어트 조언과 격려를 2~3문장으로 따뜻하게(가끔은 냉철하게) 해줘냥!
                    """
                    
                    # 3. AI 호출 및 출력
                    review_result = call_andy_ai(review_prompt)
                    st.session_state[f"review_text_{d}"] = review_result # 결과 저장용
            
            # 4. 저장된 리뷰가 있다면 화면에 표시
            if f"review_text_{d}" in st.session_state:
                st.info(f"🐱 **앤디의 하루 총평:**\n\n{st.session_state[f"review_text_{d}"]}")
                st.balloons() # 기분 좋게 풍선 팡팡!
            # --- 여기까지냥! ---

            # (이 아래는 기존에 있던 코드다냥!)
            if st.button(f"📅 {d} 기록 전체 삭제", key=f"del_all_{d}", use_container_width=True):
    
            if st.button(f"📅 {d} 기록 전체 삭제", key=f"del_all_{d}", use_container_width=True):
                st.session_state.history = st.session_state.history[st.session_state.history['날짜'] != d]
                update_full_diet_in_gsheet(st.session_state.history); st.rerun()
else: st.info("아직 저장된 식단 기록이 없다냥! 🐾")

# ==========================================================
# 10. 앤디 영양 상담소 (제미나이 채팅)
# ==========================================================
st.markdown("---")
st.subheader("💬 앤디의 영양 상담소")
chat_msg = st.text_input("식단, 영양, 다이어트에 대해 뭐든 물어보라냥!", placeholder="오늘 단백질 섭취량이 부족한데 편의점에서 뭘 먹을까?")
if st.button("질문하기 🐾") and chat_msg:
    with st.spinner("고민 중이다냥..."):
        answer = call_andy_ai(f"너는 까칠하지만 다정한 다이어트 코치 고양이 앤디야. 말투는 무조건 '~냥'으로 끝내. 집사의 질문: {chat_msg}")
        st.info(answer)
