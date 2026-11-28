from pathlib import Path
import os
import math
import html
import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(page_title='Olist | Phân tích thương mại điện tử', page_icon='📊', layout='wide')
# Giao diện trực quan, không cần thư viện hoặc JavaScript bên ngoài.
st.markdown("""
<style>
.stApp {background: linear-gradient(135deg,#f0f7ff 0%,#f8fafc 55%,#ecfdf5 100%); color:#172b4d;}
[data-testid="stSidebar"] {background:linear-gradient(165deg,#102a43,#164e63);}
[data-testid="stSidebar"] h2,[data-testid="stSidebar"] label,[data-testid="stSidebar"] p {color:#eaf6ff;}
[data-testid="stSidebar"] [data-baseweb="select"] {color:#172b4d;}
[data-testid="stMetric"] {background:#ffffff;border:1px solid #dbeafe;border-top:4px solid #0d9488;border-radius:16px;padding:16px 12px;box-shadow:0 5px 18px #16324f0d;transition:transform .2s ease,box-shadow .2s ease;}
[data-testid="stMetric"]:hover {transform:translateY(-3px);box-shadow:0 8px 24px #16324f20;}
[data-testid="stMetricValue"] {color:#0f766e;font-size:clamp(1.15rem,2.1vw,1.8rem);}
[data-testid="stMetricValue"] > div {white-space:normal;overflow-wrap:anywhere;}
[data-testid="stMetricLabel"] {color:#334155;}
[data-testid="stPlotlyChart"] {background:white;border:1px solid #e2e8f0;border-radius:16px;padding:8px;box-shadow:0 4px 16px #16324f09;}
.stButton button,.stDownloadButton button {border-radius:10px;border:1px solid #0d9488;color:#0f766e;background:white;}
.olist-hero {position:relative;overflow:hidden;background:linear-gradient(110deg,#102a43,#155e75 65%,#0d9488);color:white;border-radius:22px;padding:28px 30px;margin:0 0 20px;box-shadow:0 10px 28px #164e6320;}
.olist-hero h1 {color:white;font-size:2rem;margin:0;padding:0;position:relative;z-index:1;}
.olist-hero p {color:#d5f5f4;margin:8px 0 0;position:relative;z-index:1;}
.olist-hero .eyebrow {color:#99f6e4;font-size:.75rem;font-weight:700;letter-spacing:.15em;margin-bottom:10px;}
.olist-hero:after {content:'';position:absolute;right:-30px;top:-65px;width:230px;height:230px;border:28px solid #ffffff18;border-radius:50%;animation:olist-float 7s ease-in-out infinite;pointer-events:none;}
@keyframes olist-float {50% {transform:translate(-25px,30px) scale(1.12);}}
@media(prefers-reduced-motion:reduce){.olist-hero:after{animation:none;}[data-testid="stMetric"]{transition:none;}}
.olist-section {background:#fff;border-left:5px solid #0d9488;border-radius:10px;padding:14px 18px;margin:12px 0 18px;color:#334155;}
.olist-section strong {color:#0f766e;}
</style>
""", unsafe_allow_html=True)

PALETTE = ['#0D9488','#2563EB','#F59E0B','#8B5CF6','#F43F5E','#0891B2']
px.defaults.color_discrete_sequence = PALETTE

def section(title, description):
    st.markdown(f'<div class="olist-section"><strong>{html.escape(title)}</strong><br>{html.escape(description)}</div>', unsafe_allow_html=True)

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv('OLIST_DATA_DIR', str(ROOT / 'data' / 'processed')))
ORDER_COLS = ['order_id','customer_unique_id','customer_state','order_purchase_timestamp','order_status','order_revenue','delivery_days','is_late','review_score']
ITEM_COLS = ['order_id','order_item_id','product_category_name_english','price']

