"""校園與生活共享揪團平台｜整合定位、地圖選點、主題改造與搜尋篩選。"""
from datetime import date, time
import math
import os
import requests
import streamlit as st
from streamlit_geolocation import streamlit_geolocation
import folium
from streamlit_folium import st_folium

# ==================== 1. 主題與基本設定 (任務三) ====================
st.set_page_config(page_title="校園生活共享圈", page_icon="🎓", layout="wide")

# 自訂至少 4 個專屬類別
CATEGORIES = ["讀書／專題討論", "運動／球類約戰", "共乘／拼車", "二手物交換"]

# 調整地圖初始中心點 (此處預設為台中逢甲大學周邊，可依需求修改)
MAP_START = [24.1788, 120.6467]

# 本機無 GAS 連線時的示範資料 (含經緯度)
DEMO = [
    {
        "id": "D001",
        "title": "Python 期末專題衝刺團",
        "category": "讀書／專題討論",
        "date": "2099-12-20",
        "time": "14:00",
        "place": "圖書館三樓討論室",
        "address": "台中市西屯區文華路100號",
        "lat": 24.1795,
        "lng": 120.6480,
        "capacity": 4,
        "joined": 1,
        "host": "資工小王",
    }
]


# ==================== 2. 工具函式與 API 串接 ====================
def secret(name):
    try:
        return str(st.secrets.get(name, "")).strip()
    except Exception:
        return os.getenv(name, "").strip()


URL, TOKEN = secret("GAS_WEB_APP_URL"), secret("GAS_API_TOKEN")

if "demo_events" not in st.session_state:
    st.session_state.demo_events = [dict(item) for item in DEMO]
if "demo_joins" not in st.session_state:
    st.session_state.demo_joins = [{"eventId": item["id"], "name": item["host"]} for item in DEMO]
if "picked_coords" not in st.session_state:
    st.session_state.picked_coords = None


def haversine(lat1, lon1, lat2, lon2):
    """計算兩組經緯度之間的直線距離（公里）"""
    R = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def request_api(endpoint, token, payload):
    response = requests.post(endpoint, json={**payload, "token": token}, timeout=20)
    response.raise_for_status()
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError("GAS 回傳的不是 JSON，請檢查部署存取權與 /exec 網址") from exc
    if data.get("status") != "ok":
        raise RuntimeError(data.get("message", "GAS 回傳錯誤"))
    return data


def gas_post(payload):
    return request_api(URL, TOKEN, payload)


@st.cache_data(ttl=20)
def fetch_events(endpoint, token):
    return request_api(endpoint, token, {"action": "listEvents"}).get("events", [])


def get_events():
    if URL:
        if not TOKEN:
            raise RuntimeError("已填 GAS 網址，還要設定 GAS_API_TOKEN")
        return fetch_events(URL, TOKEN)
    return st.session_state.demo_events


def show_flash_message():
    message = st.session_state.pop("success_message", None)
    if message:
        st.success(message)


# ==================== 3. 側邊欄：出發位置設定與距離篩選 (任務二) ====================
with st.sidebar:
    st.header("📍 我的出發位置與篩選")
    loc_mode = st.radio("定位方式", ["瀏覽器自動定位", "手動輸入座標"], horizontal=True)

    user_lat, user_lng = MAP_START[0], MAP_START[1]

    if loc_mode == "瀏覽器自動定位":
        st.caption("點擊下方按鈕授權取得目前位置：")
        loc = streamlit_geolocation()
        if loc and loc.get("latitude") is not None and loc.get("longitude") is not None:
            user_lat = float(loc["latitude"])
            user_lng = float(loc["longitude"])
            st.success(f"已定位：{user_lat:.4f}, {user_lng:.4f}")
        else:
            st.info(f"尚未取得 GPS，暫以預設中心點計算（{user_lat:.4f}, {user_lng:.4f}）")
    else:
        user_lat = st.number_input("緯度 (Latitude)", value=MAP_START[0], format="%.5f")
        user_lng = st.number_input("經度 (Longitude)", value=MAP_START[1], format="%.5f")

    st.divider()
    max_dist = st.slider("篩選距離範圍（公里內）", min_value=1, max_value=50, value=20)
    selected_cat = st.selectbox("篩選活動類別", ["全部類別"] + CATEGORIES)