@st.cache_data
def load_data(path):
    def read(name, cols):
        p = Path(path) / (name + '.parquet')
        c = Path(path) / (name + '.csv')
        df = pd.read_parquet(p) if p.exists() else pd.read_csv(c) if c.exists() else None
        if df is None: raise FileNotFoundError(f'Không tìm thấy {p} hoặc {c}')
        missing = set(cols) - set(df.columns)
        if missing: raise ValueError(f'{name}: thiếu các cột {sorted(missing)}')
        return df[cols].copy()
    o, i = read('fact_orders', ORDER_COLS), read('fact_order_items', ITEM_COLS)
    if o.order_id.isna().any() or o.order_id.duplicated().any(): raise ValueError('fact_orders phải có mã đơn hàng duy nhất và không rỗng')
    if i[['order_id','order_item_id']].isna().any().any() or i.duplicated(['order_id','order_item_id']).any(): raise ValueError('Khóa chi tiết đơn hàng bị trùng hoặc thiếu')
    o['order_purchase_timestamp'] = pd.to_datetime(o.order_purchase_timestamp, errors='coerce')
    for c in ['order_revenue','delivery_days','is_late','review_score']: o[c] = pd.to_numeric(o[c], errors='coerce')
    i['price'] = pd.to_numeric(i.price, errors='coerce')
    o['customer_state'] = o.customer_state.fillna('Không xác định')
    i['product_category_name_english'] = i.product_category_name_english.fillna('Không xác định')
    o = o.loc[o.order_status.eq('delivered') & o.order_purchase_timestamp.notna()].copy()
    if o.empty: raise ValueError('Không có đơn đã giao với ngày mua hợp lệ')
    if o.order_revenue.isna().any() or i.loc[i.order_id.isin(o.order_id),'price'].isna().any(): raise ValueError('Thiếu doanh thu hoặc giá sản phẩm trong đơn đã giao')
    if not o.is_late.dropna().isin([0,1]).all(): raise ValueError('is_late phải là 0, 1 hoặc giá trị rỗng')
    return o, i

def money(x):
    return 'R$ ' + f'{x:,.2f}'.translate(str.maketrans(',.', '.,'))

def money_short(x):
    if abs(x) >= 1_000_000_000:
        return f'{x / 1_000_000_000:.2f}'.replace('.', ',') + ' tỷ'
    if abs(x) >= 1_000_000:
        return f'{x / 1_000_000:.2f}'.replace('.', ',') + ' triệu'
    if abs(x) >= 1_000:
        return f'{x / 1_000:.2f}'.replace('.', ',') + ' nghìn'
    return money(x)
def pct(x): return 'Không có dữ liệu' if pd.isna(x) else f'{100*x:.2f}%'
def avg(x): return 'Không có dữ liệu' if pd.isna(x) else f'{x:.2f}'
LABELS = {'month': 'Tháng', 'revenue': 'Doanh thu (BRL)', 'orders': 'Số đơn hàng', 'customers': 'Số khách hàng', 'aov': 'Giá trị đơn trung bình (BRL)', 'customer_state': 'Bang', 'order_revenue': 'Doanh thu (BRL)', 'product_category_name_english': 'Nhóm sản phẩm', 'rank': 'Thứ hạng', 'cumulative_share': 'Tỷ trọng lũy kế', 'share': 'Tỷ trọng', 'items': 'Số sản phẩm', 'type': 'Loại khách hàng', 'segment': 'Phân khúc', 'avg_recency': 'Số ngày từ lần mua cuối (TB)', 'avg_frequency': 'Tần suất mua trung bình', 'delivery_status': 'Tình trạng giao hàng', 'avg_review': 'Điểm đánh giá trung bình', 'reviewed_orders': 'Số đơn có đánh giá', 'is_late': 'Tỷ lệ giao trễ', 'customer_unique_id': 'Mã khách hàng', 'last_purchase': 'Lần mua cuối', 'recency': 'Số ngày từ lần mua cuối', 'frequency': 'Tần suất mua', 'monetary': 'Tổng chi tiêu (BRL)'}

def chart(fig):
    fig.update_layout(template='plotly_white', margin=dict(l=22,r=22,t=65,b=25),
                      legend_title_text='', paper_bgcolor='#ffffff', plot_bgcolor='#ffffff',
                      font=dict(color='#334155',size=12), title_font=dict(size=17,color='#102a43'),
                      hoverlabel=dict(bgcolor='#102a43',font_color='white'),
                      colorway=PALETTE)
    fig.update_xaxes(showgrid=False, automargin=True)
    fig.update_yaxes(gridcolor='#e8eef5', automargin=True)
    for trace in fig.data:
        if trace.type == 'bar':
            trace.marker.line.width = 0
        elif trace.type == 'scatter':
            trace.line.width = 3
            trace.marker.size = 7
    st.plotly_chart(fig, use_container_width=True, theme=None, config={'displaylogo':False,'responsive':True})
def download(df, name):
    st.download_button('Tải xuống '+{'monthly_sales':'doanh thu tháng','category_performance':'hiệu quả sản phẩm','customer_metrics':'chỉ số khách hàng','rfm_segments':'phân khúc RFM','delivery_performance':'hiệu quả giao hàng'}.get(name,name), df.rename(columns=LABELS).to_csv(index=False).encode('utf-8-sig'), name+'.csv', 'text/csv', key=name)
def customer_table(df):
    return df.dropna(subset=['customer_unique_id']).groupby('customer_unique_id').agg(orders=('order_id','nunique'), revenue=('order_revenue','sum'), last_purchase=('order_purchase_timestamp','max')).reset_index()

st.markdown("""<div class="olist-hero"><div class="eyebrow">OLIST • BUSINESS INTELLIGENCE</div><h1>Phân tích thương mại điện tử Olist</h1><p>Brazil · Đơn hàng đã giao · BRL · Dữ liệu xử lý bằng PySpark</p></div>""", unsafe_allow_html=True)
try: orders, items = load_data(str(DATA))
except Exception as e:
    st.error(str(e)); st.info(f'Thư mục dữ liệu yêu cầu: {DATA}'); st.stop()

with st.sidebar:
    st.header('Điều hướng')
    page = st.radio('Chọn nội dung phân tích', ['Tổng quan kinh doanh','Doanh thu và sản phẩm','Phân tích khách hàng','Phân khúc khách hàng RFM','Giao hàng và mức độ hài lòng'])
    st.header('Bộ lọc chung')
    start, end = orders.order_purchase_timestamp.min().date(), orders.order_purchase_timestamp.max().date()
    dates = st.date_input('Khoảng thời gian mua hàng', (start,end), min_value=start,max_value=end)
    states = sorted(orders.customer_state.unique())
    selected = st.multiselect('Bang của khách hàng', states, default=states)
    if st.button('Tải lại dữ liệu'):
        st.cache_data.clear(); st.rerun()
if len(dates)!=2: st.info('Vui lòng chọn đủ hai ngày.'); st.stop()
a,b = map(pd.Timestamp,dates)
df = orders.loc[orders.order_purchase_timestamp.ge(a) & orders.order_purchase_timestamp.lt(b+pd.Timedelta(days=1)) & orders.customer_state.isin(selected)].copy()
if df.empty: st.warning('Không có đơn hàng phù hợp với bộ lọc.'); st.stop()
lines = items.merge(df[['order_id','customer_state']], on='order_id', how='inner', validate='many_to_one')
if abs(lines.price.sum()-df.order_revenue.sum()) > max(0.01, len(df)*0.005): st.warning('Doanh thu chi tiết và tổng đơn hàng không khớp. Hãy kiểm tra kết quả PySpark.')
df['month'] = df.order_purchase_timestamp.dt.to_period('M').astype(str)
monthly = df.groupby('month',as_index=False).agg(revenue=('order_revenue','sum'),orders=('order_id','nunique'))
monthly['aov'] = monthly.revenue/monthly.orders
customers = customer_table(df)
repeat = customers.orders.ge(2).mean()
revenue = df.order_revenue.sum()