# ==================== 4. 主畫面標題與狀態 ====================
st.title("🎓 校園生活共享圈")
st.caption("讀書討論、球類約戰、共乘拼車與二手交換——在地圖上尋找離你最近的夥伴！")
st.info("🟢 目前已連線至 GAS 雲端資料庫" if URL else "🟡 目前使用本機示範資料（設定 Secrets 後即同步雲端）")
show_flash_message()

left, right = st.columns([1.3, 1.1])

# ==================== 5. 左側：活動清單、加分搜尋與報名 ====================
with left:
    st.header("📋 活動清單")

    # 進階加分題：功能 A（關鍵字搜尋與額滿隱藏）
    col_search, col_hide = st.columns([2, 1])
    with col_search:
        keyword = st.text_input("🔍 搜尋活動名稱或地標", placeholder="輸入關鍵字...")
    with col_hide:
        st.write("")  # 對齊用空白
        st.write("")
        hide_full = st.checkbox("隱藏已額滿活動")

    try:
        raw_events = get_events()
    except Exception as exc:
        st.error(f"讀取失敗：{exc}")
        raw_events = []

    # 計算距離並執行條件過濾
    filtered_events = []
    for item in raw_events:
        # 類別過濾
        if selected_cat != "全部類別" and item.get("category") != selected_cat:
            continue
        # 額滿過濾
        joined = int(item.get("joined", 0))
        capacity = int(item.get("capacity", 0))
        if hide_full and joined >= capacity:
            continue
        # 關鍵字過濾
        kw = keyword.strip().casefold()
        if kw and kw not in item.get("title", "").casefold() and kw not in item.get("place", "").casefold():
            continue

        # 距離計算
        try:
            elat, elng = float(item.get("lat", 0)), float(item.get("lng", 0))
            if elat != 0 and elng != 0:
                dist = haversine(user_lat, user_lng, elat, elng)
            else:
                dist = None
        except (ValueError, TypeError):
            dist = None

        if dist is not None and dist > max_dist:
            continue

        item_copy = dict(item)
        item_copy["_dist"] = dist
        filtered_events.append(item_copy)

    # 依距離由近到遠排序
    filtered_events.sort(key=lambda x: x["_dist"] if x["_dist"] is not None else 9999)

    if not filtered_events:
        st.info("找不到符合條件的活動，試著放寬距離範圍或建立一團吧！")

    for item in filtered_events:
        with st.container(border=True):
            joined = int(item.get("joined", 0))
            capacity = int(item.get("capacity", 0))
            is_full = joined >= capacity

            # 標題與額滿標籤
            title_badge = "🔴 [已額滿]" if is_full else "🟢 [招募中]"
            st.subheader(f"{title_badge} {item.get('title', '未命名活動')}")

            # 距離與導航按鈕
            dist_val = item.get("_dist")
            elat, elng = item.get("lat"), item.get("lng")
            if dist_val is not None and elat and elng:
                gmaps_url = f"https://www.google.com/maps/dir/?api=1&destination={elat},{elng}"
                st.markdown(f"📏 **直線距離：{dist_val:.2f} 公里** ｜ [🗺️ 開啟 Google Maps 導航]({gmaps_url})")

            st.write(f"🏷️ **類別**：{item.get('category', '其他')} ｜ 🕒 **時間**：{item.get('date', '')} {item.get('time', '')}")
            st.write(f"📍 **地點**：{item.get('place', '')}（{item.get('address', '')}）")
            st.write(f"👤 **主揪**：{item.get('host', '')} ｜ 👥 **名額**：{joined} / {capacity}")

            # 報名表單
            with st.form(f"join_{item.get('id')}"):
                who = st.text_input("報名暱稱", key=f"who_{item.get('id')}", disabled=is_full)
                join_btn = st.form_submit_button("我要報名", disabled=is_full)

            if join_btn:
                try:
                    if not who.strip():
                        raise ValueError("請填寫報名暱稱")
                    if is_full:
                        raise ValueError("此活動已額滿")

                    if URL:
                        gas_post({"action": "joinEvent", "eventId": item["id"], "name": who.strip()})
                        fetch_events.clear()
                    else:
                        target = next(x for x in st.session_state.demo_events if x["id"] == item["id"])
                        already_joined = any(
                            row["eventId"] == item["id"] and row["name"].casefold() == who.strip().casefold()
                            for row in st.session_state.demo_joins
                        )
                        if already_joined:
                            raise ValueError("這個暱稱已經報名過囉（主揪也已計入名額）")
                        if target["joined"] >= target["capacity"]:
                            raise ValueError("活動已額滿")
                        target["joined"] += 1
                        st.session_state.demo_joins.append({"eventId": item["id"], "name": who.strip()})

                    st.session_state.success_message = f"「{who.strip()}」報名成功！"
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