if page == 'Tổng quan kinh doanh':
    st.header('Tổng quan kinh doanh')
    section('Góc nhìn phân tích', 'Theo dõi quy mô kinh doanh, xu hướng doanh thu và hiệu quả theo khu vực.')
    kpi = st.columns([1.5, 1, 1, 1.3, 1])
    kpi[0].metric('Doanh thu (BRL)', money_short(revenue), help=f'Doanh thu đầy đủ: {money(revenue)}')
    kpi[1].metric('Đơn hàng', f'{len(df):,}')
    kpi[2].metric('Khách hàng', f'{len(customers):,}')
    kpi[3].metric('Giá trị đơn trung bình', money(revenue / len(df)))
    kpi[4].metric('Tỷ lệ mua lại', pct(repeat))
    chart(px.area(monthly,x='month',y='revenue',color_discrete_sequence=['#0D9488'],labels=LABELS,title='Doanh thu theo tháng'))
    l,r=st.columns(2)
    with l: chart(px.bar(monthly,x='month',y='orders',labels=LABELS,title='Số đơn hàng theo tháng'))
    with r:
        region=df.groupby('customer_state',as_index=False).order_revenue.sum().nlargest(10,'order_revenue')
        chart(px.bar(region.sort_values('order_revenue'),x='order_revenue',y='customer_state',orientation='h',labels=LABELS,title='Các bang có doanh thu cao nhất'))
    peak=monthly.loc[monthly.revenue.idxmax()]
    st.subheader('Nhận xét kinh doanh')
    st.write(f"Doanh thu tháng cao nhất là {money(peak.revenue)} vào {peak.month}. Nên so sánh các tháng đầy đủ trước khi lập kế hoạch tồn kho hoặc chiến dịch.")
    download(monthly,'monthly_sales')