# ==================== 6. 右側：地圖選點與建立活動 (任務二) ====================
with right:
    st.header("➕ 建立新活動")
    st.markdown("**步驟 1：請先在地圖上點擊聚會地點取得座標**")

    # 建立 Folium 地圖
    center = st.session_state.picked_coords if st.session_state.picked_coords else [user_lat, user_lng]
    m = folium.Map(location=center, zoom_start=15)

    # 標示使用者目前位置
    folium.Marker(
        [user_lat, user_lng],
        tooltip="你的出發位置",
        icon=folium.Icon(color="blue", icon="user", prefix="fa"),
    ).add_to(m)

    # 若已點擊選點，加上紅色圖釘
    if st.session_state.picked_coords:
        folium.Marker(
            st.session_state.picked_coords,
            tooltip="已選定的活動地點",
            icon=folium.Icon(color="red", icon="map-pin", prefix="fa"),
        ).add_to(m)

    map_data = st_folium(m, height=300, width="100%", key="event_map")

    # 偵測地圖點擊事件
    if map_data and map_data.get("last_clicked"):
        clicked = map_data["last_clicked"]
        new_coords = [round(clicked["lat"], 6), round(clicked["lng"], 6)]
        if st.session_state.picked_coords != new_coords:
            st.session_state.picked_coords = new_coords
            st.rerun()

    if st.session_state.picked_coords:
        st.success(f"✅ 已選取座標：緯度 {st.session_state.picked_coords[0]}, 經度 {st.session_state.picked_coords[1]}")
    else:
        st.warning("⚠️ 尚未選取地點！請直接點擊上方地圖任一處。")

    st.markdown("**步驟 2：填寫活動資訊**")
    with st.form("create"):
        title = st.text_input("活動名稱", placeholder="例如：週三晚上羽球雙打缺二")
        category = st.selectbox("活動類別", CATEGORIES)
        c1, c2 = st.columns(2)
        with c1:
            event_date = st.date_input("日期", value=date.today())
        with c2:
            event_time = st.time_input("時間", value=time(18, 30))
        place = st.text_input("地標名稱", placeholder="例如：學校體育館三樓")
        address = st.text_input("詳細地址", placeholder="例如：台中市西屯區...")
        c3, c4 = st.columns(2)
        with c3:
            capacity = st.number_input("總名額（含主揪）", min_value=2, max_value=30, value=4)
        with c4:
            host = st.text_input("主揪暱稱", placeholder="請使用虛構暱稱")

        submit = st.form_submit_button("發佈活動", type="primary", use_container_width=True)

    if submit:
        if not st.session_state.picked_coords:
            st.error("❌ 建立失敗：請先在上方地圖點擊選擇聚會地點座標！")
        elif not all([title.strip(), place.strip(), address.strip(), host.strip()]):
            st.warning("⚠️ 請完整填寫活動名稱、地標、地址與主揪暱稱。")
        else:
            lat_val, lng_val = st.session_state.picked_coords
            payload = {
                "action": "createEvent",
                "title": title.strip(),
                "category": category,
                "date": event_date.isoformat(),
                "time": event_time.strftime("%H:%M"),
                "place": place.strip(),
                "address": address.strip(),
                "lat": lat_val,
                "lng": lng_val,
                "capacity": int(capacity),
                "host": host.strip(),
            }
            try:
                if URL:
                    gas_post(payload)
                    fetch_events.clear()
                else:
                    new_id = f"D{len(st.session_state.demo_events) + 1:03}"
                    st.session_state.demo_events.append({**payload, "id": new_id, "joined": 1})
                    st.session_state.demo_joins.append({"eventId": new_id, "name": host.strip()})

                st.session_state.picked_coords = None  # 重置選點
                st.session_state.success_message = "🎉 活動已成功建立並同步！"
                st.rerun()
            except Exception as exc:
                st.error(f"建立失敗：{exc}")

st.divider()
st.caption("⚠️ 資安與隱私提醒：測試時請使用虛構暱稱與模擬活動資料，切勿輸入真實個人資料。")