elif page == 'Doanh thu và sản phẩm':
    st.header('Hiệu quả doanh thu và sản phẩm')
    section('Góc nhìn phân tích', 'Khám phá nhóm sản phẩm chủ lực và mức độ tập trung doanh thu.')
    top_n=st.slider('Số nhóm sản phẩm hàng đầu',5,30,10)
    cats=lines.groupby('product_category_name_english',as_index=False).agg(revenue=('price','sum'),items=('order_item_id','count'),orders=('order_id','nunique')).sort_values('revenue',ascending=False)
    cats['share']=cats.revenue/cats.revenue.sum() if cats.revenue.sum() else 0
    cats['cumulative_share']=cats.share.cumsum()
    cats['product_category_name_english'] = cats['product_category_name_english'].replace({'health_beauty': 'Sức khỏe và làm đẹp', 'bed_bath_table': 'Chăn ga, phòng tắm và bàn ăn', 'sports_leisure': 'Thể thao và giải trí', 'furniture_decor': 'Nội thất và trang trí', 'computers_accessories': 'Máy tính và phụ kiện', 'housewares': 'Đồ gia dụng', 'watches_gifts': 'Đồng hồ và quà tặng', 'telephony': 'Điện thoại', 'garden_tools': 'Dụng cụ làm vườn', 'auto': 'Ô tô', 'toys': 'Đồ chơi', 'cool_stuff': 'Đồ dùng độc đáo', 'perfumery': 'Nước hoa', 'baby': 'Đồ trẻ em', 'electronics': 'Điện tử', 'stationery': 'Văn phòng phẩm', 'fashion_bags_accessories': 'Túi và phụ kiện thời trang', 'pet_shop': 'Đồ thú cưng', 'office_furniture': 'Nội thất văn phòng', 'consoles_games': 'Máy chơi game và trò chơi', 'luggage_accessories': 'Hành lý và phụ kiện', 'home_appliances': 'Thiết bị gia đình', 'musical_instruments': 'Nhạc cụ', 'small_appliances': 'Thiết bị gia dụng nhỏ', 'food': 'Thực phẩm', 'books_general_interest': 'Sách phổ thông', 'construction_tools_construction': 'Dụng cụ xây dựng', 'home_construction': 'Xây dựng nhà ở', 'audio': 'Âm thanh', 'market_place': 'Hàng hóa tổng hợp', 'drinks': 'Đồ uống', 'fashion_shoes': 'Giày thời trang', 'fashion_male_clothing': 'Thời trang nam', 'fashion_female_clothing': 'Thời trang nữ', 'furniture_living_room': 'Nội thất phòng khách', 'furniture_bedroom': 'Nội thất phòng ngủ', 'air_conditioning': 'Điều hòa không khí', 'computers': 'Máy tính', 'tablets_printing_image': 'Máy tính bảng và thiết bị in', 'fixed_telephony': 'Điện thoại cố định', 'books_technical': 'Sách kỹ thuật', 'books_imported': 'Sách nhập khẩu', 'food_drink': 'Thực phẩm và đồ uống', 'industry_commerce_and_business': 'Công nghiệp và thương mại', 'agro_industry_and_commerce': 'Nông nghiệp và thương mại', 'art': 'Nghệ thuật', 'art_and_craftmanship': 'Nghệ thuật và thủ công', 'flowers': 'Hoa', 'christmas_supplies': 'Đồ Giáng sinh', 'party_supplies': 'Đồ tiệc', 'diapers_and_hygiene': 'Tã và vệ sinh', 'security_and_services': 'An ninh và dịch vụ', 'construction_tools_lights': 'Đèn xây dựng', 'construction_tools_safety': 'Thiết bị an toàn xây dựng', 'construction_tools_garden': 'Dụng cụ vườn xây dựng', 'construction_tools_tools': 'Dụng cụ thi công', 'costruction_tools_tools': 'Dụng cụ thi công', 'costruction_tools_garden': 'Dụng cụ vườn xây dựng', 'home_comfort': 'Tiện nghi gia đình', 'home_confort': 'Tiện nghi gia đình', 'home_comfort_2': 'Tiện nghi gia đình (2)', 'home_confort_2': 'Tiện nghi gia đình (2)', 'kitchen_dining_laundry_garden_furniture': 'Nội thất bếp, ăn uống, giặt và vườn', 'furniture_mattress_and_upholstery': 'Đệm và nội thất bọc', 'small_appliances_home_oven_and_coffee': 'Lò và máy pha cà phê', 'home_appliances_2': 'Thiết bị gia đình (2)', 'fashion_underwear_beach': 'Đồ lót và đồ biển', 'fashion_sport': 'Thời trang thể thao', 'fashion_childrens_clothes': 'Thời trang trẻ em', 'fashion_childrens_clothing': 'Thời trang trẻ em', 'fashion_hats': 'Mũ thời trang', 'cds_dvds_musicals': 'CD, DVD và âm nhạc', 'dvds_blu_ray': 'DVD và Blu-ray', 'music': 'Âm nhạc', 'cine_photo': 'Điện ảnh và nhiếp ảnh', 'la_cuisine': 'Đồ nhà bếp', 'signaling_and_security': 'Tín hiệu và an ninh', 'portable_kitchen_food_preparers': 'Thiết bị chế biến thực phẩm di động', 'pc_gamer': 'Máy tính chơi game', 'insurance_and_services': 'Bảo hiểm và dịch vụ'})
    top=cats.head(top_n)
    k1,k2,k3=st.columns(3)
    k1.metric('Doanh thu sản phẩm (BRL)',money_short(cats.revenue.sum()),help=money(cats.revenue.sum()))
    k2.metric('Nhóm sản phẩm',f'{len(cats):,}')
    k3.metric('Tỷ trọng nhóm dẫn đầu',pct(cats.share.iloc[0]) if not cats.empty else 'Không có dữ liệu')
    chart(px.bar(top.sort_values('revenue'),x='revenue',y='product_category_name_english',orientation='h',color='revenue',color_continuous_scale=['#bae6fd','#0d9488','#164e63'],height=max(420,top_n*28+100),labels=LABELS,title='Nhóm sản phẩm có doanh thu cao nhất'))
    l,r=st.columns(2)
    with l: chart(px.line(monthly,x='month',y='aov',markers=True,labels=LABELS,title='Giá trị đơn hàng trung bình'))
    with r: chart(px.line(cats.reset_index(drop=True).assign(rank=range(1,len(cats)+1)),x='rank',y='cumulative_share',labels=LABELS,title='Mức độ tập trung doanh thu (Pareto)'))
    st.dataframe(cats.rename(columns=LABELS),use_container_width=True,hide_index=True)
    if not cats.empty: st.write(f"Nhóm sản phẩm dẫn đầu là {cats.iloc[0].product_category_name_english}, đóng góp {pct(cats.iloc[0].share)} doanh thu. Cần xem xét mức độ tập trung và ưu tiên tồn kho.")
    download(cats,'category_performance')

elif page == 'Phân tích khách hàng':
    st.header('Phân tích khách hàng')
    section('Góc nhìn phân tích', 'Đánh giá hành vi mua sắm và khả năng quay lại.')
    for c,(label,value) in zip(st.columns(3), [('Khách hàng duy nhất',f'{len(customers):,}'),('Khách hàng mua lại',f'{customers.orders.ge(2).sum():,}'),('Tỷ lệ mua lại',pct(repeat))]): c.metric(label,value)
    if customers.empty: st.warning('Không có mã khách hàng hợp lệ.'); st.stop()
    customers['type']=customers.orders.ge(2).map({True:'Mua lại',False:'Mua một lần'})
    summary=customers.groupby('type',as_index=False).agg(customers=('customer_unique_id','count'),revenue=('revenue','sum'))
    l,r=st.columns(2)
    with l: chart(px.pie(summary,names='type',values='customers',color='type',color_discrete_map={'Mua lại':'#0D9488','Mua một lần':'#2563EB'},labels=LABELS,title='Cơ cấu khách hàng',hole=.45))
    with r: chart(px.bar(summary,x='type',y='revenue',color='type',color_discrete_map={'Mua lại':'#0D9488','Mua một lần':'#2563EB'},labels=LABELS,title='Doanh thu theo loại khách hàng'))
    frequency=customers.groupby('orders').size().reset_index(name='customers')
    chart(px.bar(frequency,x='orders',y='customers',labels=LABELS,title='Phân bố tần suất mua hàng'))
    st.write('Tỷ lệ mua lại được tính trong thời gian và khu vực đã chọn, không phải tỷ lệ giữ chân trọn đời. Nên thử nghiệm chiến dịch khuyến khích mua lần hai và đánh giá hiệu quả.')
    download(customers,'customer_metrics')

elif page == 'Phân khúc khách hàng RFM':
    st.header('Phân khúc khách hàng RFM')
    section('Góc nhìn phân tích', 'Nhận diện nhóm khách hàng theo lần mua gần nhất, tần suất và chi tiêu.')
    st.caption('RFM sử dụng toàn bộ đơn hàng đã giao trong dữ liệu lịch sử. Bộ lọc thời gian không áp dụng; bộ lọc bang dựa trên bang ghi nhận gần nhất của khách hàng.')
    rfm=customer_table(orders)
    if rfm.empty: st.warning('Không có mã khách hàng hợp lệ.'); st.stop()
    ref=orders.order_purchase_timestamp.max().normalize()+pd.Timedelta(days=1)
    rfm['recency']=(ref-rfm.last_purchase.dt.normalize()).dt.days
    rfm=rfm.rename(columns={'orders':'frequency','revenue':'monetary'})
    # Percentile scores preserve ties; tied values can leave some scores unused.
    for col,asc,score in [('recency',False,'R'),('frequency',True,'F'),('monetary',True,'M')]:
        rfm[score]=(rfm[col].rank(method='average',pct=True,ascending=asc)*5).apply(lambda x: max(1,min(5,math.ceil(x))))
    rfm['segment']='Thông thường / Khác'
    rfm.loc[rfm.R.le(2),'segment']='Có nguy cơ rời bỏ / Không hoạt động'
    rfm.loc[rfm.R.ge(4)&rfm.frequency.eq(1),'segment']='Mới mua một lần'
    rfm.loc[rfm.R.ge(3)&rfm.frequency.ge(2),'segment']='Khách hàng mua lại'
    rfm.loc[rfm.R.ge(4)&rfm.frequency.ge(2)&rfm.M.ge(4),'segment']='Khách hàng giá trị cao'
    latest=orders.sort_values(['order_purchase_timestamp','order_id']).drop_duplicates('customer_unique_id',keep='last')[['customer_unique_id','customer_state']]
    rfm=rfm.merge(latest,on='customer_unique_id',how='left',validate='one_to_one')
    rfm=rfm[rfm.customer_state.isin(selected)]
    st.caption(f'Ngày tham chiếu: {ref.date()}')
    summary=rfm.groupby('segment',as_index=False).agg(customers=('customer_unique_id','count'),revenue=('monetary','sum'),avg_recency=('recency','mean'),avg_frequency=('frequency','mean'))
    l,r=st.columns(2)
    with l: chart(px.bar(summary,x='segment',y='customers',color='segment',labels=LABELS,title='Số khách hàng theo phân khúc'))
    with r: chart(px.bar(summary,x='segment',y='revenue',color='segment',labels=LABELS,title='Doanh thu theo phân khúc'))
    st.dataframe(summary.rename(columns=LABELS),hide_index=True,use_container_width=True)
    st.write('Đề xuất: ưu đãi khách hàng giá trị cao, khuyến khích khách hàng mới mua lại và thử nghiệm chiến dịch tái kích hoạt nhóm có nguy cơ rời bỏ. Phân khúc dựa trên quy tắc, không phải dự báo rời bỏ.')
    download(rfm,'rfm_segments')

else:
    st.header('Giao hàng và mức độ hài lòng')
    section('Góc nhìn phân tích', 'Theo dõi chất lượng giao hàng và trải nghiệm khách hàng.')
    valid=df[df.is_late.isin([0,1])].copy()
    for c,(label,value) in zip(st.columns(4), [('Tỷ lệ giao trễ',pct(valid.is_late.mean())),('Số ngày giao trung bình',avg(df.delivery_days.mean())),('Điểm đánh giá trung bình',avg(df.review_score.mean())),('Đơn hàng xác định được tình trạng giao',f'{len(valid):,}')]): c.metric(label,value)
    valid['delivery_status']=valid.is_late.map({0:'Đúng hạn',1:'Trễ hạn'})
    summary=valid.groupby('delivery_status',as_index=False).agg(orders=('order_id','count'),avg_review=('review_score','mean'),reviewed_orders=('review_score','count'))
    l,r=st.columns(2)
    with l: chart(px.bar(summary,x='delivery_status',y='orders',color='delivery_status',color_discrete_map={'Đúng hạn':'#0D9488','Trễ hạn':'#F43F5E'},labels=LABELS,title='Tình trạng giao hàng'))
    with r: chart(px.bar(summary,x='delivery_status',y='avg_review',color='delivery_status',color_discrete_map={'Đúng hạn':'#0D9488','Trễ hạn':'#F43F5E'},labels=LABELS,title='Điểm đánh giá theo tình trạng giao hàng',range_y=[0,5]))
    trend=valid.groupby('month',as_index=False).is_late.mean()
    chart(px.line(trend,x='month',y='is_late',markers=True,labels=LABELS,title='Tỷ lệ giao trễ theo tháng'))
    st.dataframe(summary.rename(columns=LABELS),use_container_width=True,hide_index=True)
    st.write('So sánh điểm đánh giá giữa đơn giao trễ và đúng hạn. Chênh lệch quan sát được thể hiện mối liên hệ, không chứng minh quan hệ nhân quả. Dữ liệu thiếu được loại khỏi chỉ số tương ứng.')
    download(summary,'delivery_performance')

st.divider()
st.caption('Đồ án học thuật | Dữ liệu công khai Olist (2016–2018) | Kết quả lịch sử, không phải ước tính thị trường hiện tại.')
